from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F


class ResidualBlock(nn.Module):
    def __init__(self, in_channels: int, out_channels: int):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(in_channels, out_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_channels),
            nn.LeakyReLU(0.1, inplace=True),
            nn.Conv2d(out_channels, out_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_channels),
            nn.LeakyReLU(0.1, inplace=True),
            nn.Conv2d(out_channels, out_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_channels),
        )
        self.shortcut = (
            nn.Identity()
            if in_channels == out_channels
            else nn.Sequential(
                nn.Conv2d(in_channels, out_channels, 1, bias=False),
                nn.BatchNorm2d(out_channels),
            )
        )
        self.pool = nn.MaxPool2d(2)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.pool(F.leaky_relu(self.body(x) + self.shortcut(x), 0.1))


class ResNet12(nn.Module):
    """Four-stage ResNet12 embedding encoder for 84x84 few-shot images."""

    def __init__(self, width: int = 64, embedding_dim: int = 512):
        super().__init__()
        channels = [width, width * 2, width * 4, width * 8]
        blocks = []
        incoming = 3
        for outgoing in channels:
            blocks.append(ResidualBlock(incoming, outgoing))
            incoming = outgoing
        self.blocks = nn.Sequential(*blocks)
        self.projection = nn.Linear(channels[-1], embedding_dim)
        self.embedding_dim = embedding_dim

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.blocks(x)
        x = F.adaptive_avg_pool2d(x, 1).flatten(1)
        return self.projection(x)


class SupervisedResNet12(nn.Module):
    def __init__(self, classes: int = 64):
        super().__init__()
        self.encoder = ResNet12()
        self.classifier = nn.Linear(self.encoder.embedding_dim, classes)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        features = self.encoder(x)
        return self.classifier(features), features


class EpisodicResNet12(nn.Module):
    def __init__(self, ways: int = 5, width: int = 64, embedding_dim: int = 512):
        super().__init__()
        self.encoder = ResNet12(width=width, embedding_dim=embedding_dim)
        self.classifier = nn.Linear(self.encoder.embedding_dim, ways)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.classifier(self.encoder(x))
