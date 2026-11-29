#!/usr/bin/env python3
"""Generate four all-AI self-play tables (easy/medium/hard/hell), then train one
difficulty-conditioned range model from the combined dataset.

Usage:
  python training/four_table_selfplay.py --hands=300 --full
"""
import argparse, json, subprocess, sys, os, shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parent
PROJ = ROOT.parent
DATA = ROOT / "data" / "four_tables"
OUT = ROOT / "out_four_tables"

def gen(diff, hands, full):
    out = DATA / f"{diff}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["node", "training/generate_selfplay.js",
           f"--hands={hands}", f"--policy=ai", f"--difficulty={diff}",
           f"--out={out}", "--model=web/range-model.js"]
    if not full:
        cmd.append("--fast")
    print("START", diff, flush=True)
    subprocess.run(cmd, cwd=str(PROJ), check=True)
    print("DONE", diff, flush=True)
    return diff, out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hands", type=int, default=300)
    ap.add_argument("--full", action="store_true", help="完整 AI 搜索，而不是 fast 模式")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--copy", action="store_true")
    args = ap.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    tables = ["easy", "medium", "hard", "hell"]
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = [ex.submit(gen, d, args.hands, args.full) for d in tables]
        files = []
        for f in as_completed(futures):
            d, p = f.result(); files.append((d, p))
    # stream-combine
    combined = DATA / "all.jsonl"
    counts = {}
    with open(combined, "w", encoding="utf-8") as out:
        for d, p in sorted(files):
            n = 0
            with open(p, encoding="utf-8") as src:
                for line in src:
                    out.write(line); n += 1
            counts[d] = n
            print(d, "rows", n, flush=True)
    print("combined", combined, "total", sum(counts.values()), flush=True)
    subprocess.run([sys.executable, "training/train_range_model.py",
                    "--data", str(combined), "--out", str(OUT),
                    f"--epochs={args.epochs}", f"--hidden={args.hidden}",
                    "--label-mode=rankpair"], cwd=str(PROJ), check=True)
    ev = subprocess.run([sys.executable, "training/eval_range_model.py",
                         "--data", str(combined), "--model", str(OUT / "range_model.pt"),
                         f"--hidden={args.hidden}"], cwd=str(PROJ), capture_output=True, text=True)
    print(ev.stdout[-2000:], flush=True)
    if args.copy:
        shutil.copyfile(OUT / "range-model.js", PROJ / "web" / "range-model.js")
        print("copied to web/range-model.js", flush=True)

if __name__ == "__main__":
    main()
