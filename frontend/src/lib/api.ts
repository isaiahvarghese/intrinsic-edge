export type Controls = {
  growth_y1: number; growth_y5: number | null; margin_y5: number; wacc: number;
  terminal_g: number; capex_pct: number; da_pct: number; nwc_pct: number;
  sbc_as_cash: boolean; mid_year: boolean;
  terminal_roic: number | null; // RONIC override; null: derived by the API
};

export type Preset = { growth_y1: number; margin_y5: number; wacc: number };

export type Financials = {
  ticker: string; name: string; price: number; source: string; as_of: string;
  notes: string[]; beta: number; risk_free_rate: number;
  baseline: Omit<Controls, "wacc" | "sbc_as_cash" | "mid_year" | "terminal_roic"> & { growth_y5: number };
  wacc: { wacc: number; cost_of_equity: number; cost_of_debt: number };
  presets: Record<"conservative" | "base" | "high_conviction", Preset>;
};

export type Row = {
  year: number; growth: number; margin: number; tax_rate: number; revenue: number; ebit: number;
  nopat: number; da: number; capex: number; dnwc: number; sbc: number;
  fcff: number; pv_fcff: number;
};

export type GrowthSolve =
  | { solved: true; growth_y1: number; growth_y5: number; average_growth: number }
  | { solved: false; reason: string };

export type Valuation = {
  price: number; upside: number; summary: string;
  dcf: {
    value_per_share: number; enterprise_value: number; equity_value: number;
    implied_exit_ev_ebitda: number | null; terminal_share_of_ev: number | null;
    terminal_fcff: number; terminal_nopat: number; terminal_roic: number;
    terminal_reinvestment_rate: number; projections: Row[];
    year5_roic: number | null; invested_capital_y5: number | null; ronic_source: string;
  };
  monte_carlo: {
    execution_ms: number; probability_undervalued: number;
    percentiles: Record<"p10" | "p25" | "p50" | "p75" | "p90", number>;
    histogram: { lo: number; hi: number; mid: number; count: number }[];
  };
  sensitivity: { waccs: number[]; terminal_gs: number[]; values: (number | null)[][] };
  reverse: { growth: GrowthSolve; wacc: { solved: boolean; wacc?: number } };
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail
        : Array.isArray(detail) ? detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join("; ")
        : `Request failed (${res.status}). Is the backend running on port 8000?`,
    );
  }
  return res.json();
}

const post = <T,>(url: string, ticker: string, c: Controls, signal?: AbortSignal) =>
  request<T>(url, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticker, overrides: c }),
  });

export const api = {
  financials: (t: string) => request<Financials>(`/api/v1/financials/${encodeURIComponent(t)}`),
  valuation: (t: string, c: Controls, s?: AbortSignal) =>
    post<Valuation>("/api/v1/valuation", t, c, s),
  impliedGrowth: (t: string, c: Controls) =>
    post<GrowthSolve>("/api/v1/reverse-dcf/growth", t, c),
};
