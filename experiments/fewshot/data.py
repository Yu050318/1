from __future__ import annotations

import csv
import pickle
import random
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from torch.utils.data import Dataset

IMAGE_SIZE = 84
MEAN = (0.472, 0.448, 0.403)
STD = (0.277, 0.269, 0.282)


def image_tensor(image: Image.Image) -> torch.Tensor:
    image = ImageOps.fit(image.convert("RGB"), (IMAGE_SIZE, IMAGE_SIZE), method=Image.Resampling.BILINEAR)
    array = np.asarray(image, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(array).permute(2, 0, 1)
    mean = torch.tensor(MEAN).view(3, 1, 1)
    std = torch.tensor(STD).view(3, 1, 1)
    return (tensor - mean) / std


class MiniImageNet(Dataset):
    def __init__(self, root: str | Path, split: str, augment: bool = False, cache_images: bool = False):
        self.root = Path(root)
        self.split = split
        self.augment = augment
        self.cache_images = cache_images
        self._image_cache: dict[str, torch.Tensor] = {}
        cache_path = self.root / f"mini-imagenet-cache-{split}.pkl"
        self.image_data = None
        if cache_path.is_file():
            with cache_path.open("rb") as handle:
                cache = pickle.load(handle, encoding="latin1")
            self.image_data = cache["image_data"]
            self.class_to_paths = {label: [str(index) for index in indices] for label, indices in cache["class_dict"].items()}
            self.classes = sorted(self.class_to_paths)
            self.class_to_index = {label: index for index, label in enumerate(self.classes)}
            self.rows = [(str(int(index)), label) for label in self.classes for index in cache["class_dict"][label]]
            return
        self.images_dir = self.root / "images"
        self.csv_path = self.root / f"{split}.csv"
        if not self.images_dir.is_dir() or not self.csv_path.is_file():
            raise FileNotFoundError(f"Expected {self.images_dir} and {self.csv_path}; run prepare_data.py first")
        self.rows: list[tuple[str, str]] = []
        self.class_to_paths: dict[str, list[str]] = defaultdict(list)
        self.image_index: dict[str, list[Path]] = defaultdict(list)
        for path in self.images_dir.rglob("*"):
            if path.is_file():
                self.image_index[path.name].append(path)
        with self.csv_path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"filename", "label"}.issubset(reader.fieldnames):
                raise ValueError(f"{self.csv_path} must contain filename,label columns")
            for row in reader:
                name, label = row["filename"], row["label"]
                path = self.image_path(name, label)
                self.rows.append((name, label))
                self.class_to_paths[label].append(name)
        self.classes = sorted(self.class_to_paths)
        self.class_to_index = {label: index for index, label in enumerate(self.classes)}

    def image_path(self, name: str, label: str) -> Path:
        direct = self.images_dir / name
        if direct.is_file():
            return direct
        matches = self.image_index.get(Path(name).name, [])
        preferred = [path for path in matches if path.parent.name == label]
        if preferred:
            return preferred[0]
        if len(matches) == 1:
            return matches[0]
        raise FileNotFoundError(f"Image {name} for class {label!r} not found under {self.images_dir}")

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, int]:
        name, label = self.rows[index]
        return self.load_path(name, self.augment), self.class_to_index[label]

    def load_path(self, name: str, augment: bool = False) -> torch.Tensor:
        tensor = self._image_cache.get(name)
        if tensor is None:
            if self.image_data is not None:
                tensor = image_tensor(Image.fromarray(self.image_data[int(name)]))
            else:
                matches = self.image_index.get(Path(name).name, [])
                if len(matches) > 1 and Path(name).parent.name:
                    matches = [path for path in matches if path.parent.name == Path(name).parent.name] or matches
                path = self.images_dir / name if (self.images_dir / name).is_file() else matches[0]
                with Image.open(path) as image:
                    tensor = image_tensor(image)
            if self.cache_images:
                self._image_cache[name] = tensor
        if augment and random.random() < 0.5:
            tensor = tensor.flip(-1)
        return tensor


def sample_episode(
    dataset: MiniImageNet,
    ways: int = 5,
    shots: int = 1,
    queries: int = 15,
    device: torch.device | str = "cpu",
    augment: bool = False,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    labels = random.sample(dataset.classes, ways)
    support, support_y, query, query_y = [], [], [], []
    for local, label in enumerate(labels):
        paths = random.sample(dataset.class_to_paths[label], shots + queries)
        for name in paths[:shots]:
            support.append(dataset.load_path(name, augment))
            support_y.append(local)
        for name in paths[shots:]:
            query.append(dataset.load_path(name, augment))
            query_y.append(local)
    return (
        torch.stack(support).to(device),
        torch.tensor(support_y, dtype=torch.long, device=device),
        torch.stack(query).to(device),
        torch.tensor(query_y, dtype=torch.long, device=device),
    )
