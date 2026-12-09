from __future__ import annotations

import argparse
import random
from collections import OrderedDict
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.func import functional_call
from torch.nn import functional as F
from torch.utils.data import DataLoader

from data import MiniImageNet, sample_episode
from methods import distribution_alignment_loss
from model import EpisodicResNet12, SupervisedResNet12

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "datasets" / "mini-imagenet"
ARTIFACTS = HERE / "artifacts"


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


def save(model: nn.Module, method: str, seed: int) -> Path:
    target = ARTIFACTS / f"{method}-seed{seed}.pt"
    target.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "method": method, "seed": seed}, target)
    return target


def train_supervised(
    train_set: MiniImageNet,
    method: str,
    seed: int,
    epochs: int,
    batch_size: int,
    alignment_weight: float,
    device: torch.device,
) -> None:
    seed_everything(seed)
    model = SupervisedResNet12(len(train_set.classes)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    loader = DataLoader(train_set, batch_size=batch_size, shuffle=True, num_workers=0, pin_memory=device.type == "cuda")
    for epoch in range(epochs):
        model.train()
        losses, correct, total = 0.0, 0, 0
        for images, labels in loader:
            images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            paired = model(torch.cat((images, images.flip(-1))))
            logits_a, logits_b = paired[0][:len(images)], paired[0][len(images):]
            features_a, features_b = paired[1][:len(images)], paired[1][len(images):]
            loss = F.cross_entropy(logits_a, labels) + F.cross_entropy(logits_b, labels)
            if method == "calibrated":
                loss = loss + alignment_weight * distribution_alignment_loss(features_a, features_b)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            losses += loss.item()
            correct += (logits_a.argmax(dim=1) == labels).sum().item()
            total += labels.numel()
        if epoch == 0 or (epoch + 1) % 10 == 0 or epoch + 1 == epochs:
            print(f"{method} seed={seed} epoch={epoch + 1}/{epochs} loss={losses / max(1, len(loader)):.4f} train_acc={correct / max(1, total):.4f}", flush=True)
    save(model.encoder, method, seed)
    del model
    if device.type == "cuda":
        torch.cuda.empty_cache()


def maml_episode(model: EpisodicResNet12, support: torch.Tensor, sy: torch.Tensor, query: torch.Tensor, qy: torch.Tensor, inner_lr: float, inner_steps: int) -> torch.Tensor:
    params = OrderedDict(model.named_parameters())
    buffers = {name: value.clone() for name, value in model.named_buffers()}
    for _ in range(inner_steps):
        logits = functional_call(model, (params, buffers), (support,))
        loss = F.cross_entropy(logits, sy)
        grads = torch.autograd.grad(loss, tuple(params.values()), create_graph=True)
        params = OrderedDict((name, value - inner_lr * grad) for (name, value), grad in zip(params.items(), grads))
    return F.cross_entropy(functional_call(model, (params, buffers), (query,)), qy)


def train_maml(train_set: MiniImageNet, seed: int, episodes: int, inner_steps: int, inner_lr: float, meta_lr: float, device: torch.device) -> None:
    seed_everything(seed)
    model = EpisodicResNet12().to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=meta_lr)
    model.train()
    for episode in range(episodes):
        shots = random.choice((1, 2, 3, 5))
        support, sy, query, qy = sample_episode(train_set, shots=shots, device=device, augment=True)
        loss = maml_episode(model, support, sy, query, qy, inner_lr, inner_steps)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 10.0)
        optimizer.step()
        if episode == 0 or (episode + 1) % 500 == 0 or episode + 1 == episodes:
            print(f"maml seed={seed} episode={episode + 1}/{episodes} shots={shots} query_loss={loss.item():.4f}", flush=True)
    save(model.encoder, "maml", seed)
    torch.save({"state_dict": model.state_dict(), "method": "maml", "seed": seed}, ARTIFACTS / f"maml-full-seed{seed}.pt")
    del model
    if device.type == "cuda":
        torch.cuda.empty_cache()


def main() -> None:
    parser = argparse.ArgumentParser(description="Train mini-ImageNet ResNet12 baselines and MAML")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--maml-episodes", type=int, default=10000)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--alignment-weight", type=float, default=0.1)
    parser.add_argument("--inner-steps", type=int, default=5)
    parser.add_argument("--inner-lr", type=float, default=0.01)
    parser.add_argument("--meta-lr", type=float, default=0.0003)
    parser.add_argument("--methods", nargs="+", choices=("baseline", "calibrated", "maml"), default=("baseline", "calibrated", "maml"))
    args = parser.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"device={device} torch={torch.__version__} cuda={torch.cuda.is_available()}", flush=True)
    train_set = MiniImageNet(args.data, "train", augment=True, cache_images=True)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    for seed in args.seeds:
        if "baseline" in args.methods:
            train_supervised(train_set, "baseline", seed, args.epochs, args.batch_size, 0.0, device)
        if "calibrated" in args.methods:
            train_supervised(train_set, "calibrated", seed, args.epochs, args.batch_size, args.alignment_weight, device)
        if "maml" in args.methods:
            train_maml(train_set, seed, args.maml_episodes, args.inner_steps, args.inner_lr, args.meta_lr, device)


if __name__ == "__main__":
    main()
