#!/usr/bin/env python3
"""Pre-train / refine the ultra-lightweight screen-aware roaming MLP (~2.5 KB pure Python)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desk_agents.roam_brain import BRAIN_LOG_PATH, RoamBrain


def main() -> int:
    brain = RoamBrain()
    loss_syn = brain.pretrain_synthetic(epochs=200)
    print(f"Pre-trained synthetic priors: loss={loss_syn:.4f}")

    if BRAIN_LOG_PATH.is_file():
        xs, ys = [], []
        for ln in BRAIN_LOG_PATH.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            row = json.loads(ln)
            xs.append([float(v) for v in row["feat"]])
            ys.append(float(row["reward"]))
        if xs:
            loss_fb = 0.0
            for _ in range(40):
                loss_fb = brain.train_step(xs, ys, lr=0.03)
            print(f"Fine-tuned on {len(xs)} real user feedback events: loss={loss_fb:.4f}")

    brain.save()
    print("Saved model:", json.dumps(brain.info(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
