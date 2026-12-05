from dataclasses import replace

import numpy as np
import pytest

from engine.dcf import (Assumptions, Bridge, compute_wacc, sensitivity_grid,
                        target_tax_rate, value_company)
from engine.monte_carlo import CORRELATION, correlated_shocks, simulate
from engine.reverse_dcf import implied_growth, implied_wacc

REVENUE, WACC = 1000.0, 0.09
BRIDGE = Bridge(cash=150.0, debt=400.0, shares=50.0)

# The brief gives only the margin end points. Reproducing its $2,750.38M needs
# this exact path, line items rounded to cents, and FCFF(N+1) = FCFF(N) x (1+g).
BENCH = Assumptions(
    growth_y1=0.08, growth_y5=0.04, margin_y1=0.205, margin_y5=0.22,
    margin_path=(0.205, 0.21, 0.215, 0.22, 0.22),
    tax_rate=0.25, da_pct=0.04, capex_pct=0.05, nwc_pct=0.10, terminal_g=0.025,
    sbc_as_cash=False, mid_year=False, terminal_method="carry_forward", round_dp=2,
)


def value(a=BENCH, wacc=WACC):
    return value_company(REVENUE, a, BRIDGE, wacc)


def test_benchmark():
    r = value()
    assert round(r["enterprise_value"], 2) == 2750.38
    assert round(r["equity_value"], 2) == 2500.38
    assert round(r["value_per_share"], 2) == 50.01


def test_benchmark_without_rounding_differs_by_three_cents_of_millions():
    r = value(replace(BENCH, round_dp=None))
    assert r["enterprise_value"] == pytest.approx(2750.41, abs=0.005)


def test_linear_margin_path_does_not_hit_benchmark():
    r = value(replace(BENCH, margin_path=None, round_dp=None))
    assert r["enterprise_value"] == pytest.approx(2745.16, abs=0.005)


def test_matches_hand_calculation_for_year_one():
    y1 = value(replace(BENCH, round_dp=None))["projections"][0]
    assert y1["revenue"] == pytest.approx(1080)
    assert y1["fcff"] == pytest.approx(1080 * .205 * .75 + 1080 * (.04 - .05) - 8)


def test_toggles_move_value_the_right_way():
    base = replace(BENCH, sbc_pct=0.02)
    v = value(base)["value_per_share"]
    assert value(replace(base, sbc_as_cash=True))["value_per_share"] < v
    assert value(replace(base, mid_year=True))["value_per_share"] > v


DRIVER = replace(BENCH, terminal_method="value_driver", round_dp=None, mid_year=True)


@pytest.mark.parametrize("effective, target", [
    (-0.05, 0.21), (0.0, 0.155), (0.09, 0.155), (0.149, 0.155), (0.15, 0.15),
    (0.19, 0.19), (0.22, 0.22), (0.24, 0.24), (0.25, 0.25), (0.251, 0.21), (0.40, 0.21)])
def test_tax_tiers(effective, target):
    assert target_tax_rate(effective) == pytest.approx(target)


def test_tax_fades_linearly_and_reaches_nopat():
    r = value(replace(DRIVER, tax_rate=0.095))
    rates = [row["tax_rate"] for row in r["projections"]]
    assert rates == pytest.approx([0.095, 0.11, 0.125, 0.14, 0.155])
    last = r["projections"][-1]
    assert last["nopat"] == pytest.approx(last["ebit"] * (1 - 0.155))


def test_value_driver_terminal_value_and_discount_exponents():
    r = value(replace(DRIVER, invested_capital=None))
    ronic, g = 1.25 * WACC, 0.025
    nopat6 = r["projections"][-1]["nopat"] * (1 + g)
    assert r["terminal_roic"] == pytest.approx(ronic)
    assert r["terminal_value"] == pytest.approx(nopat6 * (1 - g / ronic) / (WACC - g))
    assert r["pv_terminal"] == pytest.approx(r["terminal_value"] / 1.09 ** 5)
    for row, t in zip(r["projections"], [0.5, 1.5, 2.5, 3.5, 4.5]):
        assert row["pv_fcff"] == pytest.approx(row["fcff"] / 1.09 ** t)


@pytest.mark.parametrize("capital, expected, source", [
    (100.0, 0.18, "capped"), (100_000.0, 0.09, "floored"), (1500.0, None, "Year 5 ROIC"),
    (-50.0, 0.1125, "fallback"), (None, 0.1125, "fallback")])
