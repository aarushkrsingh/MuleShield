"""
Run the detectors over transactions.csv and report how well they do.

    python run_part2.py --data ../data/transactions.csv --out ../data/scored_transactions.csv

Labels are read ONLY at the end, to grade the result.
"""
import argparse
import csv
import statistics
import time
from collections import defaultdict
from datetime import datetime

from features import FeatureEngine


def load(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            r["amount"] = float(r["amount"])
            r["t"] = datetime.fromisoformat(r["timestamp"])
            rows.append(r)
    rows.sort(key=lambda r: r["t"])
    return rows


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0
    rc = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * p * rc / (p + rc) if p + rc else 0
    return p, rc, f1


def report(rows, results):
    lines = []
    y = [int(ev["label"]) for ev in rows]
    n, n_bad = len(y), sum(y)

    for name, cut in (("flagged (score >= 41: warn or block)", 41), ("blocked (score >= 76)", 76)):
        pred = [int(r["score"] >= cut) for r in results]
        tp = sum(1 for p, t in zip(pred, y) if p and t)
        fp = sum(1 for p, t in zip(pred, y) if p and not t)
        fn = sum(1 for p, t in zip(pred, y) if not p and t)
        tn = n - tp - fp - fn
        p, rc, f1 = prf(tp, fp, fn)
        lines += [f"\n{name}",
                  f"  confusion matrix  TP={tp}  FP={fp}  FN={fn}  TN={tn}",
                  f"  precision={p:.2f}  recall={rc:.2f}  F1={f1:.2f}  false-positive rate={fp / (n - n_bad):.4f}"]

    lines.append("\nWhich scenarios were caught (transaction level, flagged = score >= 41)")
    by = defaultdict(lambda: [0, 0])
    for ev, r in zip(rows, results):
        if ev["scenario"] != "normal":
            by[ev["scenario"]][0] += 1
            by[ev["scenario"]][1] += r["score"] >= 41
    for k, (tot, hit) in sorted(by.items()):
        lines.append(f"  {k:14s} {hit:3d} / {tot:3d} txns flagged")

    # Account level: investigators care about accounts, not single payments.
    flagged_accts = set()
    for ev, r in zip(rows, results):
        if r["score"] >= 41:
            flagged_accts.update([ev["sender"], ev["receiver"]])
    mule_accts = {ev[k] for ev in rows if ev["label"] == "1" for k in ("sender", "receiver")}
    # mule accounts = those that appear in attack txns AND are marked mule in accounts list
    lines.append(f"\nAccount level: {len(flagged_accts)} accounts touched by a flagged txn")

    fp_rows = [(ev, r) for ev, r in zip(rows, results) if r["score"] >= 41 and ev["label"] == "0"]
    lines.append(f"\nFalse alarms (legit txns scored >= 41): {len(fp_rows)}")
    for ev, r in fp_rows[:5]:
        lines.append(f"  {ev['txn_id']} score {r['score']}: {' | '.join(r['reasons'])}")

    return lines, mule_accts, flagged_accts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data/transactions.csv")
    ap.add_argument("--out", default="../data/scored_transactions.csv")
    a = ap.parse_args()

    rows = load(a.data)
    eng = FeatureEngine()
    results, lat = [], []
    for ev in rows:
        t0 = time.perf_counter()
        results.append(eng.process(ev))
        lat.append((time.perf_counter() - t0) * 1000)

    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["txn_id", "score", "band", "reasons", "label", "scenario"])
        for ev, res in zip(rows, results):
            w.writerow([res["txn_id"], res["score"], res["band"], " | ".join(res["reasons"]),
                        ev["label"], ev["scenario"]])

    lines, _, _ = report(rows, results)
    lat.sort()
    lines.append(f"\nLatency per event (in-process Python, no Kafka/DB): "
                 f"median {statistics.median(lat):.2f} ms, p95 {lat[int(len(lat) * .95)]:.2f} ms")
    text = "\n".join([f"{len(rows)} transactions scored"] + lines)
    print(text)
    with open(a.out.replace(".csv", "_report.txt"), "w") as f:
        f.write(text + "\n")
