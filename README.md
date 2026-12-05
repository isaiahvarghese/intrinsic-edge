# IntrinsicEdge

DCF, reverse-DCF and Monte Carlo valuation sandbox. Educational, not investment advice.

## Layout

```
backend/
  main.py                  FastAPI app
  engine/dcf.py            6-step DCF, WACC, sensitivity grid (one vectorised core)
  engine/reverse_dcf.py    Brent solvers: implied growth, implied WACC
  engine/monte_carlo.py    10,000 scenarios in NumPy
  services/                SEC EDGAR, yfinance, fallback, normalisation
  data/                    NVDA / AAPL / MSFT snapshots
  tests/
frontend/
  src/app/page.tsx         Dashboard
  src/lib/api.ts           Typed API client
```

## Run

Needs Python 3.11+ and Node 20.9+ (tested on 20.18 and 22.23). `package.json` pins
`magic-string` to 0.30 because 1.x breaks the Tailwind build on older Node releases.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export SEC_USER_AGENT="IntrinsicEdge you@yourdomain.com"   # required for SEC EDGAR
pytest
uvicorn main:app --reload --port 8000

# second terminal
cd frontend
npm install
npm run dev            # http://localhost:3000
```

Hosted deployments: set `FINNHUB_API_KEY` and `SEC_USER_AGENT` on the backend. Yahoo
rejects many cloud servers. Check Finnhub's licence terms before showing its data publicly.

`INTRINSIC_OFFLINE=1` uses only the snapshots. `BACKEND_URL` points the frontend elsewhere.

## API

| Method | Path |
|---|---|
| GET | `/api/v1/financials/{ticker}` |
| POST | `/api/v1/valuation` (DCF, Monte Carlo, sensitivity, reverse DCF) |
| POST | `/api/v1/reverse-dcf/growth`, `/api/v1/reverse-dcf/wacc` |
| POST | `/api/v1/monte-carlo` |

POST body: `{"ticker": "AAPL", "overrides": {"growth_y1": 0.1, "wacc": 0.09}}`

## Modelling choices to know about

- **Benchmark conventions.** $2,750.38M needs margins 20.5, 21.0, 21.5, 22.0, 22.0%,
  line items rounded to cents, and terminal FCFF = Year 5 FCFF x (1+g). A linear margin
  path gives $2,745.16M. These settings are used by the benchmark test only.
- **Tax rate** fades from the historical effective rate (clipped 0-35%) to a Year 5 target:
  below 0% or above 25% goes to 21%; under 15% goes to 15.5%; 15-25% is held.
- **App terminal value** (`value_driver`): NOPAT6 x (1 - g/RONIC) / (WACC - g).
  RONIC = max(WACC, min(Year 5 ROIC, 2 x WACC)); 1.25 x WACC without positive invested capital.
- **Invested capital** = non-cash NWC + net PP&E + goodwill + intangibles, rolled forward by
  CapEx - D&A + change in NWC.
- **SBC toggle is off by default.** GAAP operating margin already includes SBC expense,
  so turning the toggle on deducts it a second time.
- **Mid-year discounting** uses 0.5 to 4.5 for Years 1-5; terminal value is discounted 5.0.
  This is conservative: if Year 6+ cash also arrives mid-year, 4.5 would be consistent.
- **"Consensus Base"** is derived from company history. No analyst estimates are used.
  Year 1 growth is capped at 35%.
- **Equity risk premium** is fixed at 4.5% (`compute_wacc`).
- **Monte Carlo** draws growth (sd 3 pts), margin (2.5), WACC (0.6) and terminal g (0.5)
  from a multivariate normal using a Cholesky factor. Runs in NumPy on the backend.
- Not suited to banks, insurers or REITs. Operating leases are not treated as debt.

## Snapshot data

Prices are the 2026-11-27 close; the 10Y yield (5.08%) is from 2026-12-03. Sources are
listed in each `backend/data/*.json`. Figures were transcribed from web pages by an AI
reading tool and have not been independently audited.
