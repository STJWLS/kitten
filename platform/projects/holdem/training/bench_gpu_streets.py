#!/usr/bin/env python3
"""GPU vectorized range-vs-range equity benchmark over flop/turn/river.

This is a card/range expectation engine: all opponent combos and all future
board runouts are enumerated, hands are evaluated on GPU by a 5-card lookup
table + max over 21 subsets. It measures the expensive part of an exact
expectation model; betting tree is not included in this microbenchmark.
"""
import itertools, json, math, os, sys, time
from pathlib import Path
import numpy as np
import torch
from gpu_range_engine import build_table, comb_table

ROOT = Path(__file__).resolve().parent
DEVICE = torch.device(os.environ.get("BENCH_DEVICE", "cuda" if torch.cuda.is_available() else "cpu"))


def make_worlds(street, seed=7):
    rng = np.random.default_rng(seed)
    deck = list(range(52)); rng.shuffle(deck)
    hero = deck[:2]; board = deck[2:5] if street == "flop" else deck[2:6] if street == "turn" else deck[2:7]
    if street == "flop":
        known = set(hero + board); rem = [c for c in range(52) if c not in known]
        opps = list(itertools.combinations(rem, 2))
        per = math.comb(len(rem) - 2, 2)
        total = len(opps) * per
        opp_arr = np.empty((total, 2), np.int32); run_arr = np.empty((total, 2), np.int32)
        pos = 0
        for o in opps:
            rest = [c for c in rem if c not in o]
            runs = list(itertools.combinations(rest, 2))
            n = len(runs)
            opp_arr[pos:pos+n] = o
            run_arr[pos:pos+n] = np.asarray(runs, dtype=np.int32)
            pos += n
        return np.array(hero, np.int32), np.array(board, np.int32), opp_arr, run_arr
    if street == "turn":
        known = set(hero + board); rem = [c for c in range(52) if c not in known]
        opps = list(itertools.combinations(rem, 2))
        per = len(rem) - 2
        total = len(opps) * per
        opp_arr = np.empty((total, 2), np.int32); run_arr = np.empty((total, 1), np.int32)
        pos = 0
        for o in opps:
            rest = [c for c in rem if c not in o]
            n = len(rest)
            opp_arr[pos:pos+n] = o
            run_arr[pos:pos+n, 0] = rest
            pos += n
        return np.array(hero, np.int32), np.array(board, np.int32), opp_arr, run_arr
    known = set(hero + board); rem = [c for c in range(52) if c not in known]
    opps = list(itertools.combinations(rem, 2))
    opp_arr = np.asarray(opps, np.int32); run_arr = np.empty((len(opps), 0), np.int32)
    return np.array(hero, np.int32), np.array(board, np.int32), opp_arr, run_arr


def eval7(cards, table, ct, subs):
    # cards: [B,7]
    best = torch.full((cards.shape[0],), -1, dtype=torch.int64, device=cards.device)
    # Sort the 7 cards once; every 5-card subset inherits sorted order.
    cards = torch.sort(cards, dim=1).values
    for sub in subs:
        c = cards[:, sub]
        idx = ct[c[:, 0], 1] + ct[c[:, 1], 2] + ct[c[:, 2], 3] + ct[c[:, 3], 4] + ct[c[:, 4], 5]
        best = torch.maximum(best, table[idx])
    return best


def main():
    t0 = time.time(); table_np = build_table(); print("load/build table", round(time.time()-t0, 3), "s", flush=True)
    table = torch.tensor(table_np, dtype=torch.int64, device=DEVICE)
    ct = torch.tensor(comb_table(), dtype=torch.int64, device=DEVICE)
    subs = list(itertools.combinations(range(7), 5))
    # warm up CUDA kernels / allocator before timing
    if DEVICE.type == "cuda":
        warm = torch.arange(7, dtype=torch.long, device=DEVICE).repeat(100000, 1)
        for _ in range(3): eval7(warm, table, ct, subs)
        torch.cuda.synchronize()
    out = {"device": str(DEVICE), "table_build_or_load_s": round(time.time()-t0, 3)}
    for street in ["river", "turn", "flop"]:
        t = time.time(); hero, board, opp, run = make_worlds(street)
        gen = time.time() - t
        n = len(opp)
        hcards = np.concatenate([np.broadcast_to(hero, (n, 2)), np.broadcast_to(board, (n, len(board))), run], axis=1)
        ocards = np.concatenate([opp, np.broadcast_to(board, (n, len(board))), run], axis=1)
        h = torch.from_numpy(hcards).to(DEVICE); o = torch.from_numpy(ocards).to(DEVICE)
        torch.cuda.synchronize() if DEVICE.type == "cuda" else None
        t = time.time()
        eq = 0.0; win = tie = 0
        B = 500000
        for i in range(0, n, B):
            hs = eval7(h[i:i+B], table, ct, subs)
            os_ = eval7(o[i:i+B], table, ct, subs)
            w = (hs > os_).sum().item(); tt = (hs == os_).sum().item()
            win += w; tie += tt
        if DEVICE.type == "cuda": torch.cuda.synchronize()
        ev = time.time() - t
        equity = (win + 0.5 * tie) / n
        out[street] = {"worlds": n, "gen_s": round(gen, 3), "gpu_eval_s": round(ev, 3), "throughput": round(n / max(1e-9, ev)), "equity": equity}
        print(street, out[street], flush=True)
    print(json.dumps(out, indent=2))
    Path(ROOT / "out").mkdir(exist_ok=True)
    json.dump(out, open(ROOT / "out" / "gpu_street_bench.json", "w"), indent=2)

if __name__ == "__main__":
    main()