def test_ronic_bounds(capital, expected, source):
    r = value(replace(DRIVER, invested_capital=capital))
    if expected is None:  # unclipped: NOPAT5 over rolled-forward capital
        rows = r["projections"]
        rolled = capital + sum(x["capex"] - x["da"] + x["dnwc"] for x in rows)
        expected = rows[-1]["nopat"] / rolled
        assert WACC < expected < 2 * WACC
    assert r["terminal_roic"] == pytest.approx(expected)
    assert source in r["ronic_source"]


@pytest.mark.parametrize("capital", [None, 300.0, 1500.0, 20_000.0])
def test_reverse_dcf_is_consistent_with_value_driver(capital):
    a = replace(DRIVER, tax_rate=0.09, invested_capital=capital)
    price = value(a)["value_per_share"]
    assert implied_growth(price, REVENUE, a, BRIDGE, WACC)["shift"] == pytest.approx(0, abs=1e-7)
    assert implied_wacc(price, REVENUE, a, BRIDGE)["wacc"] == pytest.approx(WACC, abs=1e-7)
    values = [value(a, wacc=w)["value_per_share"] for w in np.linspace(0.031, 0.6, 400)]
    assert np.all(np.diff(values) < 0)  # one implied WACC only


def test_monte_carlo_correlations():
    x = correlated_shocks(np.random.default_rng(1), 200_000, [0.03, 0.025, 0.006, 0.005])
    assert np.corrcoef(x.T) == pytest.approx(CORRELATION, abs=0.01)
    assert x.std(axis=0) == pytest.approx([0.03, 0.025, 0.006, 0.005], rel=0.01)


def test_rejects_ronic_at_or_below_g():
    with pytest.raises(ValueError):
        value(replace(DRIVER, terminal_roic=0.02))


def test_sbc_is_off_by_default():
    assert Assumptions(0.1, 0.05, 0.2, 0.2, 0.2, 0.03, 0.04, 0.1).sbc_as_cash is False


def test_terminal_g_is_capped():
    assert value(replace(BENCH, terminal_g=0.08))["terminal_g"] == 0.04
    assert value(replace(BENCH, terminal_g=-0.02))["terminal_g"] == 0.01


def test_rejects_wacc_at_or_below_g():
    with pytest.raises(ValueError):
        value(wacc=0.025)


def test_wacc_formula():
    w = compute_wacc(800, 200, beta=1.2, risk_free=0.04, interest_expense=10,
                     tax_rate=0.25, erp=0.05)
    assert w["wacc"] == pytest.approx(0.8 * 0.10 + 0.2 * 0.05 * 0.75)


def test_reverse_dcf_round_trips():
    a = replace(BENCH, round_dp=None)
    price = value(a)["value_per_share"]
    g = implied_growth(price, REVENUE, a, BRIDGE, WACC)
    assert g["solved"] and g["shift"] == pytest.approx(0, abs=1e-7)
    w = implied_wacc(price, REVENUE, a, BRIDGE)
    assert w["solved"] and w["wacc"] == pytest.approx(WACC, abs=1e-7)


def test_reverse_dcf_reports_unsolvable_price():
    assert not implied_wacc(1e9, REVENUE, BENCH, BRIDGE)["solved"]


def test_sensitivity_centre_equals_point_estimate():
    a = replace(BENCH, round_dp=None)
    grid = sensitivity_grid(REVENUE, a, BRIDGE, WACC)
    assert grid["values"][2][2] == pytest.approx(value(a)["value_per_share"])


def test_monte_carlo_zero_variance_equals_point_estimate():
    a = replace(BENCH, round_dp=None)
    mc = simulate(REVENUE, a, BRIDGE, WACC, price=40, growth_sd=0, margin_sd=0,
                  wacc_sd=0, g_sd=0)
    assert mc["percentiles"]["p50"] == pytest.approx(value(a)["value_per_share"], abs=1e-4)
    assert mc["probability_undervalued"] == 1.0


def test_monte_carlo_shape_and_speed():
    runs = [simulate(REVENUE, replace(BENCH, round_dp=None), BRIDGE, WACC, price=50)
            for _ in range(5)]
    p = list(runs[0]["percentiles"].values())
    assert p == sorted(p)
    assert 9_800 <= sum(b["count"] for b in runs[0]["histogram"]) <= 10_000
    assert np.median([r["execution_ms"] for r in runs]) < 15
