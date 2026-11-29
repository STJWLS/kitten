#!/usr/bin/env python3
"""Depth-controlled belief + policy model.

Design:
  observation features -> shared embedding
  depth d (1..4) -> depth embedding + d residual refinement steps
  -> belief head (91 rank-pair classes)
  -> policy head (fold/check/call/raise)

Temperature is NOT part of depth. It is applied only when sampling/evaluating
the policy: softmax(logits / T). This keeps depth and temperature orthogonal.
"""
import argparse, json, math, os, random, sys
from collections import Counter
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_range_model import featurize, rank_pair_idx, RANK_PAIR_COUNT

ACTIONS = ["fold", "check", "call", "raise"]
ACTION_INDEX = {a: i for i, a in enumerate(ACTIONS)}
MAX_DEPTH = 4

def _py_hand_strength(hole, board):
    if not hole or len(hole) != 2: return 0.0
    rv = {"2":2,"3":3,"4":4,"5":5,"6":6,"7":7,"8":8,"9":9,"10":10,"J":11,"Q":12,"K":13,"A":14}
    vals = [rv.get(c.get("r"), 0) for c in hole]
    hi, lo = max(vals), min(vals)
    pair = hi == lo
    suited = hole[0].get("s") == hole[1].get("s")
    s = (hi + lo) / 28 * 0.55
    if pair: s += 0.40
    elif suited: s += 0.08
    gap = hi - lo
    if gap <= 1: s += 0.06
    elif gap <= 2: s += 0.03
    # 简易翻后强度：以最多同点数/同花数量给一点额外权重
    cards = list(hole) + list(board or [])
    by_rank = {}
    by_suit = {}
    for c in cards:
        by_rank[c.get("r")] = by_rank.get(c.get("r"), 0) + 1
        by_suit[c.get("s")] = by_suit.get(c.get("s"), 0) + 1
    if board and len(board) >= 3:
        maxrank = max(by_rank.values()) if by_rank else 1
        maxsuit = max(by_suit.values()) if by_suit else 1
        s += 0.12 * maxrank + 0.08 * maxsuit
    return max(0.0, min(1.0, s))

def policy_featurize(row):
    # 用同一套公开特征；目标是观察者自己，仅用于 policy head。
    r = dict(row)
    r["targetSeat"] = row["observerSeat"]
    r["targetHole"] = row["observerHole"]
    r["targetHistory"] = [a for a in row.get("history", []) if a.get("seat") == row["observerSeat"]]
    r["targetDifficulty"] = row.get("observerDifficulty", "")
    r["target"] = row.get("observer", {})
    out = featurize(r)
    # 显式牌力/牌型特征：降低从 one-hot 中隐式学习强度的难度
    hole = row.get("observerHole", [])
    board = row.get("board", [])
    strength = _py_hand_strength(hole, board)
    out.append(strength)
    out.append(strength * strength)
    out.append(1.0 if hole and hole[0].get("r") == hole[1].get("r") else 0.0)
    out.append(1.0 if hole and hole[0].get("s") == hole[1].get("s") else 0.0)
    return out

class BeliefDataset(Dataset):
    def __init__(self, rows):
        self.x = torch.tensor([featurize(r) for r in rows], dtype=torch.float32)
        self.y = torch.tensor([rank_pair_idx(r["targetHole"]) for r in rows], dtype=torch.long)
        self.groups = [r["gameId"] for r in rows]
    def __len__(self): return len(self.x)
    def __getitem__(self, i): return self.x[i], self.y[i]

class PolicyDataset(Dataset):
    def __init__(self, rows):
        self.x = torch.tensor([policy_featurize(r) for r in rows], dtype=torch.float32)
        self.y = torch.tensor([ACTION_INDEX.get(r.get("action"), 1) for r in rows], dtype=torch.long)
        self.groups = [r["gameId"] for r in rows]
    def __len__(self): return len(self.x)
    def __getitem__(self, i): return self.x[i], self.y[i]

class DepthNet(nn.Module):
    """A stack of distinct residual refinement blocks, with early exits.

    depth d uses the first d blocks. Training applies deep supervision at every
    depth so deeper paths must be useful, not just longer.
    """
    def __init__(self, input_dim, hidden=128, max_depth=MAX_DEPTH):
        super().__init__()
        self.embed = nn.Linear(input_dim, hidden)
        self.blocks = nn.ModuleList([
            nn.Sequential(nn.LayerNorm(hidden), nn.Linear(hidden, hidden), nn.ReLU(),
                          nn.Linear(hidden, hidden), nn.Dropout(0.05))
            for _ in range(max_depth)
        ])
        # identity-init residual blocks: deeper paths start as no-op and must learn to help
        for block in self.blocks:
            nn.init.zeros_(block[3].weight); nn.init.zeros_(block[3].bias)
        self.belief = nn.Linear(hidden, RANK_PAIR_COUNT)
        self.policy = nn.Linear(hidden, 4)
    def forward(self, x, depth=None, all_depths=False):
        h = self.embed(x)
        outs = []
        maxd = MAX_DEPTH if all_depths else int(depth)
        for i in range(maxd):
            h = h + self.blocks[i](h)
            outs.append((self.belief(h), self.policy(h)))
        return outs if all_depths else outs[-1]

