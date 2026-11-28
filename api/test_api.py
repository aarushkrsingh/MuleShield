"""
Quick checks for the API.   cd api && python -m pytest -q
Uses a throw-away database, so your real one is untouched.
"""
import os
import tempfile

os.environ["MULESHIELD_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def clean():
    client.post("/reset")


def txn(i, s="a@upi", r="b@upi", amt=500, ts="2026-11-25T10:00:00"):
    return {"txn_id": f"X{i}", "sender": s, "receiver": r, "amount": amt,
            "device_id": f"DEV-{s}", "ip": "1.1.1.1", "geo": "Pune", "timestamp": ts}


def test_normal_payment_is_approved():
    r = client.post("/transactions", json=txn(1))
    assert r.status_code == 200
    body = r.json()
    assert body["action"] == "approve" and body["score"] <= 40 and body["alert_id"] is None


def test_bad_input_is_rejected():
    assert client.post("/transactions", json=txn(2, amt=-5)).status_code == 422
    assert client.post("/transactions", json=txn(3, s="a@upi", r="a@upi")).status_code == 422


def test_duplicate_txn_id_is_rejected():
    client.post("/transactions", json=txn(4))
    assert client.post("/transactions", json=txn(4)).status_code == 409


def test_fan_out_attack_gets_blocked_and_one_case_is_opened():
    # hub receives Rs 64,987 then splits it to 13 mules in a few seconds
    client.post("/transactions", json=txn(10, "victim@upi", "hub@upi", 64987, "2026-11-25T02:00:00"))
    actions = []
    for i in range(13):
        r = client.post("/transactions", json=txn(11 + i, "hub@upi", f"m{i}@upi", 4999,
                                                  f"2026-11-25T02:00:{2 + 2 * i:02d}"))
        actions.append(r.json()["action"])
    assert "block" in actions
    cases = client.get("/alerts").json()
    assert len(cases) == 1                      # one network = one case, not 13 alerts
    assert cases[0]["severity"] == "high"
    held = {a["account"]: a["status"] for a in client.get("/accounts").json()}
    assert held["hub@upi"] == "lien_simulated"  # simulated hold only


def test_analyst_can_clear_a_case_and_release_holds():
    client.post("/transactions", json=txn(30, "victim@upi", "hub@upi", 64987, "2026-11-25T02:00:00"))
    for i in range(13):
        client.post("/transactions", json=txn(31 + i, "hub@upi", f"m{i}@upi", 4999, f"2026-11-25T02:00:{2 + 2 * i:02d}"))
    case = client.get("/alerts").json()[0]
    r = client.patch(f"/alerts/{case['id']}", json={"status": "false_positive", "notes": "test"})
    assert r.status_code == 200 and r.json()["status"] == "false_positive"
    assert client.get("/accounts").json() == []
    assert client.patch(f"/alerts/{case['id']}", json={"status": "bogus"}).status_code == 422


def test_graph_endpoint_and_stats():
    client.post("/transactions", json=txn(50, "a@upi", "b@upi"))
    client.post("/transactions", json=txn(51, "b@upi", "c@upi", ts="2026-11-25T10:01:00"))
    g = client.get("/graph", params={"account": "a@upi", "hops": 2}).json()
    ids = {n["id"] for n in g["nodes"]}
    assert {"a@upi", "b@upi", "c@upi"} <= ids and g["edges"]
    assert client.get("/graph", params={"account": "nobody"}).status_code == 404
    assert client.get("/stats").json()["transactions"] == 2


def test_state_survives_restart():
    client.post("/transactions", json=txn(60))
    main.S.rebuild_engine()                     # what happens on server start
    assert "a@upi" in main.S.engine.g.G
    assert client.get("/transactions/X60").status_code == 200


def test_replay_rejects_paths_outside_data_folder():
    assert client.post("/replay", json={"path": "../../etc/passwd"}).status_code == 400
