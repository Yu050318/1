from __future__ import annotations

import torch
from torch.nn import functional as F


def align_features(
    support: torch.Tensor,
    query: torch.Tensor,
    use_mean: bool = True,
    use_variance: bool = True,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Calibrate unlabeled query features to the support distribution."""
    if not use_mean and not use_variance:
        return support, query
    eps = 1e-5
    support_mean = support.mean(dim=0, keepdim=True)
    query_mean = query.mean(dim=0, keepdim=True)
    support_std = support.var(dim=0, unbiased=False, keepdim=True).add(eps).sqrt()
    query_std = query.var(dim=0, unbiased=False, keepdim=True).add(eps).sqrt()
    calibrated = query
    if use_variance:
        calibrated = (calibrated - query_mean) / query_std * support_std
        calibrated = calibrated + (support_mean if use_mean else query_mean)
    elif use_mean:
        calibrated = query - query_mean + support_mean
    else:
        calibrated = query
    return support, calibrated


def prototypes(features: torch.Tensor, labels: torch.Tensor, ways: int) -> torch.Tensor:
    values = [features[labels == label].mean(dim=0) for label in range(ways)]
    return F.normalize(torch.stack(values), dim=-1)


def prototype_logits(query: torch.Tensor, centers: torch.Tensor, temperature: float = 10.0) -> torch.Tensor:
    return temperature * F.normalize(query, dim=-1) @ centers.T


def adapt_prototypes(
    query: torch.Tensor,
    centers: torch.Tensor,
    threshold: float = 0.9,
    update_weight: float = 0.25,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    logits = prototype_logits(query, centers)
    probabilities = logits.softmax(dim=-1)
    confidence, predicted = probabilities.max(dim=-1)
    accepted = confidence >= threshold
    updated = centers.clone()
    for label in range(centers.shape[0]):
        selected = query[accepted & (predicted == label)]
        if selected.numel():
            updated[label] = F.normalize(
                (1 - update_weight) * centers[label] + update_weight * selected.mean(dim=0), dim=0
            )
    final = prototype_logits(query, updated)
    return final, accepted, updated


def distribution_alignment_loss(first: torch.Tensor, second: torch.Tensor) -> torch.Tensor:
    mean_loss = (first.mean(dim=0) - second.mean(dim=0)).pow(2).mean()
    var_loss = (
        first.var(dim=0, unbiased=False).add(1e-5).sqrt()
        - second.var(dim=0, unbiased=False).add(1e-5).sqrt()
    ).pow(2).mean()
    return mean_loss + var_loss