def split(rows, seed=7, val_frac=.15):
    groups = sorted(set(r["gameId"] for r in rows)); random.Random(seed).shuffle(groups)
    nval = max(1, int(len(groups) * val_frac)); val = set(groups[:nval])
    return [r for r in rows if r["gameId"] not in val], [r for r in rows if r["gameId"] in val]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--belief", default="training/data/heuristic.jsonl")
    ap.add_argument("--policy", default="training/data/depth_policy.jsonl")
    ap.add_argument("--out", default="training/out_depth")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=8e-4)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    torch.manual_seed(7); random.seed(7); np.random.seed(7)
    os.makedirs(args.out, exist_ok=True)
    def load(path):
        out = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                if args.limit and len(out) >= args.limit: break
                try: out.append(json.loads(line))
                except Exception: pass
        return out
    belief = load(args.belief); policy = load(args.policy)
    bt, bv = split(belief); pt, pv = split(policy)
    print("belief", len(bt), len(bv), "policy", len(pt), len(pv), flush=True)
    btrain = DataLoader(BeliefDataset(bt), batch_size=args.batch, shuffle=True)
    bval = DataLoader(BeliefDataset(bv), batch_size=args.batch, shuffle=False)
    ptrain = DataLoader(PolicyDataset(pt), batch_size=64, shuffle=True)
    pval = DataLoader(PolicyDataset(pv), batch_size=64, shuffle=False)
    input_dim = btrain.dataset.x.shape[1]
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = DepthNet(input_dim, hidden=args.hidden).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    ce = nn.CrossEntropyLoss(label_smoothing=0.02)
    policy_iter = iter(ptrain)
    best = 99
    for epoch in range(1, args.epochs + 1):
        model.train(); total_b = total_p = 0; nb = np_ = 0
        for xb, yb in btrain:
            try: xp, yp = next(policy_iter)
            except StopIteration: policy_iter = iter(ptrain); xp, yp = next(policy_iter)
            xb, yb, xp, yp = xb.to(device), yb.to(device), xp.to(device), yp.to(device)
            opt.zero_grad()
            # deep supervision: every depth must produce a usable output
            b_outs = model(xb, all_depths=True)
            p_outs = model(xp, all_depths=True)
            loss_b = sum(ce(lb, yb) for lb, _ in b_outs) / MAX_DEPTH
            loss_p = sum(ce(pol, yp) for _, pol in p_outs) / MAX_DEPTH
            loss = loss_b + 0.35 * loss_p
            loss.backward(); opt.step()
            total_b += loss_b.item() * len(yb); nb += len(yb)
            total_p += loss_p.item() * len(yp); np_ += len(yp)
        model.eval()
        metrics = {}
        with torch.no_grad():
            for depth in range(1, MAX_DEPTH + 1):
                vloss = vt = 0; top1 = top5 = top10 = 0; n = 0; ranks = []
                for x, y in bval:
                    x, y = x.to(device), y.to(device)
                    logits, _ = model(x, depth)
                    vloss += ce(logits, y).item() * len(y); n += len(y)
                    order = logits.argsort(dim=1, descending=True)
                    pos = (order == y[:, None]).float().argmax(dim=1)
                    ranks.extend((pos + 1).tolist())
                    top1 += (pos == 0).sum().item(); top5 += (pos < 5).sum().item(); top10 += (pos < 10).sum().item()
                vloss /= max(1, n)
                # policy accuracy / temperature NLL for this depth
                pcorrect = pnll1 = 0; pn = 0
                for x, y in pval:
                    x, y = x.to(device), y.to(device)
                    _, logits = model(x, depth)
                    pcorrect += (logits.argmax(1) == y).sum().item()
                    pnll1 += torch.nn.functional.cross_entropy(logits, y, reduction="sum").item(); pn += len(y)
                metrics[depth] = dict(belief_loss=vloss, top1=top1/n, top5=top5/n, top10=top10/n, median_rank=float(np.median(ranks)), policy_acc=pcorrect/pn, policy_nll=pnll1/pn)
                print(f"epoch {epoch} depth {depth} " + json.dumps(metrics[depth]), flush=True)
        best = min(best, min(m["belief_loss"] for m in metrics.values()))
        torch.save({"state_dict": model.state_dict(), "input_dim": input_dim, "hidden": args.hidden, "max_depth": MAX_DEPTH}, os.path.join(args.out, "depth_model.pt"))
        with open(os.path.join(args.out, "metrics.json"), "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2)
    print("saved", os.path.join(args.out, "depth_model.pt"))

if __name__ == "__main__":
    main()
