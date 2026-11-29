#!/usr/bin/env python3
"""Recover policy labels from all-AI belief rows.

Belief rows contain the public history *before* the observer's action and are
written once per target. We group rows by (game, hand, history). The next
history group contains the action appended by the previous observer. This lets
us reconstruct one policy sample per actual AI decision without re-running the
game.
"""
import json, sys, argparse
from pathlib import Path
from collections import OrderedDict, defaultdict

def hkey(h):
    return json.dumps(h, ensure_ascii=False, sort_keys=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="training/data/four_tables/all.jsonl")
    ap.add_argument("--out", default="training/data/policy_recovered.jsonl")
    a = ap.parse_args()
    # game/hand -> ordered history groups; each group's first row is a rep
    games = defaultdict(lambda: OrderedDict())
    n_in = 0
    with open(a.data, encoding="utf-8") as f:
        for line in f:
            try: r = json.loads(line)
            except Exception: continue
            n_in += 1
            key = (r.get("gameId"), r.get("handNo"))
            hk = hkey(r.get("history", []))
            if hk not in games[key]:
                games[key][hk] = r
    n_out = 0
    with open(a.out, "w", encoding="utf-8") as out:
        for (gid, hand), groups in games.items():
            items = list(groups.values())
            for idx in range(len(items) - 1):
                r = items[idx]
                nxt = items[idx + 1]
                hs = r.get("history", [])
                nh = nxt.get("history", [])
                if len(nh) != len(hs) + 1:
                    continue
                act = nh[-1]
                if act.get("seat") != r.get("observerSeat"):
                    continue
                row = dict(r)
                row["action"] = act.get("type")
                row["actionAmount"] = act.get("amount", 0)
                # 去掉 target 相关信息，作为 policy 行
                row.pop("targetSeat", None); row.pop("targetHole", None); row.pop("targetHistory", None)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                n_out += 1
    print(json.dumps({"input_rows": n_in, "games": len(games), "policy_rows": n_out, "out": a.out}, ensure_ascii=False))

if __name__ == "__main__":
    main()
