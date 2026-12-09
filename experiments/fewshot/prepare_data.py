from __future__ import annotations

import argparse
import pickle
import shutil
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DEST = ROOT / "datasets" / "mini-imagenet"
KAGGLE_DATASET = "whitemoon/miniimagenet"
SPLITS = ("train", "val", "test")


def download_archive(split: str, target: Path) -> None:
    filename = f"mini-imagenet-cache-{split}.pkl"
    url = f"https://www.kaggle.com/api/v1/datasets/download/{KAGGLE_DATASET}/{filename}"
    partial = target.with_suffix(target.suffix + ".zip.partial")
    subprocess.run([
        "curl.exe", "--location", "--fail", "--retry", "3", "--connect-timeout", "20",
        "--max-time", "1800", "--range", "0-", "--output", str(partial), url,
    ], check=True)
    if partial.stat().st_size < 1024:
        partial.unlink(missing_ok=True)
        raise RuntimeError("Kaggle response was unexpectedly small")
    with zipfile.ZipFile(partial) as archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if len(members) != 1 or PurePosixPath(members[0].filename).name != filename:
            raise RuntimeError(f"Unexpected {split} archive contents: {[item.filename for item in members[:3]]}")
        target_partial = target.with_suffix(target.suffix + ".partial")
        with archive.open(members[0]) as source, target_partial.open("wb") as output:
            shutil.copyfileobj(source, output, 4 * 1024 * 1024)
        target_partial.replace(target)
    partial.unlink(missing_ok=True)


def verify_cache(path: Path, expected_classes: int) -> None:
    with path.open("rb") as handle:
        cache = pickle.load(handle, encoding="latin1")
    images, classes = cache.get("image_data"), cache.get("class_dict")
    if images is None or not isinstance(classes, dict) or len(classes) != expected_classes:
        raise ValueError(f"Invalid cache structure in {path}")
    if len(images) != expected_classes * 600 or any(len(indices) != 600 for indices in classes.values()):
        raise ValueError(f"Unexpected image/class counts in {path}")
    if images[0].shape[:2] != (84, 84) or images[0].shape[-1] != 3:
        raise ValueError(f"Expected 84x84 RGB images in {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download canonical mini-ImageNet few-shot caches from Kaggle")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--archive-dir", type=Path, help="Use a directory containing mini-imagenet-cache-{train,val,test}.pkl files")
    args = parser.parse_args()
    destination = args.dest.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    archive_dir = args.archive_dir.resolve() if args.archive_dir else destination
    expected = {"train": 64, "val": 16, "test": 20}
    destination.mkdir(parents=True, exist_ok=True)
    for split, classes in expected.items():
        target = destination / f"mini-imagenet-cache-{split}.pkl"
        source = archive_dir / target.name
        if not target.is_file():
            if source.is_file() and source != target:
                shutil.copy2(source, target)
            else:
                download_archive(split, target)
        verify_cache(target, classes)
        print(f"{split}: {classes} classes × 600 images")
    print(f"Dataset ready: {destination}")
    print("ImageNet images and derived caches are subject to the source dataset terms; files remain untracked by Git.")


if __name__ == "__main__":
    main()
