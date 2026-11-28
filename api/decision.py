"""
MuleShield - Part 3a: decision engine (Member 5's layer)

Maps a 0-100 risk score to an action. EVERYTHING HERE IS SIMULATED:
nothing is sent to a bank, no real account is frozen.
"""
from datetime import timedelta

COOLING_OFF_MIN = 15


def decide(score, event_time):
    if score <= 40:
        return {"action": "approve", "cooling_off_until": None,
                "message": "Payment approved."}
    if score <= 75:
        until = event_time + timedelta(minutes=COOLING_OFF_MIN)
        return {"action": "warn", "cooling_off_until": until.isoformat(),
                "message": (f"This payment looks unusual. It is held for a {COOLING_OFF_MIN}-minute "
                            "cooling-off period. If someone asked you to send this money, stop and call your bank.")}
    return {"action": "block", "cooling_off_until": None,
            "message": "Payment declined: it appears linked to a suspected mule network (simulated block)."}


def lien_plan(sender, receiver, case_accounts):
    """
    Simulated lien-marking for a blocked payment.
    - the two accounts in the payment get 'lien_simulated'
    - every other account in the same case gets 'flagged_for_review'
    """
    plan = {sender: "lien_simulated", receiver: "lien_simulated"}
    for acc in case_accounts:
        plan.setdefault(acc, "flagged_for_review")
    return plan
