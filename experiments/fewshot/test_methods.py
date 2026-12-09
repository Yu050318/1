import torch

from methods import adapt_prototypes, align_features, prototypes
from model import EpisodicResNet12
from train import maml_episode


def test_alignment_statistics() -> None:
    support = torch.tensor([[1.0, 10.0], [3.0, 14.0], [5.0, 18.0]])
    query = torch.tensor([[20.0, 4.0], [24.0, 8.0], [28.0, 12.0]])
    unchanged, same = align_features(support, query, use_mean=False, use_variance=False)
    assert torch.equal(unchanged, support) and torch.equal(same, query)
    _, mean_only = align_features(support, query, use_variance=False)
    assert torch.allclose(mean_only.mean(0), support.mean(0), atol=1e-5)
    _, variance_only = align_features(support, query, use_mean=False)
    assert torch.allclose(variance_only.std(0, unbiased=False), support.std(0, unbiased=False), atol=1e-5)
    _, both = align_features(support, query)
    assert torch.allclose(both.mean(0), support.mean(0), atol=1e-5)
    assert torch.allclose(both.std(0, unbiased=False), support.std(0, unbiased=False), atol=1e-5)


def test_prototype_update_rejects_low_confidence() -> None:
    support = torch.tensor([[1.0, 0.0], [0.0, 1.0]])
    labels = torch.tensor([0, 1])
    centers = prototypes(support, labels, 2)
    query = torch.tensor([[0.9, 0.1], [0.7, 0.7]])
    logits, accepted, updated = adapt_prototypes(query, centers, threshold=0.95)
    assert logits.shape == (2, 2)
    assert accepted.tolist() == [True, False]
    assert not torch.allclose(updated[0], centers[0])


def test_maml_second_order_meta_gradient() -> None:
    model = EpisodicResNet12(width=4, embedding_dim=16)
    support = torch.randn(5, 3, 84, 84)
    support_labels = torch.arange(5)
    query = torch.randn(5, 3, 84, 84)
    query_labels = torch.arange(5)
    loss = maml_episode(model, support, support_labels, query, query_labels, inner_lr=0.01, inner_steps=1)
    loss.backward()
    assert torch.isfinite(loss)
    assert any(parameter.grad is not None for parameter in model.parameters())


if __name__ == "__main__":
    test_alignment_statistics()
    test_prototype_update_rejects_low_confidence()
    test_maml_second_order_meta_gradient()
    print("few-shot methods: ok")
