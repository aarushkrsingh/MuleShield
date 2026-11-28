"""
MuleShield - Part 1: synthetic transaction generator (Member 1's layer)

Creates fake UPI-style payments: normal behaviour + money-mule attacks.
Everything is synthetic. No real bank data is used.

Run:  python generator.py --seed 42 --out ../data

Outputs (in --out):
  transactions.csv  every payment (event fields + label columns)
  accounts.csv      every account (type + is_mule label)
"""
import argparse
import csv
import os
import random
from datetime import datetime, timedelta

# The "contract": these 8 fields are what the rest of the system sees.
EVENT_FIELDS = ["txn_id", "sender", "receiver", "amount",
                "device_id", "ip", "geo", "timestamp"]
# Answer-key columns. Only used for training / testing, never for scoring.
LABEL_FIELDS = ["label", "scenario"]

CITIES = ["Mumbai", "Delhi", "Bengaluru", "Pune", "Jaipur", "Lucknow",
          "Kolkata", "Chennai", "Hyderabad", "Indore"]

START = datetime(2026, 11, 20, 0, 0, 0)   # dataset covers 7 days from here


class World:
    """Holds accounts and the list of generated transactions."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.accounts = {}   # account_id -> dict(type, is_mule, device, ip, city)
        self.txns = []
        self._n = 0

    # ---------- helpers ----------
    def add_account(self, prefix, kind, is_mule=0, device=None, ip=None, city=None):
        acc_id = f"{prefix}{len(self.accounts):04d}@upi"
        r = self.rng
        self.accounts[acc_id] = {
            "account_id": acc_id,
            "type": kind,
            "is_mule": is_mule,
            "device_id": device or f"DEV-{r.randrange(16**6):06X}",
            "ip": ip or f"{r.randint(20,220)}.{r.randint(0,255)}.{r.randint(0,255)}.{r.randint(1,254)}",
            "geo": city or r.choice(CITIES),
        }
        return acc_id

    def pay(self, sender, receiver, amount, when, label=0, scenario="normal"):
        s = self.accounts[sender]
        self._n += 1
        self.txns.append({
            "txn_id": f"T{self._n:07d}",
            "sender": sender,
            "receiver": receiver,
            "amount": round(amount, 2),
            # the device/ip/geo of the SENDER at the time of payment
            "device_id": s["device_id"],
            "ip": s["ip"],
            "geo": s["geo"],
            "timestamp": when.isoformat(),
            "label": label,
            "scenario": scenario,
        })

    def rand_time(self, day, lo_h=8, hi_h=22):
        secs = self.rng.randint(lo_h * 3600, hi_h * 3600 - 1)
        return START + timedelta(days=day, seconds=secs)


# ---------------------------------------------------------------- normal
def normal_behaviour(w, days=7):
    r = w.rng
    merchants = [w.add_account("kirana", "merchant") for _ in range(3)]
    salaried = [w.add_account("user", "salaried") for _ in range(40)]
    casual = [w.add_account("user", "casual") for _ in range(40)]
    people = salaried + casual

    # a few families share one home IP (looks like "shared infrastructure" but is innocent)
    for i in range(0, 12, 2):
        w.accounts[people[i + 1]]["ip"] = w.accounts[people[i]]["ip"]

    for d in range(days):
        # kirana shops: 200+ small payments a day from many different customers
        for m in merchants:
            for _ in range(r.randint(200, 260)):
                w.pay(r.choice(people), m, r.choice([10, 20, 30, 45, 60, 80, 120, 150, 250, 400]),
                      w.rand_time(d, 7, 21))
        # person-to-person transfers
        for _ in range(r.randint(40, 70)):
            a, b = r.sample(people, 2)
            w.pay(a, b, r.choice([100, 200, 500, 800, 1500, 2500, 5000]), w.rand_time(d))
        # a few salary-sized transfers into salaried accounts (one big, one-off)
        if d == 0:
            for acc in salaried[:10]:
                w.pay(r.choice(people), acc, r.randint(25000, 60000), w.rand_time(d, 9, 12))
    return people


# --------------------------------------------------------------- attacks
def fanout_attack(w, people, day=3):
    """Victim pays a hub, hub splits Rs 4,999 chunks to 10-15 mules in ~35 s."""
    r = w.rng
    victim = r.choice(people)
    hub = w.add_account("mule", "mule", 1)
    mules = [w.add_account("mule", "mule", 1) for _ in range(r.randint(10, 15))]
    endpoint = w.add_account("mule", "mule", 1)
    t0 = w.rand_time(day, 1, 4)                      # night-time
    total = 4999 * len(mules)
    w.pay(victim, hub, total, t0, 1, "fanout")
    for i, m in enumerate(mules):                     # whole fan-out inside 35 s
        w.pay(hub, m, 4999, t0 + timedelta(seconds=2 + i * 2), 1, "fanout")
    for i, m in enumerate(mules):                     # then they push it onward
        w.pay(m, endpoint, 4999, t0 + timedelta(seconds=60 + i * 3), 1, "fanout")


def fanin_attack(w, people, day=4):
    """Many victims pay ONE collector, which forwards everything out fast."""
    r = w.rng
    collector = w.add_account("mule", "mule", 1)
    out = [w.add_account("mule", "mule", 1) for _ in range(3)]
    t0 = w.rand_time(day, 0, 3)
    victims = r.sample(people, 12)
    for i, v in enumerate(victims):
        w.pay(v, collector, r.choice([4999, 4500, 3999, 4800]), t0 + timedelta(seconds=i * 8), 1, "fanin")
    for i in range(6):
        w.pay(collector, out[i % 3], 15000, t0 + timedelta(seconds=120 + i * 10), 1, "fanin")


def circular_attack(w, day=5):
    """A -> B -> C -> D -> A, repeated: money goes in circles to hide its origin."""
    ring = [w.add_account("mule", "mule", 1) for _ in range(4)]
    t0 = w.rand_time(day, 1, 5)
    for lap in range(3):
        for i in range(4):
            w.pay(ring[i], ring[(i + 1) % 4], 9000 - lap * 100,
                  t0 + timedelta(seconds=lap * 60 + i * 12), 1, "circular")


def shared_device_attack(w, people, day=5):
    """6 'different' accounts all operated from one device + one IP."""
    r = w.rng
    dev, ip = "DEV-EMU999", "45.33.12.7"
    ring = [w.add_account("mule", "mule", 1, device=dev, ip=ip, city="Jaipur") for _ in range(6)]
    t0 = w.rand_time(day, 10, 18)
    for i, m in enumerate(ring):
        w.pay(r.choice(people), m, r.choice([4900, 4990, 4999]), t0 + timedelta(minutes=i * 3), 1, "shared_device")
        w.pay(m, ring[(i + 1) % 6], 4500, t0 + timedelta(minutes=i * 3, seconds=40), 1, "shared_device")


def dormant_attack(w, people, day=6):
    """Account silent for ~200 days suddenly gets a big credit and forwards it."""
    r = w.rng
    dormant = w.add_account("user", "dormant", 1)
    other = r.choice(people)
    w.pay(other, dormant, 500, START - timedelta(days=200))   # old, harmless activity (label 0)
    t0 = w.rand_time(day, 2, 5)
    w.pay(r.choice(people), dormant, 95000, t0, 1, "dormant")
    cash = w.add_account("mule", "mule", 1)
    w.pay(dormant, cash, 94000, t0 + timedelta(seconds=45), 1, "dormant")


# ------------------------------------------------------------------ main
def build(seed):
    w = World(seed)
    people = normal_behaviour(w)
    fanout_attack(w, people)
    fanin_attack(w, people)
    circular_attack(w)
    shared_device_attack(w, people)
    dormant_attack(w, people)
    w.txns.sort(key=lambda t: t["timestamp"])
    for i, t in enumerate(w.txns, 1):           # renumber so ids follow time order
        t["txn_id"] = f"T{i:07d}"
    return w


def write_csv(path, rows, fields):
    with open(path, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        wr.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="../data")
    a = ap.parse_args()

    world = build(a.seed)
    os.makedirs(a.out, exist_ok=True)
    write_csv(os.path.join(a.out, "transactions.csv"), world.txns, EVENT_FIELDS + LABEL_FIELDS)
    write_csv(os.path.join(a.out, "accounts.csv"), list(world.accounts.values()),
              ["account_id", "type", "is_mule", "device_id", "ip", "geo"])

    n = len(world.txns)
    bad = sum(t["label"] for t in world.txns)
    print(f"{n} transactions, {bad} labelled mule ({bad / n:.1%}), {len(world.accounts)} accounts")
    scen = {}
    for t in world.txns:
        scen[t["scenario"]] = scen.get(t["scenario"], 0) + 1
    for k, v in sorted(scen.items()):
        print(f"  {k:14s} {v}")
