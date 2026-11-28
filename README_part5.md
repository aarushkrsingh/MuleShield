# MuleShield - Part 5: Baseline ML model + hybrid scorer

Adds a random-forest classifier next to the Part 2 rules, compares them on payments neither has seen,
and lets the API use both together.

## Run it
```bash
pip install -r requirements.txt
cd ml
python train.py                         # ~20 s: trains, prints the comparison, saves ml/mule_rf.joblib, writes data/ml_report.txt
cd ../api
MULESHIELD_SCORER=hybrid uvicorn main:app    # Windows PowerShell: $env:MULESHIELD_SCORER="hybrid"; uvicorn main:app
```
Without the variable the API behaves exactly as in Part 3 (rules only). `GET /health` shows which scorer is on.
The dashboard needs no change: ML reasons appear in the same "Why" lists.

## Files
| File | Job |
|---|---|
| `ml/ml_features.py` | turns each payment into numbers using only what is known at that moment |
| `ml/train.py` | trains, tests on unseen data, prints the comparison tables |
| `ml/hybrid.py` | scorer = max(rule score, ML score), plus an ML reason with its strongest signals |
| `ml/mule_rf.joblib` | the trained model (made with scikit-learn 1.9; if your version differs, just rerun `train.py`) |
| `api/main.py` | updated: reads `MULESHIELD_SCORER` |

## How it is tested (no peeking)
Part 1's generator is seeded and each seed makes different attacks. **Train: seeds 1-10 (53k payments, 694 mule).
Test: seeds 101-103 (16k payments, 207 mule), never seen in training.** The demo dataset (seed 42) is in neither set.

## Results (flagging = score 41+)
| Approach | Precision | Recall | False alarms |
|---|---|---|---|
| Rules (Part 2) | 1.00 | 0.58 | 0 of 15,668 |
| ML, graph-network signals + shop context | 0.99 | 1.00 | 3 of 15,668 |
| Hybrid (max of both) | 0.99 | 1.00 | 3 of 15,668 |

On the demo dataset through the API: rules flag 41 of 71 mule payments (9 blocked); hybrid flags all 71, with 2 false alarms (71 blocked).
Speed: about 4 ms per payment for rules + model (median, in-process Python; the rules alone take 0.02 ms). Still not an end-to-end figure.

## Read this before presenting these numbers
These scores are very high, and **that says more about our synthetic data than about the model.**
- In our generator, shop payments are Rs 10-400 and mule payments are Rs 4,000-5,000+. The final model leans most on "typical payment size" (importance 0.68), which separates the two almost perfectly. Real mules would not be this tidy.
- We found this by testing. The first version used all features and got perfect scores by relying on amount, hour of day and account age, which are things our generator does differently in attacks. A graph-signals-only version then scored precision 0.50, because it flagged busy shops (the rules had a shop exemption, the model didn't). Adding "typical payment size" fixed that, and the model then leaned on it. Both steps are in `train.py`'s comparison.
- The "unseen attack type" stress test (train without one attack, then test on it) gave 92-100%, but for the same reason. Don't present it as proof the model generalises to new fraud types.
- **Honest claim:** on synthetic data, the model lifts recall from 0.58 to about 1.0 by learning combinations the rules miss, while the rules supply readable reasons and the shop exemption. That is a fair reason for a hybrid.
- **To make the test meaningful:** change Part 1 so some mule payments are small and some legit payments are large, retrain, and see what drops. Report that number.

## What this is not
No deep learning and no Temporal Graph Network yet. This is the baseline the brief asks for before a GNN, so a later GNN has a number to beat. Features are hand-made graph signals, not learned embeddings.
