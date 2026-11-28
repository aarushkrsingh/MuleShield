import argparse
import csv
import json
import time
from datetime import datetime
from pathlib import Path

try:
    from kafka import KafkaProducer
except ImportError:
    KafkaProducer = None


def parse_iso_ts(ts_str: str) -> float:
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()


def row_to_live_event(row: dict) -> dict:
    # Live event payload strictly follows the agreed transaction event contract
    # (without ground-truth label fields so detectors/models do not leak labels).
    return {
        "txn_id": row["txn_id"],
        "timestamp": row["timestamp"],
        "sender": row["sender"],
        "receiver": row["receiver"],
        "amount": float(row["amount"]),
        "currency": row["currency"],
        "channel": row["channel"],
        "device_id": row["device_id"],
        "ip": row["ip"],
        "geo": {
            "city": row["city"],
            "state": row["state"],
            "country": row["country"],
            "lat": float(row["lat"]),
            "lon": float(row["lon"]),
        },
        "meta": {
            "is_new_device_for_sender": str(row["is_new_device_for_sender"]).lower() == "true",
            "sender_account_age_days": int(row["sender_account_age_days"]),
        },
    }


def stream_events(
    csv_path: Path,
    speed: float = 10.0,
    max_sleep: float = 0.5,
    limit: int | None = None,
    bootstrap_servers: str = "localhost:9092",
    topic: str = "transactions.raw",
    dry_run: bool = False,
):
    producer = None
    if not dry_run:
        if KafkaProducer is None:
            raise RuntimeError(
                "kafka-python is not installed. Install with `pip install kafka-python` "
                "or run with `--dry-run`."
            )
        producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if k else None,
        )

    sent_count = 0
    prev_ts: float | None = None

    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if limit is not None and sent_count >= limit:
                break

            curr_ts = parse_iso_ts(row["timestamp"])
            if prev_ts is not None and speed > 0:
                delta = max(0.0, curr_ts - prev_ts)
                sleep_for = min(delta / speed, max_sleep)
                if sleep_for > 0:
                    time.sleep(sleep_for)
            prev_ts = curr_ts

            event = row_to_live_event(row)

            if dry_run or producer is None:
                if sent_count < 10 or sent_count % 50 == 0:
                    print(f"[DRY-RUN #{sent_count + 1}] {event['txn_id']} | {event['sender']} -> {event['receiver']} | ₹{event['amount']}")
            else:
                producer.send(topic, key=event["sender"], value=event)

            sent_count += 1

    if producer is not None:
        producer.flush()
        producer.close()

    print(f"Finished streaming {sent_count} events (speed={speed}x, dry_run={dry_run}).")


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent
    default_csv = base_dir / "data" / "sample_for_team.csv"

    parser = argparse.ArgumentParser(description="MuleShield Kafka Event Producer with Replay Speed")
    parser.add_argument("--input", type=Path, default=default_csv, help="Path to labeled CSV dataset")
    parser.add_argument("--speed", type=float, default=20.0, help="Replay speed multiplier (0 = instant, 1 = real-time, 20 = 20x)")
    parser.add_argument("--max-sleep", type=float, default=0.25, help="Max sleep cap in seconds between events")
    parser.add_argument("--limit", type=int, default=100, help="Number of events to stream (None for all)")
    parser.add_argument("--bootstrap-servers", type=str, default="localhost:9092", help="Kafka broker address")
    parser.add_argument("--topic", type=str, default="transactions.raw", help="Kafka topic name")
    parser.add_argument("--dry-run", action="store_true", help="Simulate streaming without requiring a live Kafka broker")

    args = parser.parse_args()
    stream_events(
        csv_path=args.input,
        speed=args.speed,
        max_sleep=args.max_sleep,
        limit=args.limit,
        bootstrap_servers=args.bootstrap_servers,
        topic=args.topic,
        dry_run=args.dry_run,
    )