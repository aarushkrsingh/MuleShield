# MuleShield: how to run everything

Needs **Python 3.10 or newer** (check with `python --version`) and a browser. No Docker, no database server.

## 1. One-time setup
```bash
cd muleshield
pip install -r requirements.txt
```
(If `pip` is not found, use `python -m pip install -r requirements.txt`.)

## 2. Start the app (this is all you need for the demo)
```bash
cd api
python -m uvicorn main:app
```
Open **http://127.0.0.1:8000** in your browser, then click **Load demo data** (top right).
You will see the numbers fill in, 5 cases appear, and a network graph. Click a case, then click rows in the payments table.
Stop the app with `Ctrl+C`.

## 3. Turn on the ML model as well (optional)
Stop the app, then start it again with the hybrid scorer. Click **Reset**, then **Load demo data** again to re-score.
- Mac / Linux: `MULESHIELD_SCORER=hybrid python -m uvicorn main:app`
- Windows PowerShell: `$env:MULESHIELD_SCORER="hybrid"; python -m uvicorn main:app`
- Windows cmd: `set MULESHIELD_SCORER=hybrid` then `python -m uvicorn main:app`

## 4. Run the pieces on their own (to show each team member's part)
| Part | Command (run from inside `muleshield/`) | What you get |
|---|---|---|
| 1 Data generator | `cd data_gen && python generator.py --seed 42 --out ../data` | `data/transactions.csv`, `accounts.csv` |
| 2 Detectors | `cd detect && python run_part2.py` | scored CSV + precision/recall report |
| 3 API | `cd api && python -m uvicorn main:app` then open `/docs` | try each endpoint in the browser |
| 3 API tests | `cd api && python -m pytest -q` | 8 passing tests |
| 4 Dashboard | opens with the API at `/` | the dashboard |
| 5 ML | `cd ml && python train.py` | comparison tables, saves the model |

## 5. Live demo script (3 minutes)
1. Open the dashboard. Say: "Everything here is synthetic, nothing real."
2. Click **Load demo data**. Point at the tiles: 5,198 payments, a handful blocked.
3. Click **Case #1**. Show the graph: one hub fanning out to many accounts. Read the "Why it was flagged" sentence.
4. Click **Case #4** (circular): show the loop in the graph.
5. In the Payments table, click a warned row: show "Why this score" and the signals.
6. Click **False positive** on a case to show an investigator releasing the simulated hold.
7. Say the limits out loud: synthetic data, rules-based first, ML is a baseline, no real bank connection.

## If something goes wrong
| Problem | Fix |
|---|---|
| `No module named ...` | run step 1 again |
| `SyntaxError` near `str | None` | your Python is older than 3.10 |
| Page says "Can't reach the API" | the `uvicorn` window is not running |
| Port 8000 already in use | add `--port 8001` and open that address |
| Hybrid mode crashes at start | run `cd ml && python train.py` once |
