#!/usr/bin/env python3
"""Iterative all-AI self-play loop.

Each round:
  1. all seats are AI (seat 0 too);
  2. current range prior is loaded into the self-play bots;
  3. trajectories are logged with all hole cards for labels;
  4. Torch range model is retrained;
  5. new weights replace the browser prior.

This is a self-play bootstrapping loop (GAN-like in the loose sense:
the current range model changes the opponents' behavior, which changes the
next dataset). It is not a true adversarial generator/discriminator setup.
"""
import argparse, os, shutil, subprocess, sys, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJ = ROOT.parent
WEB = PROJ / "web"

def run(cmd):
    print("\n$", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(PROJ), check=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--hands", type=int, default=100)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--fast", action="store_true", help="use reduced AI search for speed")
    ap.add_argument("--keep-only-better", action="store_true")
    args = ap.parse_args()
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    best_loss = float("inf")
    for r in range(1, args.rounds + 1):
        data = data_dir / f"selfplay_round{r}.jsonl"
        out = ROOT / f"out_round{r}"
        cmd = ["node", "training/generate_selfplay.js",
               f"--hands={args.hands}", f"--out={data}", "--policy=ai",
               "--model=web/range-model.js"]
        if not args.fast:
            cmd.append("--fast=false")
        run(cmd)
        run([sys.executable, "training/train_range_model.py", "--data", str(data),
             "--out", str(out), f"--epochs={args.epochs}",
             f"--hidden={args.hidden}", "--label-mode=rankpair"])
        # read val loss from training output? evaluate with held-out split style is easier
        ev = subprocess.run([sys.executable, "training/eval_range_model.py",
                             "--data", str(data), "--model", str(out / "range_model.pt"),
                             f"--hidden={args.hidden}"], cwd=str(PROJ), capture_output=True, text=True)
        try:
            metrics = json.loads(ev.stdout[ev.stdout.index("{"):])
        except Exception:
            metrics = {"loss": float("inf")}
        loss = metrics.get("loss", float("inf"))
        print(f"round {r} val_loss={loss:.4f} metrics={metrics}", flush=True)
        if (not args.keep_only_better) or loss < best_loss:
            best_loss = min(best_loss, loss)
            shutil.copyfile(out / "range-model.js", WEB / "range-model.js")
            print(f"round {r}: copied range-model.js to web", flush=True)

if __name__ == "__main__":
    main()
