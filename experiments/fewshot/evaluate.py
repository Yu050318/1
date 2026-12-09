from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from data import MiniImageNet, sample_episode
from methods import adapt_prototypes, align_features, prototype_logits, prototypes
from model import EpisodicResNet12, ResNet12

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "datasets" / "mini-imagenet"
ARTIFACTS = HERE / "artifacts"
RESULTS = HERE / "results"


def load_encoder(method: str, seed: int, device: torch.device) -> ResNet12:
    path = ARTIFACTS / f"{method}-seed{seed}.pt"
    checkpoint = torch.load(path, map_location=device, weights_only=False)
    encoder = ResNet12().to(device)
    state = checkpoint["state_dict"]
    encoder.load_state_dict(state)
    encoder.eval()
    return encoder


def load_maml(seed: int, device: torch.device) -> EpisodicResNet12:
    checkpoint = torch.load(ARTIFACTS / f"maml-full-seed{seed}.pt", map_location=device, weights_only=False)
    model = EpisodicResNet12().to(device)
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    return model


def maml_logits(model: EpisodicResNet12, support: torch.Tensor, sy: torch.Tensor, query: torch.Tensor, inner_steps: int, inner_lr: float) -> torch.Tensor:
    import copy
    task_model = copy.deepcopy(model)
    task_model.train()
    optimizer = torch.optim.SGD(task_model.parameters(), lr=inner_lr)
    for _ in range(inner_steps):
        optimizer.zero_grad(set_to_none=True)
        F.cross_entropy(task_model(support), sy).backward()
        optimizer.step()
    task_model.eval()
    with torch.no_grad():
        return task_model(query)


def score_episode(encoder: ResNet12, support: torch.Tensor, sy: torch.Tensor, query: torch.Tensor, mode: str) -> tuple[torch.Tensor, int]:
    with torch.no_grad():
        sf, qf = encoder(support), encoder(query)
        centers = prototypes(sf, sy, 5)
        if mode in ("mean", "variance", "mean_variance", "full"):
            sf, qf = align_features(sf, qf, mode in ("mean", "mean_variance", "full"), mode in ("variance", "mean_variance", "full"))
            centers = prototypes(sf, sy, 5)
        if mode in ("prototype_update", "full"):
            logits, accepted, _ = adapt_prototypes(qf, centers)
            return logits, int(accepted.sum().item())
        return prototype_logits(qf, centers), 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate 5-way mini-ImageNet episodes")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--episodes", type=int, default=600)
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--methods", nargs="+", choices=("baseline", "calibrated", "maml"), default=("baseline", "calibrated", "maml"))
    parser.add_argument("--inner-steps", type=int, default=5)
    parser.add_argument("--inner-lr", type=float, default=0.01)
    args = parser.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    test_set = MiniImageNet(args.data, "test", cache_images=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    rows = []
    modes = ("none", "mean", "variance", "mean_variance", "prototype_update", "full")
    for seed in args.seeds:
        random.seed(seed + 10000)
        np.random.seed(seed + 10000)
        torch.manual_seed(seed + 10000)
        for shots in (1, 5):
            for method in args.methods:
                encoder = None if method == "maml" else load_encoder(method, seed, device)
                maml = load_maml(seed, device) if method == "maml" else None
                method_modes = ("none",) if method == "baseline" else (modes if method == "calibrated" else ("maml",))
                for mode in method_modes:
                    accuracies, accepted = [], []
                    random.seed(seed + 10000 + shots)
                    for _ in range(args.episodes):
                        support, sy, query, qy = sample_episode(test_set, shots=shots, device=device)
                        if mode == "maml":
                            logits = maml_logits(maml, support, sy, query, args.inner_steps, args.inner_lr)
                            used = 0
                        else:
                            actual = mode
                            logits, used = score_episode(encoder, support, sy, query, actual)
                        accuracies.append((logits.argmax(dim=-1) == qy).float().mean().item())
                        accepted.append(used)
                    mean = float(np.mean(accuracies))
                    ci = float(1.96 * np.std(accuracies, ddof=1) / np.sqrt(len(accuracies))) if len(accuracies) > 1 else 0.0
                    rows.append({"method": method, "ablation": mode, "shots": shots, "seed": seed, "episodes": args.episodes, "accuracy": mean, "ci95": ci, "accepted_pseudo_labels": int(sum(accepted))})
                    print(f"{method:10} {mode:22} {shots}-shot {mean:.4f} ± {ci:.4f}", flush=True)
                del encoder, maml
    path = RESULTS / "episodes.json"
    path.write_text(json.dumps({"protocol": {"ways": 5, "queries_per_class": 15, "episodes": args.episodes, "seeds": args.seeds, "transductive": True}, "rows": rows}, indent=2), encoding="utf-8")
    with (RESULTS / "episodes.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"saved {path}")


if __name__ == "__main__":
    main()
