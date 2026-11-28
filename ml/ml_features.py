"""
MuleShield - Part 5a: turn transactions into rows a machine-learning model can learn from.

Every row uses ONLY information available at the moment of the payment
(graph signals from the Part 2 engine + a few simple amount/time/history values).
The rule score and the labels are kept aside: the model never sees them as inputs.
"""
import math
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "detect"))
sys.path.insert(0, str(ROOT / "data_gen"))
from features import FeatureEngine  # noqa: E402  (Part 2)
from generator import build        # noqa: E402  (Part 1)

FEATURES = [
    # graph signals (from Part 2)
    "sender_fan_in", "sender_fan_out", "sender_pass_through", "receiver_fan_in",
    "max_accounts_on_shared_infra", "in_cycle", "receiver_inactive_days",
    # extra signals
    "log_amount", "hour", "amount_just_under_5000",
    "receiver_fan_out", "receiver_pass_through", "sender_prior_payments", "receiver_prior_payments",
    "receiver_typical_payment",   # log10 of the typical incoming amount in the last 5 min (small = shop-like)
]


def vector(engine, ev, res):
    """Feature vector for one payment, called right after engine.process(ev)."""
    f, g, t, amt = res["features"], engine.g, ev["t"], ev["amount"]
    rs = engine.fan_stats(ev["receiver"], t)
    row = {
        **{k: f[k] for k in ("sender_fan_in", "sender_fan_out", "sender_pass_through", "receiver_fan_in",
                              "max_accounts_on_shared_infra", "in_cycle", "receiver_inactive_days")},
        "log_amount": math.log10(amt + 1),
        "hour": t.hour,
        "amount_just_under_5000": int(4000 <= amt < 5000),
        "receiver_fan_out": rs["fan_out"],
        "receiver_pass_through": rs["pass_through"],
        "sender_prior_payments": len(g.out[ev["sender"]]),
        "receiver_prior_payments": len(g.inc[ev["receiver"]]),
        "receiver_typical_payment": math.log10(rs["median_in"] + 1),
    }
    return [float(row[k]) for k in FEATURES]


def dataset(seed):
    """Generate one synthetic world (Part 1) and extract features. Returns lists, one entry per payment."""
    world = build(seed)
    eng = FeatureEngine()
    X, y, scenario, rule_score = [], [], [], []
    for tx in world.txns:
        ev = dict(tx)
        ev["t"] = datetime.fromisoformat(tx["timestamp"])
        res = eng.process(ev)
        X.append(vector(eng, ev, res))
        y.append(int(tx["label"]))
        scenario.append(tx["scenario"])
        rule_score.append(res["score"])
    return X, y, scenario, rule_score
