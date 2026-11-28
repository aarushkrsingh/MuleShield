"""
MuleShield - Part 2b: the four detectors + a transparent rule-based scorer (Member 3's layer)

For every transaction the engine returns:
    {txn_id, features{...}, reasons[...], score 0-100, band}

It reads ONLY the 8 contract fields (never the label columns).
All thresholds are at the top so the team can tune them in one place.
"""
from statistics import median
from graph_builder import LiveGraph

# ---------------------------------------------------------------- thresholds
FAN_WINDOW_S = 300          # 5-minute sliding window
FAN_MIN_ACCOUNTS = 5        # "many" = at least 5 distinct counterparties
PASS_THROUGH_MIN = 0.7      # forwarded >= 70% of what came in
SHARED_MIN_ACCOUNTS = 3     # 3+ accounts on one device/IP (2 = a family, fine)
DORMANT_DAYS = 90
DORMANT_MIN_AMOUNT = 20000
REACTIVATED_WATCH_S = 600   # watch a woken-up account for 10 minutes
MERCHANT_MIN_PAYMENTS = 30  # legit-merchant exemption (see is_established_merchant)
MERCHANT_MAX_MEDIAN = 1000


def band_of(score):
    if score <= 40:
        return "safe"
    if score <= 75:
        return "suspicious"
    return "high_risk"


class FeatureEngine:
    def __init__(self):
        self.g = LiveGraph()
        self.reactivated = {}       # account -> time it "woke up"

    # ----------------------------------------------------------- helpers
    def fan_stats(self, acc, t):
        inc = self.g.window(self.g.inc[acc], t, FAN_WINDOW_S)
        out = self.g.window(self.g.out[acc], t, FAN_WINDOW_S)
        in_amt = sum(a for _, _, a in inc)
        out_amt = sum(a for _, _, a in out)
        return {
            "fan_in": len({s for _, s, _ in inc}),
            "fan_out": len({r for _, r, _ in out}),
            "median_in": median([a for _, _, a in inc]) if inc else 0,
            "pass_through": min(1.0, out_amt / in_amt) if in_amt else 0.0,
        }

    def is_established_merchant(self, acc):
        """
        Legitimate-merchant exemption: a shop that has taken many small payments
        and almost never sends money out. Many payers is normal for it.
        """
        inc, out = self.g.inc[acc], self.g.out[acc]
        if len(inc) < MERCHANT_MIN_PAYMENTS:
            return False
        total_in = sum(a for _, _, a in inc)
        total_out = sum(a for _, _, a in out)
        return median([a for _, _, a in inc]) < MERCHANT_MAX_MEDIAN and total_out < 0.1 * total_in

    # -------------------------------------------------------------- main
    def process(self, ev):
        s, r, t, amt = ev["sender"], ev["receiver"], ev["t"], ev["amount"]
        prev_seen_r = self.g.last_seen.get(r)       # read BEFORE this txn updates it
        self.g.add_txn(ev)

        feats, reasons = {}, []
        groups = {}                                  # detector -> points (max per detector)

        # ---- 1. fan-in / fan-out velocity -----------------------------------
        fs, fr = self.fan_stats(s, t), self.fan_stats(r, t)
        feats.update(sender_fan_in=fs["fan_in"], sender_fan_out=fs["fan_out"],
                     sender_pass_through=round(fs["pass_through"], 2), receiver_fan_in=fr["fan_in"])
        pts = 0
        if not self.is_established_merchant(s):
            if fs["fan_out"] >= FAN_MIN_ACCOUNTS and fs["pass_through"] >= PASS_THROUGH_MIN:
                pts = max(pts, min(90, 50 + 5 * (fs["fan_out"] - FAN_MIN_ACCOUNTS)))
                reasons.append(f"{s} sent money to {fs['fan_out']} different accounts within 5 minutes "
                               f"and passed on {fs['pass_through']:.0%} of what it received")
            if fs["fan_in"] >= FAN_MIN_ACCOUNTS and fs["pass_through"] >= 0.5:
                pts = max(pts, min(85, 50 + 4 * (fs["fan_in"] - FAN_MIN_ACCOUNTS)))
                reasons.append(f"{s} collected money from {fs['fan_in']} accounts in 5 minutes "
                              f"and is now forwarding it ({fs['pass_through']:.0%} passed on)")
        if (fr["fan_in"] >= FAN_MIN_ACCOUNTS and fr["median_in"] >= MERCHANT_MAX_MEDIAN
                and not self.is_established_merchant(r)):
            pts = max(pts, min(85, 45 + 4 * (fr["fan_in"] - FAN_MIN_ACCOUNTS)))
            reasons.append(f"{r} received payments from {fr['fan_in']} different accounts within "
                           f"5 minutes (typical amount Rs {fr['median_in']:,.0f}, not a small-shop pattern)")
        if pts:
            groups["fan_velocity"] = pts

        # ---- 2. shared device / IP ------------------------------------------
        shared = []
        for acc in (s, r):
            for node in self.g.infra_of(acc):
                n = self.g.accounts_on(node)
                if n >= SHARED_MIN_ACCOUNTS:
                    shared.append((n, acc, node))
        feats["max_accounts_on_shared_infra"] = max([n for n, _, _ in shared], default=1)
        if shared:
            n, acc, node = max(shared)
            kind = "device" if node.startswith("dev:") else "IP address"
            groups["shared_infra"] = min(70, 45 + 5 * (n - SHARED_MIN_ACCOUNTS))
            reasons.append(f"{acc} shares one {kind} ({node.split(':', 1)[1]}) with {n - 1} other accounts")

        # ---- 3. circular movement -------------------------------------------
        cyc = self.g.find_cycle(s, r)
        feats["in_cycle"] = int(cyc is not None)
        if cyc:
            groups["cycle"] = 70
            reasons.append("money is moving in a circle: " + " -> ".join(cyc))

        # ---- 4. dormancy awakening ------------------------------------------
        gap_days = (t - prev_seen_r).days if prev_seen_r else 0
        feats["receiver_inactive_days"] = gap_days
        if prev_seen_r and gap_days >= DORMANT_DAYS and amt >= DORMANT_MIN_AMOUNT:
            self.reactivated[r] = t
            groups["dormancy"] = 65
            reasons.append(f"{r} was inactive for {gap_days} days, then received Rs {amt:,.0f}")
        elif s in self.reactivated and (t - self.reactivated[s]).total_seconds() <= REACTIVATED_WATCH_S:
            groups["dormancy"] = 50
            reasons.append(f"{s} woke up from a long silence minutes ago and is now sending money out")

        score = min(100, sum(groups.values()))
        return {"txn_id": ev["txn_id"], "features": feats, "reasons": reasons,
                "score": score, "band": band_of(score), "detectors": sorted(groups)}
