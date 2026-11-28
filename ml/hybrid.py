"""
MuleShield - Part 5c: hybrid scorer = Part 2 rules + Part 5 random forest.

Drop-in replacement for FeatureEngine (same .process(event) and .g), so the API can use it:
    MULESHIELD_SCORER=hybrid uvicorn main:app

final score = max(rule score, ML score). The ML part adds its own plain-English reason.
Needs ml/mule_rf.joblib (run `python train.py` first).
"""
from pathlib import Path

import joblib
import numpy as np

from ml_features import vector                # also puts detect/ on sys.path
from features import FeatureEngine, band_of   # Part 2

MODEL_PATH = Path(__file__).resolve().parent / "mule_rf.joblib"


class HybridEngine:
    def __init__(self, model_path=MODEL_PATH):
        bundle = joblib.load(model_path)
        self.model = bundle["model"]
        self.names, self.cols = bundle["features"], bundle["cols"]
        self.importance, self.mean, self.std = bundle["importance"], bundle["mean"], bundle["std"]
        self.rules = FeatureEngine()

    @property
    def g(self):                      # the API reads the graph from here
        return self.rules.g

    def fan_stats(self, *a, **k):
        return self.rules.fan_stats(*a, **k)

    def top_factors(self, x, n=3):
        """Approximate: how unusual each value is vs normal payments, weighted by how much the model uses it."""
        z = (np.array(x) - self.mean) / self.std
        order = np.argsort(self.importance * np.abs(z))[::-1]
        return [f"{self.names[i].replace('_', ' ')} = {x[i]:g}" for i in order[:n] if z[i] > 1]

    def process(self, ev):
        res = self.rules.process(ev)
        x_full = vector(self.rules, ev, res)
        x = [x_full[i] for i in self.cols]
        p = float(self.model.predict_proba([x])[0][1])
        ml = int(round(p * 100))
        res["features"]["ml_probability"] = round(p, 3)
        res["rule_score"], res["ml_score"] = res["score"], ml
        if ml >= 41:
            factors = self.top_factors(x)
            res["reasons"].append(f"ML model: {p:.0%} chance this payment belongs to a mule network"
                                  + (f" (strongest signals: {', '.join(factors)})" if factors else ""))
            res["detectors"] = res["detectors"] + ["ml"]
        if ml > res["score"]:
            res["score"], res["band"] = ml, band_of(ml)
        return res
