"""
MuleShield - Part 3c: FastAPI backend

    cd api
    uvicorn main:app --reload        # docs at http://127.0.0.1:8000/docs

Pipeline for every POST /transactions:
    validate -> graph update + detectors (Part 2) -> decision (approve/warn/block)
    -> audit log in SQLite -> alert/case + simulated holds if flagged

Everything is simulated: no real payment is sent, blocked or frozen.
"""
import csv
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "detect"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import FeatureEngine  # noqa: E402  (Part 2)
import db  # noqa: E402
import decision  # noqa: E402

DB_PATH = os.environ.get("MULESHIELD_DB", str(Path(__file__).resolve().parent / "mule_api.db"))
HOLD_RANK = {"normal": 0, "watch": 1, "flagged_for_review": 2, "lien_simulated": 3}
CASE_STATUSES = {"open", "investigating", "closed", "false_positive"}


# ------------------------------------------------------------------ state
SCORER = os.environ.get("MULESHIELD_SCORER", "rules")      # "rules" (Part 2) or "hybrid" (rules + ML, Part 5)


def make_engine():
    if SCORER == "hybrid":
        sys.path.insert(0, str(ROOT / "ml"))
        from hybrid import HybridEngine  # noqa: E402  (needs ml/mule_rf.joblib: run ml/train.py)
        return HybridEngine()
    return FeatureEngine()


def to_event(row):
    ev = {k: row[k] for k in ("txn_id", "sender", "receiver", "amount", "device_id", "ip", "geo", "timestamp")}
    ev["t"] = datetime.fromisoformat(ev["timestamp"])
    return ev


class State:
    def __init__(self):
        self.lock = threading.RLock()
        self.conn = db.connect(DB_PATH)
        self.rebuild_engine()

    def rebuild_engine(self):
        """The graph lives in memory, so after a restart we rebuild it from the saved audit log."""
        self.engine = make_engine()
        self.latest = None
        for r in self.conn.execute("SELECT * FROM transactions ORDER BY timestamp, txn_id"):
            ev = to_event(r)
            self.engine.process(ev)
            self.latest = ev["t"]


S = State()
app = FastAPI(title="MuleShield API", version="0.3",
              description="Simulated mule-risk scoring. No real payments, no real freezes.")


# ---------------------------------------------------------------- models
class TxnIn(BaseModel):
    txn_id: str = Field(min_length=1)
    sender: str = Field(min_length=1)
    receiver: str = Field(min_length=1)
    amount: float = Field(gt=0)
    device_id: str
    ip: str
    geo: str
    timestamp: datetime

    @field_validator("timestamp")
    @classmethod
    def naive(cls, v):                      # engine compares times, so keep them all timezone-free
        return v.replace(tzinfo=None)

    @model_validator(mode="after")
    def different_parties(self):
        if self.sender == self.receiver:
            raise ValueError("sender and receiver must be different accounts")
        return self


class CaseUpdate(BaseModel):
    status: str | None = None
    notes: str | None = None


class ReplayIn(BaseModel):
    path: str = "data/transactions.csv"     # must be inside the project's data/ folder
    limit: int | None = Field(default=None, gt=0)


# ------------------------------------------------------------- core logic
def set_hold(account, status, alert_id, now):
    row = S.conn.execute("SELECT status FROM account_status WHERE account=?", (account,)).fetchone()
    if row and HOLD_RANK[row["status"]] >= HOLD_RANK[status]:
        return
    S.conn.execute("INSERT OR REPLACE INTO account_status VALUES (?,?,?,?)", (account, status, alert_id, now))


def case_accounts(ev):
    """The accounts tied to this payment: both parties + anyone sharing their device / IP."""
    g = S.engine.g
    accs = {ev["sender"], ev["receiver"]}
    for acc in (ev["sender"], ev["receiver"]):
        for node in g.infra_of(acc):
            if g.accounts_on(node) >= 3:
                accs.update(g.G.predecessors(node))
    return accs


def upsert_case(ev, res, dec):
    """Attach this flagged payment to an open case that shares an account, or open a new one."""
    now = ev["timestamp"]
    accs = case_accounts(ev)
    open_cases = S.conn.execute("SELECT * FROM alerts WHERE status IN ('open','investigating')").fetchall()
    hits = [c for c in open_cases if accs & set(json.loads(c["accounts"]))]

    reasons, max_score, count = list(res["reasons"]), res["score"], 1
    if not hits:
        cur = S.conn.execute("INSERT INTO alerts (created_at) VALUES (?)", (now,))
        alert_id = cur.lastrowid
    else:
        alert_id = hits[0]["id"]
        reasons = json.loads(hits[0]["reasons"]) + reasons
        max_score = max(max_score, hits[0]["max_score"])
        count += hits[0]["txn_count"]
        for other in hits:
            accs |= set(json.loads(other["accounts"]))
            if other["id"] != alert_id:          # two cases turned out to be one network: merge them
                reasons = json.loads(other["reasons"]) + reasons
                count += other["txn_count"]
                max_score = max(max_score, other["max_score"])
                S.conn.execute("UPDATE alerts SET status='merged' WHERE id=?", (other["id"],))
                S.conn.execute("UPDATE transactions SET alert_id=? WHERE alert_id=?", (alert_id, other["id"]))
                S.conn.execute("UPDATE account_status SET alert_id=? WHERE alert_id=?", (alert_id, other["id"]))
    unique = list(dict.fromkeys(reasons))[-8:]
    S.conn.execute(
        "UPDATE alerts SET severity=?, max_score=?, txn_count=?, accounts=?, reasons=?, updated_at=? WHERE id=?",
        ("high" if max_score > 75 else "medium", max_score, count, json.dumps(sorted(accs)),
         json.dumps(unique), now, alert_id))

    if dec["action"] == "block":
        for acc, status in decision.lien_plan(ev["sender"], ev["receiver"], accs).items():
            set_hold(acc, status, alert_id, now)
    else:
        for acc in (ev["sender"], ev["receiver"]):
            set_hold(acc, "watch", alert_id, now)
    return alert_id


