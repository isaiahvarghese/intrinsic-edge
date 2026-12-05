from dataclasses import replace

import numpy as np
import pytest

from engine.dcf import Assumptions, Bridge, compute_wacc, sensitivity_grid, value_company
from engine.monte_carlo import simulate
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


def test_steady_state_converges_capex_toward_da():
    r = value(replace(BENCH, terminal_method="steady_state"))
    assert BENCH.da_pct < r["terminal_capex_pct"] < BENCH.capex_pct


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
                  wacc_half_width=1e-9)
    assert mc["percentiles"]["p50"] == pytest.approx(value(a)["value_per_share"], abs=1e-4)
    assert mc["probability_undervalued"] == 1.0


def test_monte_carlo_shape_and_speed():
    runs = [simulate(REVENUE, replace(BENCH, round_dp=None), BRIDGE, WACC, price=50)
            for _ in range(5)]
    p = list(runs[0]["percentiles"].values())
    assert p == sorted(p)
    assert 9_800 <= sum(b["count"] for b in runs[0]["histogram"]) <= 10_000
    assert np.median([r["execution_ms"] for r in runs]) < 50
