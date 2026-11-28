"""
MuleShield - Part 3b: SQLite storage.

transactions   = the audit log: every event with its score, action and reasons
alerts         = one row per CASE (a connected group of flagged accounts)
account_status = simulated holds: normal / flagged_for_review / lien_simulated
"""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
  txn_id TEXT PRIMARY KEY, timestamp TEXT, sender TEXT, receiver TEXT, amount REAL,
  device_id TEXT, ip TEXT, geo TEXT,
  score INTEGER, band TEXT, action TEXT, cooling_off_until TEXT,
  reasons TEXT, features TEXT, alert_id INTEGER, process_ms REAL, received_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_txn_time ON transactions(timestamp);
CREATE INDEX IF NOT EXISTS ix_txn_sender ON transactions(sender);
CREATE INDEX IF NOT EXISTS ix_txn_receiver ON transactions(receiver);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT DEFAULT 'open', severity TEXT,
  max_score INTEGER, txn_count INTEGER, accounts TEXT, reasons TEXT, notes TEXT DEFAULT '',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS account_status (
  account TEXT PRIMARY KEY, status TEXT, alert_id INTEGER, updated_at TEXT);
"""


def connect(path):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def reset(conn):
    for t in ("transactions", "alerts", "account_status"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
