# MuleShield - Part 3: Decision Engine + API

Wraps Part 2's detectors in a FastAPI backend. **Everything is simulated:** no payment is sent,
blocked or frozen anywhere. "Block" and "lien" are labels in our own database.

## Folder layout (Parts 1-3 together)
```
muleshield/
  data_gen/generator.py   Part 1
  detect/                 Part 2  (graph_builder.py, features.py, run_part2.py)
  api/                    Part 3  (main.py, decision.py, db.py, test_api.py)
  data/transactions.csv   made by Part 1
  requirements.txt
```
Unzip all parts into the same `muleshield/` folder.

## Run it
```bash
pip install -r requirements.txt
python data_gen/generator.py --out data        # only if data/transactions.csv doesn't exist yet
cd api
uvicorn main:app --reload                       # then open http://127.0.0.1:8000/docs
```
Interactive docs at `/docs` let you try every endpoint with no extra tools.
Demo shortcut: `POST /replay` with body `{}` pushes the whole synthetic dataset through the pipeline.

## What happens to each payment (`POST /transactions`)
validate -> update graph + run detectors -> score -> decision -> audit log -> case + simulated holds

| Score | Action | What the API returns |
|---|---|---|
| 0-40 | `approve` | "Payment approved." |
| 41-75 | `warn` | warning text + `cooling_off_until` (event time + 15 min) |
| 76-100 | `block` | decline text; the two accounts get `lien_simulated`, the rest of the case `flagged_for_review` |

Every response includes `score`, `reasons[]`, `alert_id`. Every decision is saved to SQLite, so a reviewer can see why.

## Cases (alerts)
Flagged payments are grouped into **cases**: a connected group of accounts is one case, not one alert per payment.
If two cases turn out to share an account they merge. An analyst can set a case to
`investigating`, `closed` or `false_positive`; `false_positive` releases the simulated holds.

## Endpoints
| Endpoint | Use |
|---|---|
| `POST /transactions` | score one payment |
| `GET /transactions`, `/transactions/{id}` | audit log (filters: `action`, `min_score`, `account`) |
| `GET /alerts`, `/alerts/{id}`, `PATCH /alerts/{id}` | cases for the investigation panel |
| `GET /accounts` | accounts under a simulated hold |
| `GET /stats` | dashboard counters |
| `GET /graph?account=...&hops=2` | nodes + edges for the graph view (Part 4) |
| `POST /replay`, `POST /reset`, `GET /health` | demo helpers |

## Test it
```bash
cd api && python -m pytest -q      # 8 tests, uses a temporary database
```

## Result of replaying the full synthetic dataset (5,198 txns)
- 5,157 approved, 32 warned, 9 blocked. **Same as Part 2** (41 flagged, 9 blocked), so the API adds no errors.
- 5 cases opened, one per attack type: fan-out, fan-in, circular, shared device, dormant.
- 0 cases for legitimate traffic, including the kirana shops.
- Engine time about 0.02 ms median per event. This is engine time only, not full request time, so it is **not** the 50 ms end-to-end target.

## Limits to mention
- Events must arrive roughly in time order; out-of-order ones are processed but marked `late_event: true`.
- The graph is in memory and rebuilt from the saved log on restart.
- No login on the API. Fine for a local demo, not for anything real.
- Single process; a lock keeps it consistent.
