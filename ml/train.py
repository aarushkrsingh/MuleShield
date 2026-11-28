"""
MuleShield - Part 5b: train the baseline model and compare it honestly with the rules.

    cd ml && python train.py

Honest-testing setup:
  * Part 1's generator is seeded, and every seed makes a DIFFERENT set of attacks.
  * Train on seeds 1-10.  Test on seeds 101-103 (never seen in training).
  * Seed 42 (the demo dataset in data/) is in neither set.
"""
import statistics
import time
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score

from ml_features import FEATURES, dataset

TRAIN_SEEDS = range(1, 11)
TEST_SEEDS = [101, 102, 103]
# Signals about NETWORK STRUCTURE only. The other features (amount, hour, account age) are things our own
# generator happens to do differently in attacks, so a model can "cheat" on them without learning any graph pattern.
GRAPH_COLS = [FEATURES.index(n) for n in (
    "sender_fan_in", "sender_fan_out", "sender_pass_through", "receiver_fan_in", "max_accounts_on_shared_infra",
    "in_cycle", "receiver_inactive_days", "receiver_fan_out", "receiver_pass_through",
    "receiver_typical_payment")]   # last one lets the model tell a busy shop from a collector
SCENARIOS = ["fanout", "fanin", "circular", "shared_device", "dormant"]
OUT = Path(__file__).resolve().parent


def stack(seeds):
    X, y, sc, rs = [], [], [], []
    for s in seeds:
        a, b, c, d = dataset(s)
        X += a; y += b; sc += c; rs += d
    return np.array(X), np.array(y), np.array(sc), np.array(rs)


def new_model():
    return RandomForestClassifier(n_estimators=100, min_samples_leaf=2, class_weight="balanced_subsample",
                                  random_state=0, n_jobs=1)


def metrics(y, pred):
    tp = int(((pred == 1) & (y == 1)).sum()); fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum()); tn = int(((pred == 0) & (y == 0)).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, precision=p, recall=r, f1=f1, fpr=fp / (fp + tn) if fp + tn else 0.0)


def row(name, m):
    return (f"  {name:28s} P={m['precision']:.2f}  R={m['recall']:.2f}  F1={m['f1']:.2f}  "
            f"FPR={m['fpr']:.4f}  (TP={m['tp']} FP={m['fp']} FN={m['fn']} TN={m['tn']})")


if __name__ == "__main__":
    t0 = time.time()
    Xtr, ytr, sctr, rstr = stack(TRAIN_SEEDS)
    Xte, yte, scte, rste = stack(TEST_SEEDS)
    L = [f"Train: seeds {TRAIN_SEEDS.start}-{TRAIN_SEEDS.stop - 1}: {len(ytr)} payments, {ytr.sum()} mule",
         f"Test : seeds {TEST_SEEDS}: {len(yte)} payments, {yte.sum()} mule (unseen attack instances)"]

    model_all = new_model().fit(Xtr, ytr)                         # every feature
    model = new_model().fit(Xtr[:, GRAPH_COLS], ytr)              # graph signals only  (the one we ship)
    p_all = model_all.predict_proba(Xte)[:, 1]
    prob = model.predict_proba(Xte[:, GRAPH_COLS])[:, 1]
    sc_all, ml_score = np.rint(p_all * 100).astype(int), np.rint(prob * 100).astype(int)
    hybrid = np.maximum(rste, ml_score)

    L.append("\n1) Flagging at score >= 41 (warn or block); ML score = probability x 100")
    for name, s_ in (("Rules only (Part 2)", rste), ("ML, all features", sc_all),
                     ("ML, graph signals only", ml_score), ("Hybrid = max(rules, graph ML)", hybrid)):
        L.append(row(name, metrics(yte, (s_ >= 41).astype(int))))
    L.append(f"  PR-AUC  all features: {average_precision_score(yte, p_all):.3f}   graph only: {average_precision_score(yte, prob):.3f}")

    L.append("\n   Blocking at score >= 76")
    for name, s_ in (("Rules only", rste), ("ML, all features", sc_all), ("ML, graph signals only", ml_score), ("Hybrid", hybrid)):
        L.append(row(name, metrics(yte, (s_ >= 76).astype(int))))

    L.append("\n2) Share of each attack type's payments flagged (score >= 41)")
    L.append(f"  {'scenario':14s} {'rules':>7s} {'ML all':>7s} {'ML graph':>9s} {'hybrid':>8s}   payments")
    for s_ in SCENARIOS:
        m = scte == s_
        L.append(f"  {s_:14s} {(rste[m] >= 41).mean():7.0%} {(sc_all[m] >= 41).mean():7.0%} {(ml_score[m] >= 41).mean():9.0%} "
                 f"{(hybrid[m] >= 41).mean():8.0%}   {m.sum()}")

    L.append("\n3) Stress test: train (graph-only model) WITHOUT one attack type, then test on that type")
    L.append(f"  {'unseen type':14s} {'ML flags':>9s}   (rules need no training: see table 2)")
    for s_ in SCENARIOS:
        keep = sctr != s_
        m_loo = new_model().fit(Xtr[keep][:, GRAPH_COLS], ytr[keep])
        sel = scte == s_
        flagged = (np.rint(m_loo.predict_proba(Xte[sel][:, GRAPH_COLS])[:, 1] * 100) >= 41).mean()
        L.append(f"  {s_:14s} {flagged:9.0%}")

    L.append("\n4) What each model leans on (feature importance)")
    for title, mdl, names in (("All-features model", model_all, FEATURES), ("Graph-only model (shipped)", model, [FEATURES[i] for i in GRAPH_COLS])):
        L.append(f"  {title}")
        for i in np.argsort(mdl.feature_importances_)[::-1][:5]:
            L.append(f"    {names[i]:30s} {mdl.feature_importances_[i]:.3f}")

    # ---- save the model with what is needed to explain its decisions
    legit = Xtr[ytr == 0][:, GRAPH_COLS]
    joblib.dump({"model": model, "cols": GRAPH_COLS, "features": [FEATURES[i] for i in GRAPH_COLS],
                 "importance": model.feature_importances_,
                 "mean": legit.mean(axis=0), "std": legit.std(axis=0) + 1e-9}, OUT / "mule_rf.joblib")

    # ---- 5. speed of one payment, one at a time (rules + model), measured here
    from hybrid import HybridEngine
    from datetime import datetime
    import sys
    sys.path.insert(0, str(OUT.parent / "data_gen"))
    from generator import build
    eng, lat = HybridEngine(), []
    for tx in build(101).txns[:1500]:
        ev = dict(tx); ev["t"] = datetime.fromisoformat(tx["timestamp"])
        a = time.perf_counter(); eng.process(ev); lat.append((time.perf_counter() - a) * 1000)
    lat.sort()
    L.append(f"\n5) Time per payment, rules + model, in-process Python: median {statistics.median(lat):.1f} ms, "
             f"p95 {lat[int(len(lat) * .95)]:.1f} ms (measured on this machine; not Kafka, not a database)")

    text = "\n".join(L)
    print(text)
    (OUT.parent / "data" / "ml_report.txt").write_text(text + f"\n\n(total run time {time.time() - t0:.0f} s)\n")
