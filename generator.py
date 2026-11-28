import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import jsonschema
except ImportError:
    jsonschema = None


CITIES = [
    {"city": "Bhopal", "state": "Madhya Pradesh", "country": "IN", "lat": 23.2599, "lon": 77.4126},
    {"city": "Indore", "state": "Madhya Pradesh", "country": "IN", "lat": 22.7196, "lon": 75.8577},
    {"city": "Pune", "state": "Maharashtra", "country": "IN", "lat": 18.5204, "lon": 73.8567},
    {"city": "Nagpur", "state": "Maharashtra", "country": "IN", "lat": 21.1458, "lon": 79.0882},
    {"city": "Jaipur", "state": "Rajasthan", "country": "IN", "lat": 26.9124, "lon": 75.7873},
]


def build_population(num_users: int = 80, num_merchants: int = 8, num_employers: int = 3):
    users = []
    for i in range(1, num_users + 1):
        loc = random.choice(CITIES)
        users.append({
            "acc_id": f"ACC_USER_{i:04d}",
            "type": "salaried" if i <= 25 else "p2p",
            "device_id": f"DEV_{1000 + i}",
            "ip": f"103.{random.randint(10, 220)}.{random.randint(1, 254)}.{random.randint(1, 254)}",
            "loc": loc,
            "age_days": random.randint(90, 1500),
        })

    merchants = []
    for m in range(1, num_merchants + 1):
        loc = random.choice(CITIES)
        merchants.append({
            "acc_id": f"ACC_KIRANA_{m:02d}",
            "type": "kirana_merchant",
            "device_id": f"DEV_MER_{500 + m}",
            "ip": f"49.{random.randint(10, 200)}.{random.randint(1, 254)}.{random.randint(1, 254)}",
            "loc": loc,
            "age_days": random.randint(300, 2000),
        })

    employers = [
        {
            "acc_id": f"ACC_EMP_{e:02d}",
            "type": "employer",
            "device_id": f"DEV_EMP_{900 + e}",
            "ip": f"192.0.2.{10 + e}",
            "loc": CITIES[0],
            "age_days": 1800,
        }
        for e in range(1, num_employers + 1)
    ]

    return users, merchants, employers


def make_event(
    seq: int,
    ts: datetime,
    sender_id: str,
    receiver_id: str,
    amount: float,
    device_id: str,
    ip: str,
    loc: dict,
    age_days: int,
    label: str,
    scenario: str,
    chain_id: str = "",
    is_new_device: bool = False,
) -> dict:
    return {
        "txn_id": f"TXN_{ts.strftime('%Y%m%d')}_{seq:06d}",
        "timestamp": ts.isoformat().replace("+00:00", "Z"),
        "sender": sender_id,
        "receiver": receiver_id,
        "amount": round(float(amount), 2),
        "currency": "INR",
        "channel": "UPI",
        "device_id": device_id,
        "ip": ip,
        "geo": {
            "city": loc["city"],
            "state": loc["state"],
            "country": loc["country"],
            "lat": loc["lat"],
            "lon": loc["lon"],
        },
        "meta": {
            "is_new_device_for_sender": is_new_device,
            "sender_account_age_days": age_days,
        },
        "_label": label,
        "_scenario": scenario,
        "_chain_id": chain_id,
    }


def generate_normal_transactions(
    users: list[dict],
    merchants: list[dict],
    employers: list[dict],
    num_txns: int = 1200,
    start_time: datetime | None = None,
) -> tuple[list[dict], datetime]:
    if start_time is None:
        start_time = datetime(2026, 11, 28, 6, 0, 0, tzinfo=timezone.utc)

    salaried_users = [u for u in users if u["type"] == "salaried"]
    events = []
    current_ts = start_time

    for idx, emp in enumerate(employers):
        for sal_u in salaried_users[idx * 8 : (idx + 1) * 8]:
            current_ts += timedelta(seconds=random.randint(5, 25))
            events.append(
                make_event(
                    seq=len(events) + 1,
                    ts=current_ts,
                    sender_id=emp["acc_id"],
                    receiver_id=sal_u["acc_id"],
                    amount=random.choice([25000.0, 35000.0, 48000.0, 60000.0]),
                    device_id=emp["device_id"],
                    ip=emp["ip"],
                    loc=emp["loc"],
                    age_days=emp["age_days"],
                    label="legit",
                    scenario="salaried_flow",
                )
            )

    while len(events) < num_txns:
        current_ts += timedelta(seconds=random.randint(3, 25))
        sender = random.choice(users)

        if random.random() < 0.65:
            merchant = random.choice(merchants)
            amount = round(random.uniform(35.0, 2800.0), 2)
            events.append(
                make_event(
                    seq=len(events) + 1,
                    ts=current_ts,
                    sender_id=sender["acc_id"],
                    receiver_id=merchant["acc_id"],
                    amount=amount,
                    device_id=sender["device_id"],
                    ip=sender["ip"],
                    loc=sender["loc"],
                    age_days=sender["age_days"],
                    label="legit",
                    scenario="kirana_merchant",
                )
            )
        else:
            receiver = random.choice(users)
            if receiver["acc_id"] == sender["acc_id"]:
                continue
            amount = round(random.uniform(100.0, 8500.0), 2)
            events.append(
                make_event(
                    seq=len(events) + 1,
                    ts=current_ts,
                    sender_id=sender["acc_id"],
                    receiver_id=receiver["acc_id"],
                    amount=amount,
                    device_id=sender["device_id"],
                    ip=sender["ip"],
                    loc=sender["loc"],
                    age_days=sender["age_days"],
                    label="legit",
                    scenario="normal_p2p",
                )
            )

    return events, current_ts


