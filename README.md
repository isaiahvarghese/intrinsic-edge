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

Needs Python 3.11+ and Node 20.9+.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export SEC_USER_AGENT="IntrinsicEdge isaiahtvarghese@gmail.com"   # required for SEC EDGAR
pytest
uvicorn main:app --reload --port 8000

# second terminal
cd frontend
npm install
npm run dev            # http://localhost:3000
```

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
- **App terminal value** (`steady_state`): net CapEx (CapEx - D&A) is scaled by
  g / average Stage 1 growth. For heavy investors such as MSFT this lifts terminal FCFF
  far above Year 5, so check the drawer.
- **Mid-year discounting** applies to Stage 1 only; terminal value is discounted 5 full years.
- **"Consensus Base"** is derived from company history. No analyst estimates are used.
  Year 1 growth is capped at 35%.
- **Equity risk premium** is fixed at 4.5% (`compute_wacc`).
- **Monte Carlo** draws one growth shift (sd 3 pts) and margin shift (sd 2.5 pts) per run,
  and a triangular WACC (+/-1.5 pts), all independent.
- Not suited to banks, insurers or REITs. Operating leases are not treated as debt.

## Snapshot data

Prices are the 2026-11-27 close; the 10Y yield (5.08%) is from 2026-12-03. Sources are
listed in each `backend/data/*.json`. Figures have not been independently audited.
