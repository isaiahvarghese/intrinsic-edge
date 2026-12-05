"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api, type Controls, type Financials, type Valuation } from "@/lib/api";

const pct = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
const usd = (v: number) =>
  v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const millions = (v: number) => Math.round(v).toLocaleString("en-US");

const controlsFrom = (f: Financials): Controls => ({
  growth_y1: f.baseline.growth_y1,
  growth_y5: null, // null: the API fades Year 5 from Year 1
  margin_y5: f.baseline.margin_y5,
  wacc: f.wacc.wacc,
  terminal_g: f.baseline.terminal_g,
  capex_pct: f.baseline.capex_pct,
  da_pct: f.baseline.da_pct,
  nwc_pct: f.baseline.nwc_pct,
  terminal_roic: null,
  sbc_as_cash: false,
  mid_year: true,
});

export default function Dashboard() {
  const [input, setInput] = useState("AAPL");
  const [company, setCompany] = useState<Financials | null>(null);
  const [controls, setControls] = useState<Controls | null>(null);
  const [result, setResult] = useState<Valuation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const latest = useRef(0);

  const load = useCallback(async (ticker: string) => {
    const id = ++latest.current;
    setLoading(true);
    setError(null);
    setNote(null);
    try {
      const f = await api.financials(ticker.trim().toUpperCase());
      if (id !== latest.current) return; // a newer search superseded this one
      setResult(null);
      setCompany(f);
      setControls(controlsFrom(f));
      setInput(f.ticker);
    } catch (e) {
      if (id === latest.current) setError((e as Error).message);
    } finally {
      if (id === latest.current) setLoading(false);
    }
  }, []);

  useEffect(() => { load("AAPL"); }, [load]);

  useEffect(() => {
    if (!company || !controls) return;
    const abort = new AbortController();
    const timer = setTimeout(async () => {
      try {
        setResult(await api.valuation(company.ticker, controls, abort.signal));
        setError(null);
      } catch (e) {
        if (!abort.signal.aborted) {
          setResult(null); // never show numbers that don't match the sliders
          setError((e as Error).message);
        }
      }
    }, 150);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [company, controls]);

  const set = (patch: Partial<Controls>) => {
    setNote(null);
    setControls((c) => (c ? { ...c, ...patch } : c));
  };

  async function matchPrice() {
    if (!company || !controls) return;
    try {
      const r = await api.impliedGrowth(company.ticker, controls);
      if (!r.solved) return setNote(r.reason);
      if (r.growth_y1 > 1.5 || r.growth_y5 > 1.0)
        return setNote(`The price needs ${pct(r.average_growth)} average growth, beyond the slider range.`);
      set({ growth_y1: r.growth_y1, growth_y5: r.growth_y5 });
      setNote(`To justify ${usd(company.price)}, revenue must grow ${pct(r.growth_y1)} in Year 1, ` +
        `fading to ${pct(r.growth_y5)} in Year 5 (average ${pct(r.average_growth)}).`);
    } catch (e) {
      setNote((e as Error).message);
    }
  }

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">IntrinsicEdge</h1>
          <p className="text-sm text-slate-600">What is a share worth, and what does the price assume?</p>
        </div>
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); load(input); }}>
          <input aria-label="Ticker symbol" value={input} maxLength={7}
            onChange={(e) => setInput(e.target.value.toUpperCase())}
            className="w-28 rounded-lg border border-slate-300 bg-white px-3 py-2 font-semibold" />
          <button className="rounded-lg bg-slate-900 px-4 py-2 font-medium text-white">
            {loading ? "Loading…" : "Analyze"}
          </button>
          {["NVDA", "AAPL", "MSFT"].map((t) => (
            <button type="button" key={t} onClick={() => load(t)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">{t}</button>
          ))}
        </form>
      </header>

      {error && <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</p>}

      {company && controls && (
        <>
          <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            <b>{company.name}</b> · {company.source} · as of {company.as_of}
            {company.notes.length > 0 && <ul className="list-disc pl-4">{company.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          </div>

          {result ? <Verdict r={result} /> : !error && <Card><p>Calculating…</p></Card>}
          {result && <Heatmap r={result} />}

          <Card title="Your assumptions" hint="Starting values come from this company's own history, not analyst forecasts.">
            <div className="mb-4 flex flex-wrap gap-2">
              {([["conservative", "Conservative"], ["base", "Consensus Base"], ["high_conviction", "High Conviction"]] as const)
                .map(([key, label]) => (
                  <button key={key}
                    onClick={() => {
                      setNote(null);
                      setControls({ ...controls, ...company.presets[key], growth_y5: null });
                    }}
                    className="rounded-full border border-slate-300 px-4 py-1.5 text-sm hover:bg-slate-100">{label}</button>
                ))}
              <button onClick={() => { setNote(null); setControls(controlsFrom(company)); }}
                className="px-2 text-sm text-slate-600 underline">Reset</button>
              <button onClick={matchPrice}
                className="rounded-full bg-blue-700 px-4 py-1.5 text-sm font-medium text-white sm:ml-auto">
                Reverse-DCF: Match Current Stock Price
              </button>
            </div>
            <div className="grid gap-6 md:grid-cols-3">
              <Slider big label="Revenue growth (Year 1)" help="How fast sales grow next year. Growth slows in later years."
                value={controls.growth_y1} min={-0.2} max={Math.max(1.1, controls.growth_y1)}
                onChange={(v) => set({ growth_y1: v, growth_y5: null })} />
              <Slider big label="Target operating margin" help="Cents of operating profit per dollar of sales by Year 5."
                value={controls.margin_y5} min={-0.1} max={0.75} onChange={(v) => set({ margin_y5: v })} />
              <Slider big label="Risk / discount rate (WACC)" help="The yearly return investors demand. Riskier means higher, which lowers value."
                value={controls.wacc} min={0.05} max={Math.max(0.2, controls.wacc)} onChange={(v) => set({ wacc: v })} />
            </div>
            {note && <p role="status" className="mt-4 rounded-lg bg-blue-50 p-3 text-sm text-blue-900">{note}</p>}

            <details className="mt-5 border-t border-slate-200 pt-4">
              <summary className="cursor-pointer font-semibold">Institutional Model &amp; Line Items</summary>
              <div className="mt-4 grid gap-5 md:grid-cols-2 lg:grid-cols-4">
                <Slider label="Terminal growth g" help="Forever growth after Year 5 (capped 1–4%)."
                  value={controls.terminal_g} min={0.01} max={0.04} onChange={(v) => set({ terminal_g: v })} />
                <Slider label="CapEx % of revenue" help="Spending on equipment and buildings."
                  value={controls.capex_pct} min={0} max={Math.max(0.4, controls.capex_pct)} onChange={(v) => set({ capex_pct: v })} />
                <Slider label="D&A % of revenue" help="Non-cash wear-and-tear expense, added back."
                  value={controls.da_pct} min={0} max={Math.max(0.2, controls.da_pct)} onChange={(v) => set({ da_pct: v })} />
                <Slider label="ΔNWC % of new revenue" help="Cash tied up in inventory and receivables as sales grow."
                  value={controls.nwc_pct} min={Math.min(-0.2, controls.nwc_pct)} max={Math.max(0.4, controls.nwc_pct)} onChange={(v) => set({ nwc_pct: v })} />
              </div>
              <div className="mt-5 grid gap-2 md:grid-cols-2 lg:grid-cols-4">
                <Slider label="Terminal RONIC" help="Return on new money invested after Year 5. Higher means growth costs less."
                  value={controls.terminal_roic ?? result?.dcf.terminal_roic ?? controls.wacc * 1.25} min={0.05}
                  max={Math.max(0.5, controls.terminal_roic ?? controls.wacc * 2)}
                  onChange={(v) => set({ terminal_roic: v })} />
                <div className="self-center text-sm text-slate-600">
                  {controls.terminal_roic === null ? `Automatic: ${result?.dcf.ronic_source ?? "…"}` : (
                    <button className="underline" onClick={() => set({ terminal_roic: null })}>
                      Reset to automatic
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-4 flex flex-wrap gap-6 text-sm">
                <Toggle label="Treat SBC as cash expense" checked={controls.sbc_as_cash} onChange={(v) => set({ sbc_as_cash: v })}
                  help="Reported operating margin already counts stock-based pay as an expense. Turning this on subtracts it a second time, as a harsh stress test." />
                <Toggle label="Mid-year discounting" checked={controls.mid_year} onChange={(v) => set({ mid_year: v })}
                  help="Cash arrives throughout the year, not all on December 31." />
              </div>
              {result && <Projections r={result} />}
            </details>
          </Card>

          {result && <Histogram r={result} />}
        </>
      )}
      <p className="pb-4 text-xs text-slate-500">
        Educational tool, not investment advice. A model is only as good as its assumptions.
      </p>
    </main>
  );
}

function Card({ title, hint, children }: { title?: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      {title && <h2 className="font-semibold">{title}</h2>}
      {hint && <p className="mb-3 text-sm text-slate-600">{hint}</p>}
      {children}
    </section>
  );
}

function Verdict({ r }: { r: Valuation }) {
  const up = r.upside >= 0;
  const multiple = r.dcf.implied_exit_ev_ebitda;
  const share = r.dcf.terminal_share_of_ev;
  return (
    <Card>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Current price" value={usd(r.price)} />
        <Stat label="Intrinsic fair value" value={usd(r.dcf.value_per_share)} />
        <Stat label={up ? "▲ Upside" : "▼ Downside"} value={pct(r.upside)}
          tone={up ? "text-emerald-700" : "text-red-700"} />
        <Stat label="Implied exit EV/EBITDA" value={multiple ? `${multiple.toFixed(1)}×` : "n/a"}
          sub="Compare with what similar companies trade at today" />
      </div>
      <div className={`mt-4 rounded-xl p-4 ${up ? "bg-emerald-50" : "bg-slate-100"}`}>
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">Bargain Detector</p>
        <p className="mt-1">{r.summary}</p>
        {r.reverse.wacc.solved && (
          <p className="mt-1 text-sm text-slate-600">
            With your operating assumptions, today&apos;s price implies a {pct(r.reverse.wacc.wacc!)} discount rate.
          </p>
        )}
        {share !== null && (
          <p className="mt-1 text-sm text-slate-600">
            {pct(share, 0)} of the business value comes from the years after Year 5.
          </p>
        )}
      </div>
    </Card>
  );
}

function Stat({ label, value, sub, tone = "" }: { label: string; value: string; sub?: string; tone?: string }) {
  return (
    <div>
      <p className="text-sm text-slate-600">{label}</p>
      <p className={`text-3xl font-bold ${tone}`}>{value}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  );
}

function Slider({ label, help, value, min, max, onChange, big }: {
  label: string; help: string; value: number; min: number; max: number;
  onChange: (v: number) => void; big?: boolean;
}) {
  return (
    <label className="block">
      <span className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        <span className={big ? "text-2xl font-bold" : "font-semibold"}>{pct(value)}</span>
      </span>
      <input type="range" className="w-full" min={min} max={max} step="any" value={value}
        aria-label={label} aria-valuetext={pct(value)}
        onKeyDown={(e) => {
          const d = ["ArrowRight", "ArrowUp"].includes(e.key) ? 0.005
            : ["ArrowLeft", "ArrowDown"].includes(e.key) ? -0.005 : 0;
          if (d) { e.preventDefault(); onChange(Math.min(max, Math.max(min, value + d))); }
        }}
        onChange={(e) => onChange(Number(e.target.value))} />
      <span className="block text-xs text-slate-500">{help}</span>
    </label>
  );
}

function Toggle({ label, help, checked, onChange }: {
  label: string; help: string; checked: boolean; onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2" title={help}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
      <span aria-label={help} className="cursor-help rounded-full border border-slate-400 px-1.5 text-xs">?</span>
    </label>
  );
}

function Projections({ r }: { r: Valuation }) {
  const rows = r.dcf.projections;
  const lines: [string, (x: (typeof rows)[number]) => string][] = [
    ["Revenue growth", (x) => pct(x.growth)], ["Revenue", (x) => millions(x.revenue)],
    ["Operating margin", (x) => pct(x.margin)], ["EBIT", (x) => millions(x.ebit)],
    ["Tax rate", (x) => pct(x.tax_rate)],
    ["NOPAT", (x) => millions(x.nopat)], ["+ D&A", (x) => millions(x.da)],
    ["− CapEx", (x) => millions(x.capex)], ["− Change in NWC", (x) => millions(x.dnwc)],
    ["− SBC", (x) => millions(x.sbc)], ["Free cash flow (FCFF)", (x) => millions(x.fcff)],
    ["Present value", (x) => millions(x.pv_fcff)],
  ];
  return (
    <div className="mt-5 overflow-x-auto">
      <table className="w-full min-w-[560px] text-right text-sm">
        <caption className="pb-2 text-left text-slate-600">
          $ millions. Terminal year: NOPAT {millions(r.dcf.terminal_nopat)}, reinvestment
          rate {pct(r.dcf.terminal_reinvestment_rate)} (g ÷ RONIC of {pct(r.dcf.terminal_roic)}),
          FCFF {millions(r.dcf.terminal_fcff)}. Enterprise value {millions(r.dcf.enterprise_value)},
          equity value {millions(r.dcf.equity_value)}.
          {r.dcf.year5_roic !== null && ` Year 5 ROIC ${pct(r.dcf.year5_roic)}.`}
        </caption>
        <thead>
          <tr className="border-b border-slate-300">
            <th className="text-left">Line item</th>
            {rows.map((x) => <th key={x.year}>Year {x.year}</th>)}
          </tr>
        </thead>
        <tbody>
          {lines.map(([name, f]) => (
            <tr key={name} className="border-b border-slate-100">
              <th scope="row" className="text-left font-normal">{name}</th>
              {rows.map((x) => <td key={x.year} className="py-1">{f(x)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Histogram({ r }: { r: Valuation }) {
  const { histogram: h, percentiles: p, execution_ms, probability_undervalued } = r.monte_carlo;
  const width = h[0].hi - h[0].lo;
  const last = h[h.length - 1];
  // Step outline from the left edge of each bin, closed to zero at both ends.
  const data = [
    { x: h[0].lo - width, count: 0 },
    ...h.map((b) => ({ x: b.lo, count: b.count })),
    { x: last.hi, count: 0 },
  ];
  const lo = Math.min(data[0].x, r.price - width);
  const hi = Math.max(last.hi, r.price + width);
  return (
    <Card title="Monte Carlo: range of fair values"
      hint={`${pct(probability_undervalued, 0)} of scenarios are worth more than today's price. The chart shows the middle 99%.`}>
      <span className="inline-block rounded-full bg-slate-100 px-3 py-1 text-xs font-medium">
        Computed 10,000 scenarios in {execution_ms.toFixed(1)} ms
      </span>
      <div className="mt-2 h-64">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 22, right: 56, left: 0, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="#e5e7eb" />
            <XAxis dataKey="x" type="number" domain={[lo, hi]} tickFormatter={(v) => `$${Math.round(v)}`} fontSize={12} />
            <YAxis fontSize={12} width={44} />
            <Tooltip formatter={(v) => [Number(v).toLocaleString(), "Scenarios"]}
              labelFormatter={(v) => `From ${usd(Number(v))}`} />
            <Area type="stepAfter" dataKey="count" stroke="#2a78d6" fill="#2a78d6" fillOpacity={0.35} isAnimationActive={false} />
            <ReferenceLine x={r.price} stroke="#14171f" strokeWidth={2} strokeDasharray="5 3"
              label={{ value: `Price ${usd(r.price)}`, position: "top", fontSize: 12 }} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <dl className="mt-2 grid grid-cols-5 text-center text-sm">
        {([["10th", p.p10], ["25th", p.p25], ["Median", p.p50], ["75th", p.p75], ["90th", p.p90]] as const).map(([k, v]) => (
          <div key={k}><dt className="text-slate-500">{k}</dt><dd className="font-semibold">{usd(v)}</dd></div>
        ))}
      </dl>
    </Card>
  );
}

function Heatmap({ r }: { r: Valuation }) {
  const { waccs, terminal_gs, values } = r.sensitivity;
  const color = (v: number) => {
    const gap = v / r.price - 1;
    const alpha = 0.12 + Math.min(Math.abs(gap), 0.5) * 0.9;
    return gap > 0 ? `rgba(42,120,214,${alpha})` : `rgba(227,73,72,${alpha})`;
  };
  const w = ["−1.0%", "−0.5%", "Base", "+0.5%", "+1.0%"];
  const g = ["−0.5%", "−0.25%", "Base", "+0.25%", "+0.5%"];
  return (
    <Card title="Sensitivity: discount rate × terminal growth"
      hint="★ and blue mark a bargain (value above today's price). Red is below it.">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[380px] border-separate border-spacing-0.5 text-center text-sm">
          <thead>
            <tr>
              <th className="text-left text-xs font-normal text-slate-500">WACC ↓ g →</th>
              {terminal_gs.map((x, i) => <th key={i}>{g[i]}<div className="text-xs font-normal text-slate-500">{pct(x, 2)}</div></th>)}
            </tr>
          </thead>
          <tbody>
            {values.map((row, i) => (
              <tr key={i}>
                <th scope="row" className="text-left">{w[i]}<div className="text-xs font-normal text-slate-500">{pct(waccs[i])}</div></th>
                {row.map((v, j) => (
                  <td key={j} style={{ background: v === null ? "#e5e7eb" : color(v) }}
                    className={`rounded py-3 ${i === 2 && j === 2 ? "font-bold outline-2 outline-slate-900" : ""}`}>
                    {v === null ? "n/a" : `${v > r.price ? "★ " : ""}$${v.toFixed(v < 100 ? 2 : 0)}`}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
