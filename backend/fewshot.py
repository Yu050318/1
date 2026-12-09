from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

try:
    import numpy as np
    import onnxruntime as ort
    from PIL import Image, ImageOps, UnidentifiedImageError
    RUNTIME_ERROR = None
except ModuleNotFoundError as exc:
    np = ort = Image = ImageOps = UnidentifiedImageError = None
    RUNTIME_ERROR = str(exc)

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "experiments" / "fewshot" / "artifacts"
MAX_IMAGE_BYTES = 5 * 1024 * 1024
_sessions: dict[str, Any] = {}


def model_status() -> dict[str, Any]:
    available = {}
    for method in ("baseline", "calibrated"):
        model = ARTIFACTS / f"{method}-seed42.onnx"
        available[method] = model.is_file() and RUNTIME_ERROR is None
    return {"available": any(available.values()) and RUNTIME_ERROR is None, "models": available, "runtime": "ONNX Runtime CPU", "dependency_error": RUNTIME_ERROR}


def _session(method: str) -> Any:
    if RUNTIME_ERROR:
        raise RuntimeError(f"Install few-shot runtime dependencies: {RUNTIME_ERROR}")
    if method not in ("baseline", "calibrated"):
        raise ValueError("method must be baseline or calibrated")
    if method not in _sessions:
        path = ARTIFACTS / f"{method}-seed42.onnx"
        if not path.is_file():
            raise FileNotFoundError(f"Model is not exported: {path.name}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        _sessions[method] = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    return _sessions[method]


def _decode_image(raw: bytes) -> np.ndarray:
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("each image must be between 1 byte and 5 MiB")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.width * source.height > 25_000_000:
                raise ValueError("image dimensions exceed 25 megapixels")
            image = ImageOps.fit(source.convert("RGB"), (84, 84), method=Image.Resampling.BILINEAR)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("unsupported or invalid image; upload JPEG, PNG, or WebP") from exc
    array = np.asarray(image, dtype=np.float32) / 255.0
    array = (array - np.array((0.472, 0.448, 0.403), dtype=np.float32)) / np.array((0.277, 0.269, 0.282), dtype=np.float32)
    return array.transpose(2, 0, 1)


def predict(method: str, support_images: list[bytes], support_labels: list[str], query_images: list[tuple[str, bytes]]) -> dict[str, Any]:
    support_labels = [label.strip() for label in support_labels]
    if len(support_images) != len(support_labels):
        raise ValueError("support image and label counts differ")
    if len(set(support_labels)) != 5 or any(not label for label in support_labels):
        raise ValueError("exactly five support classes are required")
    classes = list(dict.fromkeys(support_labels))
    class_indices = np.array([classes.index(label) for label in support_labels], dtype=np.int64)
    counts = np.bincount(class_indices, minlength=5)
    if len(support_images) not in (5, 25) or len(set(counts.tolist())) != 1:
        raise ValueError("provide exactly 1 or 5 support images for each of the five classes")
    if not 1 <= len(query_images) <= 30:
        raise ValueError("provide between 1 and 30 query images")

    session = _session(method)
    support = np.stack([_decode_image(image) for image in support_images])
    query = np.stack([_decode_image(image) for _, image in query_images])
    support_features = session.run(["features"], {"images": support})[0]
    query_features = session.run(["features"], {"images": query})[0]
    support_features /= np.maximum(np.linalg.norm(support_features, axis=-1, keepdims=True), 1e-8)
    query_features /= np.maximum(np.linalg.norm(query_features, axis=-1, keepdims=True), 1e-8)
    centers = np.stack([support_features[class_indices == index].mean(axis=0) for index in range(5)])
    centers /= np.maximum(np.linalg.norm(centers, axis=-1, keepdims=True), 1e-8)

    accepted = np.zeros(len(query), dtype=bool)
    calibration_degraded = method == "calibrated" and len(query) < 5
    if method == "calibrated" and not calibration_degraded:
        support_mean, query_mean = support_features.mean(axis=0, keepdims=True), query_features.mean(axis=0, keepdims=True)
        support_std = np.sqrt(support_features.var(axis=0, keepdims=True) + 1e-5)
        query_std = np.sqrt(query_features.var(axis=0, keepdims=True) + 1e-5)
        query_features = (query_features - query_mean) / query_std * support_std + support_mean
        query_features /= np.maximum(np.linalg.norm(query_features, axis=-1, keepdims=True), 1e-8)
        logits = query_features @ centers.T * 10.0
        probs = _softmax(logits)
        confidence, predicted = probs.max(axis=-1), probs.argmax(axis=-1)
        accepted = confidence >= 0.9
        for label in range(5):
            selected = query_features[accepted & (predicted == label)]
            if len(selected):
                centers[label] = 0.75 * centers[label] + 0.25 * selected.mean(axis=0)
                centers[label] /= max(np.linalg.norm(centers[label]), 1e-8)

    probabilities = _softmax(query_features @ centers.T * 10.0)
    results = []
    for (filename, _), row in zip(query_images, probabilities):
        order = np.argsort(row)[::-1]
        results.append({
            "filename": filename,
            "predicted_class": classes[int(order[0])],
            "confidence": float(row[order[0]]),
            "top5": [{"class": classes[int(index)], "confidence": float(row[index])} for index in order],
        })
    warning = "少于 5 张 query，跳过分布校准和原型更新。" if calibration_degraded else None
    return {"method": method, "classes": classes, "support_count": len(support_images), "query_count": len(query_images), "adapted_query_count": int(accepted.sum()), "transductive": method == "calibrated" and not calibration_degraded, "calibration_warning": warning, "predictions": results}


def _softmax(values: np.ndarray) -> np.ndarray:
    values = values - values.max(axis=-1, keepdims=True)
    exp = np.exp(values)
    return exp / exp.sum(axis=-1, keepdims=True)
