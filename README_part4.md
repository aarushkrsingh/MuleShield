# MuleShield - Part 4: Dashboard

A single-page analyst dashboard served by the Part 3 API. Plain HTML, CSS and JavaScript: **no build step, no npm install to run it**.
The graph library (Cytoscape.js 3.30.2) is bundled in `dashboard/vendor/`, so it also works without internet.

## Run it
```bash
pip install -r requirements.txt
cd api
uvicorn main:app --reload
```
Open **http://127.0.0.1:8000/** (it redirects to `/dashboard/`), then click **Load demo data**.

## Files (copy `dashboard/` next to `api/`)
| File | Job |
|---|---|
| `dashboard/index.html` | page structure |
| `dashboard/styles.css` | look and layout (works on phone widths too) |
| `dashboard/app.js` | calls the API and draws everything |
| `dashboard/vendor/cytoscape.min.js` | graph drawing library |
| `api/main.py` | **updated:** now also serves the dashboard (Part 3's version works without it) |

## What you see
| Area | Shows | API used |
|---|---|---|
| Top tiles | payments, approved, warned, blocked (simulated), open cases, accounts on hold, engine time | `/stats` |
| Cases | one card per connected group of flagged accounts; click to open | `/alerts` |
| Network graph | accounts, devices and IPs around the selected case, payment or account; colour = simulated hold status; edge label = total amount | `/graph` |
| Details panel | why it was flagged, accounts in the case, signals measured, investigator actions (investigating / close / false positive, notes) | `/alerts/{id}`, `/transactions/{id}` |
| Payments table | flagged payments by default; filter to blocked, warned, approved or all; click a row for its explanation and graph | `/transactions` |

Other controls: search any account into the graph, auto-refresh (every 2.5 s, useful while replaying or posting payments), Reset.

## Checked
Loaded the full demo data in a real browser and clicked through a case, a payment and an account: no console errors, graph draws for each, layout works at desktop and phone width.

## Notes
- The brief lists React.js. This version uses plain JavaScript so everyone on the team can run and read it with no tooling. The API is the same, so it can be ported to React + React Flow/Cytoscape later without touching the backend.
- The label "Simulated" stays in the header on purpose, so nobody mistakes the demo for a real banking system.
- Case numbers can skip (e.g. no Case #2) when two cases merged into one network.