def inject_attack_scenarios(start_seq: int, current_ts: datetime, num_chains: int = 8) -> list[dict]:
    attack_events = []
    shared_dev = "DEV_SHARED_MULE_01"
    shared_ip = "49.36.201.88"

    for c in range(1, num_chains + 1):
        chain_id = f"CHAIN_{c:03d}"
        origin = f"ACC_SRC_{c:03d}"
        mule_pool = [f"ACC_MULE_{c:02d}_{m:02d}" for m in range(1, 15)]
        loc = random.choice(CITIES)

        # 1. ₹4,999 splitting + 10-15 mule fan-out (~30-40 sec window)
        fanout_targets = mule_pool[: random.randint(10, 14)]
        for tgt in fanout_targets:
            current_ts += timedelta(seconds=random.randint(1, 3))
            attack_events.append(
                make_event(
                    seq=start_seq + len(attack_events),
                    ts=current_ts,
                    sender_id=origin,
                    receiver_id=tgt,
                    amount=4999.0,
                    device_id=shared_dev if c % 2 == 0 else f"DEV_ATK_{c:02d}",
                    ip=shared_ip if c % 2 == 0 else f"185.220.101.{c}",
                    loc=loc,
                    age_days=random.randint(5, 30),
                    label="mule",
                    scenario="split_4999_fanout",
                    chain_id=chain_id,
                    is_new_device=True,
                )
            )

        # 2. Layering + Circular flow (hop1 -> hop2 -> hop3 -> back toward hub/collector)
        hop_chain = fanout_targets[:4] + [fanout_targets[0]]
        for i in range(len(hop_chain) - 1):
            current_ts += timedelta(seconds=random.randint(2, 5))
            attack_events.append(
                make_event(
                    seq=start_seq + len(attack_events),
                    ts=current_ts,
                    sender_id=hop_chain[i],
                    receiver_id=hop_chain[i + 1],
                    amount=4950.0,
                    device_id=shared_dev,
                    ip=shared_ip,
                    loc=loc,
                    age_days=12,
                    label="mule",
                    scenario="layering_circular",
                    chain_id=chain_id,
                    is_new_device=True,
                )
            )

        # 3. Dormant account awakening (long inactive account suddenly receiving/moving funds)
        dormant_acc = f"ACC_DORMANT_{c:03d}"
        current_ts += timedelta(seconds=random.randint(2, 6))
        attack_events.append(
            make_event(
                seq=start_seq + len(attack_events),
                ts=current_ts,
                sender_id=fanout_targets[1],
                receiver_id=dormant_acc,
                amount=4999.0,
                device_id=shared_dev,
                ip=shared_ip,
                loc=loc,
                age_days=950,
                label="mule",
                scenario="dormant_awakening",
                chain_id=chain_id,
                is_new_device=True,
            )
        )

    return attack_events


def validate_events(events: list[dict], schema_path: Path):
    if jsonschema is None or not schema_path.exists():
        return
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    for ev in events:
        payload = {k: v for k, v in ev.items() if not k.startswith("_")}
        jsonschema.validate(instance=payload, schema=schema)


def save_dataset(events: list[dict], out_csv: Path):
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for ev in events:
        rows.append({
            "txn_id": ev["txn_id"],
            "timestamp": ev["timestamp"],
            "sender": ev["sender"],
            "receiver": ev["receiver"],
            "amount": ev["amount"],
            "currency": ev["currency"],
            "channel": ev["channel"],
            "device_id": ev["device_id"],
            "ip": ev["ip"],
            "city": ev["geo"]["city"],
            "state": ev["geo"]["state"],
            "country": ev["geo"]["country"],
            "lat": ev["geo"]["lat"],
            "lon": ev["geo"]["lon"],
            "is_new_device_for_sender": ev["meta"]["is_new_device_for_sender"],
            "sender_account_age_days": ev["meta"]["sender_account_age_days"],
            "label": ev["_label"],
            "scenario": ev["_scenario"],
            "chain_id": ev["_chain_id"],
        })

    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent
    schema_file = base_dir / "schemas" / "transaction_event.schema.json"
    if not schema_file.exists():
        schema_file = base_dir / "schemas" / "schemas" / "transaction_event.schema.json"

    # 1. Early sample dataset (Week 1 Days 2-3 handoff for M3/M4/M5)
    users_s, merchants_s, employers_s = build_population()
    normal_s, end_ts_s = generate_normal_transactions(users_s, merchants_s, employers_s, num_txns=2000)
    attack_s = inject_attack_scenarios(start_seq=len(normal_s) + 1, current_ts=end_ts_s, num_chains=10)
    sample_events = normal_s + attack_s
    validate_events(sample_events, schema_file)
    sample_file = base_dir / "data" / "sample_for_team.csv"
    save_dataset(sample_events, sample_file)

    # 2. Full dataset v1 (Week 1 end handoff for M4 training)
    users_f, merchants_f, employers_f = build_population(num_users=150, num_merchants=15, num_employers=5)
    normal_f, end_ts_f = generate_normal_transactions(users_f, merchants_f, employers_f, num_txns=5000)
    attack_f = inject_attack_scenarios(start_seq=len(normal_f) + 1, current_ts=end_ts_f, num_chains=30)
    full_events = normal_f + attack_f
    validate_events(full_events, schema_file)
    full_file = base_dir / "data" / "dataset_v1.csv"
    save_dataset(full_events, full_file)

    print(f"Sample saved: {len(sample_events)} txns (legit={len(normal_s)}, mule={len(attack_s)}) -> {sample_file}")
    print(f"Full dataset saved: {len(full_events)} txns (legit={len(normal_f)}, mule={len(attack_f)}) -> {full_file}")