class Duplicate(Exception):
    pass


def process_event(ev, commit=True):
    with S.lock:
        if S.conn.execute("SELECT 1 FROM transactions WHERE txn_id=?", (ev["txn_id"],)).fetchone():
            raise Duplicate(ev["txn_id"])
        late = S.latest is not None and ev["t"] < S.latest
        t0 = time.perf_counter()
        res = S.engine.process(ev)
        dec = decision.decide(res["score"], ev["t"])
        ms = (time.perf_counter() - t0) * 1000
        S.latest = max(ev["t"], S.latest) if S.latest else ev["t"]

        alert_id = upsert_case(ev, res, dec) if res["score"] > 40 else None
        S.conn.execute(
            "INSERT INTO transactions (txn_id,timestamp,sender,receiver,amount,device_id,ip,geo,score,band,action,"
            "cooling_off_until,reasons,features,alert_id,process_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ev["txn_id"], ev["timestamp"], ev["sender"], ev["receiver"], ev["amount"], ev["device_id"], ev["ip"],
             ev["geo"], res["score"], res["band"], dec["action"], dec["cooling_off_until"],
             json.dumps(res["reasons"]), json.dumps(res["features"]), alert_id, ms))
        if commit:
            S.conn.commit()
        return {"txn_id": ev["txn_id"], "score": res["score"], "band": res["band"], "action": dec["action"],
                "message": dec["message"], "cooling_off_until": dec["cooling_off_until"],
                "reasons": res["reasons"], "alert_id": alert_id, "late_event": late}


def row_to_txn(r):
    d = dict(r)
    d["reasons"] = json.loads(d["reasons"])
    d["features"] = json.loads(d["features"])
    return d


# -------------------------------------------------------------- endpoints
@app.get("/health")
def health():
    return {"status": "ok", "simulated": True, "scorer": SCORER}


@app.post("/transactions")
def post_transaction(txn: TxnIn):
    ev = txn.model_dump()
    ev["timestamp"] = txn.timestamp.isoformat()
    ev["t"] = txn.timestamp
    try:
        return process_event(ev)
    except Duplicate:
        raise HTTPException(409, f"txn_id {txn.txn_id} was already processed")


@app.get("/transactions")
def list_transactions(limit: int = 50, action: str | None = None, min_score: int = 0, account: str | None = None):
    q, args = "SELECT * FROM transactions WHERE score>=?", [min_score]
    if action:
        q += " AND action=?"
        args.append(action)
    if account:
        q += " AND (sender=? OR receiver=?)"
        args += [account, account]
    q += " ORDER BY timestamp DESC, txn_id DESC LIMIT ?"
    args.append(min(limit, 500))
    return [row_to_txn(r) for r in S.conn.execute(q, args)]


@app.get("/transactions/{txn_id}")
def get_transaction(txn_id: str):
    r = S.conn.execute("SELECT * FROM transactions WHERE txn_id=?", (txn_id,)).fetchone()
    if not r:
        raise HTTPException(404, "unknown txn_id")
    return row_to_txn(r)


def case_row(c):
    d = dict(c)
    d["accounts"] = json.loads(d["accounts"])
    d["reasons"] = json.loads(d["reasons"])
    return d


@app.get("/alerts")
def list_alerts(status: str | None = None):
    q = "SELECT * FROM alerts WHERE status!='merged'" + (" AND status=?" if status else "")
    q += " ORDER BY max_score DESC, id DESC"
    return [case_row(c) for c in S.conn.execute(q, [status] if status else [])]


@app.get("/alerts/{alert_id}")
def get_alert(alert_id: int):
    c = S.conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
    if not c:
        raise HTTPException(404, "unknown alert")
    d = case_row(c)
    d["transactions"] = [row_to_txn(r) for r in S.conn.execute(
        "SELECT * FROM transactions WHERE alert_id=? ORDER BY timestamp", (alert_id,))]
    d["account_status"] = {r["account"]: r["status"] for r in S.conn.execute(
        "SELECT * FROM account_status WHERE alert_id=?", (alert_id,))}
    return d


