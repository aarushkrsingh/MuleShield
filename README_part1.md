# MuleShield - Part 1: Synthetic Data Generator

All data is **synthetic**. No real bank or customer data is used.

## Run it
```bash
cd data_gen
python generator.py --seed 42 --out ../data
```
Needs only Python 3.8+ (no packages). Same seed = same data, so everyone on the team gets identical files.

## Files produced (`data/`)
| File | What it holds |
|---|---|
| `transactions.csv` | every payment: 8 event fields + 2 label columns |
| `accounts.csv` | every account: type, `is_mule`, device, IP, city |

## The event contract (frozen - don't rename without telling the team)
`txn_id, sender, receiver, amount, device_id, ip, geo, timestamp`

Two extra columns, `label` (0 = legit, 1 = mule) and `scenario`, are the **answer key**.
They are used only to train and test. The scorer must never read them.

## What is inside (about 5,200 txns over 7 days, ~1.4% mule)
| Scenario | What it simulates | Signal it should trigger |
|---|---|---|
| `normal` | 3 kirana shops (200+ payments/day), P2P transfers, salary-sized credits, a few families sharing one home IP | none - the scorer must *not* flag these |
| `fanout` | victim pays a hub, hub splits Rs 4,999 to 10-15 mules in about 25-35 s, mules forward onward | fan-out velocity |
| `fanin` | 12 victims pay one collector, which forwards out quickly | fan-in velocity |
| `circular` | A -> B -> C -> D -> A, three laps | cycle / layering |
| `shared_device` | 6 "different" accounts on one device + one IP | shared infrastructure |
| `dormant` | account silent ~200 days gets Rs 95,000 and forwards it in 45 s | dormancy awakening |

The legit kirana merchant and the shared-home-IP families are deliberate **false-positive traps**
for the detectors in the next part.

## Hand-off
Part 2 (graph builder + pattern detectors) reads `data/transactions.csv`.
