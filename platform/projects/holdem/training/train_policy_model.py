#!/usr/bin/env python3
"""Policy head / decision model training.

Input: public observation + own hole (493 features from the shared featurizer).
Outputs:
  action: fold / check / call / raise
  raise size: 5 bins, only supervised on raise samples.

Temperature is evaluated separately: softmax(logits / T); it does not alter the
network.
"""
import argparse, json, os, random, sys
from collections import Counter
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_range_model import featurize
from train_depth_model import policy_featurize, ACTION_INDEX, ACTIONS

SIZE_BINS = [0.35, 0.55, 0.8, 1.2]
def size_bin(row):
    pot = max(1.0, float(row.get("pot", 1)))
    ratio = float(row.get("actionAmount", 0)) / pot
    for i, x in enumerate(SIZE_BINS):
        if ratio <= x: return i
    return len(SIZE_BINS)

class PolicyDataset(Dataset):
    def __init__(self, rows):
        self.x = torch.tensor([policy_featurize(r) for r in rows], dtype=torch.float32)
        self.y = torch.tensor([ACTION_INDEX.get(r.get("action"), 1) for r in rows], dtype=torch.long)
        self.s = torch.tensor([size_bin(r) for r in rows], dtype=torch.long)
        self.m = torch.tensor([1.0 if r.get("action") == "raise" else 0.0 for r in rows], dtype=torch.float32)
        self.groups = [r["gameId"] for r in rows]
    def __len__(self): return len(self.x)
    def __getitem__(self, i): return self.x[i], self.y[i], self.s[i], self.m[i]

class PolicyNet(nn.Module):
    def __init__(self, input_dim, hidden=256):
        super().__init__()
        self.trunk = nn.Sequential(
            nn.Linear(input_dim, hidden), nn.ReLU(), nn.Dropout(0.12),
            nn.Linear(hidden, hidden // 2), nn.ReLU(), nn.Dropout(0.08),
        )
        self.action = nn.Linear(hidden // 2, 4)
        self.size = nn.Linear(hidden // 2, 5)
    def forward(self, x):
        h = self.trunk(x)
        return self.action(h), self.size(h)

def split(rows, seed=11, frac=.15):
    groups = sorted(set(r["gameId"] for r in rows)); random.Random(seed).shuffle(groups)
    n = max(1, int(len(groups) * frac)); v = set(groups[:n])
    return [r for r in rows if r["gameId"] not in v], [r for r in rows if r["gameId"] in v]

def macro_f1(y, p, n=4):
    f = []
    for c in range(n):
        tp = sum(1 for a, b in zip(y, p) if a == c and b == c)
        fp = sum(1 for a, b in zip(y, p) if a != c and b == c)
        fn = sum(1 for a, b in zip(y, p) if a == c and b != c)
        f.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return sum(f) / n

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="training/data/policy_heur.jsonl")
    ap.add_argument("--out", default="training/out_policy")
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--lr", type=float, default=8e-4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    os.makedirs(a.out, exist_ok=True)
    rows = []
    with open(a.data, encoding="utf-8") as f:
        for line in f:
            if a.limit and len(rows) >= a.limit: break
            try: rows.append(json.loads(line))
            except Exception: pass
    tr, va = split(rows)
    print("rows", len(rows), "train", len(tr), "val", len(va), flush=True)
    ds = PolicyDataset(tr); dv = PolicyDataset(va)
    counts = Counter(int(y) for _, y, _, _ in ds)
    total = sum(counts.values())
    weights = torch.tensor([total / (4 * max(1, counts.get(i, 0))) for i in range(4)], dtype=torch.float32)
    print("action counts", counts, "weights", weights, flush=True)
    dl = DataLoader(ds, batch_size=a.batch, shuffle=True)
    dvdl = DataLoader(dv, batch_size=a.batch, shuffle=False)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = PolicyNet(ds.x.shape[1], hidden=a.hidden).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=2e-4)
    ce = nn.CrossEntropyLoss(weight=weights.to(device), label_smoothing=0.03)
    ce_size = nn.CrossEntropyLoss()
    best = -1.0
    for epoch in range(1, a.epochs + 1):
        model.train(); tot = n = 0
        for x, y, s, m in dl:
            x, y, s, m = x.to(device), y.to(device), s.to(device), m.to(device)
            opt.zero_grad(); la, ls = model(x)
            loss = ce(la, y)
            if m.sum() > 0:
                loss = loss + 0.35 * (ce_size(ls[m > 0], s[m > 0]))
            loss.backward(); opt.step()
            tot += loss.item() * len(y); n += len(y)
        model.eval(); correct = 0; total_v = 0; ytrue = []; ypred = []; size_correct = 0; size_n = 0
        with torch.no_grad():
            for x, y, s, m in dvdl:
                x, y, s, m = x.to(device), y.to(device), s.to(device), m.to(device)
                la, ls = model(x)
                pred = la.argmax(1)
                ytrue.extend(y.cpu().tolist()); ypred.extend(pred.cpu().tolist())
                correct += (pred == y).sum().item(); total_v += len(y)
                if m.sum() > 0:
                    size_correct += (ls[m > 0].argmax(1) == s[m > 0]).sum().item(); size_n += int(m.sum().item())
        acc = correct / max(1, total_v)
        f1 = macro_f1(ytrue, ypred)
        # temperature NLL
        tm = {}
        model.eval()
        for T in [0.5, 0.75, 1.0, 1.25, 1.5]:
            nll = 0; nn_ = 0
            with torch.no_grad():
                for x, y, s, m in dvdl:
                    x, y = x.to(device), y.to(device)
                    la, _ = model(x)
                    nll += nn.functional.cross_entropy(la / T, y, reduction="sum").item(); nn_ += len(y)
            tm[T] = nll / max(1, nn_)
        print(f"epoch {epoch} loss {tot/max(1,n):.4f} acc {acc:.4f} macroF1 {f1:.4f} size_acc {size_correct/max(1,size_n):.4f} T-NLL {tm}", flush=True)
        if acc > best:
            best = acc
            torch.save({"state_dict": model.state_dict(), "input_dim": ds.x.shape[1], "hidden": a.hidden}, os.path.join(a.out, "policy_model.pt"))
            json.dump({"action_acc": acc, "macro_f1": f1, "size_acc": size_correct / max(1, size_n), "temperature_nll": tm, "counts": counts}, open(os.path.join(a.out, "policy_metrics.json"), "w"), indent=2)
    print("saved", os.path.join(a.out, "policy_model.pt"))

if __name__ == "__main__":
    main()