@app.patch("/alerts/{alert_id}")
def update_alert(alert_id: int, body: CaseUpdate):
    with S.lock:
        c = S.conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        if not c:
            raise HTTPException(404, "unknown alert")
        if body.status is not None:
            if body.status not in CASE_STATUSES:
                raise HTTPException(422, f"status must be one of {sorted(CASE_STATUSES)}")
            S.conn.execute("UPDATE alerts SET status=? WHERE id=?", (body.status, alert_id))
            if body.status == "false_positive":          # analyst says it was legit: release the simulated holds
                S.conn.execute("UPDATE account_status SET status='normal' WHERE alert_id=?", (alert_id,))
        if body.notes is not None:
            S.conn.execute("UPDATE alerts SET notes=? WHERE id=?", (body.notes, alert_id))
        S.conn.commit()
    return get_alert(alert_id)


@app.get("/accounts")
def list_accounts(status: str | None = None):
    q = "SELECT * FROM account_status WHERE status!='normal'" + (" AND status=?" if status else "")
    return [dict(r) for r in S.conn.execute(q, [status] if status else [])]


@app.get("/stats")
def stats():
    c = S.conn
    actions = {r["action"]: r["n"] for r in c.execute("SELECT action, COUNT(*) n FROM transactions GROUP BY action")}
    ms = sorted(r[0] for r in c.execute("SELECT process_ms FROM transactions"))
    return {
        "transactions": sum(actions.values()),
        "approved": actions.get("approve", 0), "warned": actions.get("warn", 0), "blocked": actions.get("block", 0),
        "open_cases": c.execute("SELECT COUNT(*) FROM alerts WHERE status IN ('open','investigating')").fetchone()[0],
        "accounts_on_hold": {r["status"]: r["n"] for r in c.execute(
            "SELECT status, COUNT(*) n FROM account_status WHERE status!='normal' GROUP BY status")},
        "engine_ms_median": round(ms[len(ms) // 2], 3) if ms else None,
        "engine_ms_p95": round(ms[int(len(ms) * .95)], 3) if ms else None,
        "note": "engine time only (in-process); excludes HTTP and database write time",
    }


@app.get("/graph")
def graph(account: str, hops: int = 2, max_nodes: int = 120):
    """Neighbourhood of one account, shaped for a graph view (nodes + edges)."""
    G = S.engine.g.G
    if account not in G:
        raise HTTPException(404, "account not seen yet")
    hops, max_nodes = min(max(hops, 1), 4), min(max_nodes, 300)
    seen, queue = {account: 0}, deque([account])
    while queue:
        n = queue.popleft()
        if seen[n] >= hops or (n != account and G.degree(n) > 80):   # busy hubs (shops) are shown, not expanded
            continue
        for m in set(G.successors(n)) | set(G.predecessors(n)):
            if m not in seen and len(seen) < max_nodes:
                seen[m] = seen[n] + 1
                queue.append(m)

    status = {r["account"]: r["status"] for r in S.conn.execute("SELECT * FROM account_status")}
    nodes = []
    for n in seen:
        kind = G.nodes[n]["kind"]
        node = {"id": n, "kind": kind, "hops": seen[n]}
        if kind == "account":
            r = S.conn.execute("SELECT MAX(score) m FROM transactions WHERE sender=? OR receiver=?", (n, n)).fetchone()
            node.update(hold=status.get(n, "normal"), max_score=r["m"] or 0)
        nodes.append(node)

    agg = {}
    for u, v, d in G.subgraph(seen).edges(data=True):
        key = (u, v, d["rel"])
        e = agg.setdefault(key, {"source": u, "target": v, "rel": d["rel"], "count": 0, "amount": 0.0})
        e["count"] += 1
        e["amount"] += d.get("amount", 0.0)
    return {"center": account, "nodes": nodes, "edges": list(agg.values()), "truncated": len(seen) >= max_nodes}


@app.post("/replay")
def replay(body: ReplayIn):
    """Feed the synthetic dataset through the live pipeline (for demos)."""
    p = (ROOT / body.path).resolve()
    if not str(p).startswith(str((ROOT / "data").resolve())) or not p.is_file():
        raise HTTPException(400, "path must be an existing file inside the project's data/ folder")
    with open(p) as f:
        rows = sorted(csv.DictReader(f), key=lambda r: r["timestamp"])
    if body.limit:
        rows = rows[:body.limit]
    done = dup = 0
    for r in rows:
        ev = {k: r[k] for k in ("txn_id", "sender", "receiver", "device_id", "ip", "geo", "timestamp")}
        ev["amount"] = float(r["amount"])
        ev["t"] = datetime.fromisoformat(r["timestamp"])
        try:
            process_event(ev, commit=False)
            done += 1
        except Duplicate:
            dup += 1
    S.conn.commit()
    return {"processed": done, "skipped_duplicates": dup, "stats": stats()}


@app.post("/reset")
def reset():
    with S.lock:
        db.reset(S.conn)
        S.rebuild_engine()
    return {"status": "cleared"}


# ------------------------------------------------------------- dashboard (Part 4)
@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/dashboard/")


if (ROOT / "dashboard").is_dir():
    app.mount("/dashboard", StaticFiles(directory=str(ROOT / "dashboard"), html=True), name="dashboard")
