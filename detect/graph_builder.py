"""
MuleShield - Part 2a: the live graph (offline, in-memory, NetworkX)

Nodes : accounts, devices, IPs
Edges : TRANSACTED (account -> account), USED_DEVICE / USED_IP (account -> device / ip)

Events are fed in time order, one by one, like a stream. Every question the
detectors ask is answered using ONLY what has already been seen, so there is
no peeking at the future.

Later, Member 2 can swap this class for Neo4j. The method names are the contract.
"""
from collections import defaultdict, deque
import networkx as nx


class LiveGraph:
    def __init__(self, cycle_window_s=600):
        self.G = nx.MultiDiGraph()
        self.inc = defaultdict(list)    # account -> [(time, sender, amount)]
        self.out = defaultdict(list)    # account -> [(time, receiver, amount)]
        self.last_seen = {}             # account -> time of its latest activity
        self.recent = deque()           # (time, sender, receiver) for cycle search
        self.cycle_window_s = cycle_window_s

    # ------------------------------------------------------------ update
    def add_txn(self, ev):
        s, r, t, amt = ev["sender"], ev["receiver"], ev["t"], ev["amount"]
        for acc in (s, r):
            self.G.add_node(acc, kind="account")
        dev, ip = "dev:" + ev["device_id"], "ip:" + ev["ip"]
        self.G.add_node(dev, kind="device")
        self.G.add_node(ip, kind="ip")
        if not self.G.has_edge(s, dev):
            self.G.add_edge(s, dev, rel="USED_DEVICE")
        if not self.G.has_edge(s, ip):
            self.G.add_edge(s, ip, rel="USED_IP")
        self.G.add_edge(s, r, rel="TRANSACTED", txn_id=ev["txn_id"], amount=amt, t=t)

        self.out[s].append((t, r, amt))
        self.inc[r].append((t, s, amt))
        self.last_seen[s] = self.last_seen[r] = t
        self.recent.append((t, s, r))
        while self.recent and (t - self.recent[0][0]).total_seconds() > self.cycle_window_s:
            self.recent.popleft()

    # ----------------------------------------------------------- queries
    def window(self, history, now, seconds):
        """Entries of a (time-sorted) history list that fall in the last `seconds`."""
        res = []
        for item in reversed(history):
            if (now - item[0]).total_seconds() > seconds:
                break
            res.append(item)
        return res

    def accounts_on(self, infra_node):
        """How many distinct accounts have used this device / IP node."""
        return len(set(self.G.predecessors(infra_node)))

    def infra_of(self, account):
        """The device / IP nodes this account has been seen on."""
        return [n for n in self.G.successors(account) if self.G.nodes[n]["kind"] != "account"]

    def find_cycle(self, s, r, max_nodes=3):
        """
        Call right after adding the edge s -> r.
        Is there a path r -> ... -> s among recent payments? If so, money has gone
        in a circle (cycle length >= 3; simple back-and-forth refunds are ignored).
        Returns the path of accounts or None.
        """
        adj = defaultdict(set)
        for t, a, b in list(self.recent)[:-1]:      # all recent edges except this one
            adj[a].add(b)
        queue = deque([[r]])
        while queue:
            path = queue.popleft()
            for nb in adj[path[-1]]:
                if nb == s and len(path) >= 2:
                    return [s] + path + [s]
                if nb not in path and nb != s and len(path) < max_nodes:
                    queue.append(path + [nb])
        return None
