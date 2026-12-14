"""Neural credit-scoring model with preprocessing embedded in the exported graph."""

import torch
from torch import nn

from src.config import RAW_FEATURES


class CreditMLP(nn.Module):
    def __init__(self):
        super().__init__()
        width = len(RAW_FEATURES)
        self.register_buffer("feature_mean", torch.zeros(width))
        self.register_buffer("feature_scale", torch.ones(width))
        self.layers = nn.Sequential(
            nn.Linear(width, 64),
            nn.ReLU(),
            nn.Dropout(0.15),
            nn.Linear(64, 32),
            nn.ReLU(),
            nn.Dropout(0.1),
            nn.Linear(32, 1),
        )

    @staticmethod
    def canonicalize(features):
        # Match src.data.make_dataset.clean_data for the categories admitted by the API.
        education = features[:, 2:3]
        marriage = features[:, 3:4]
        education = torch.where((education == 0) | (education >= 5), 4.0, education)
        marriage = torch.where(marriage == 0, 3.0, marriage)
        return torch.cat((features[:, :2], education, marriage, features[:, 4:]), dim=1)

    @torch.no_grad()
    def fit_normalizer(self, features):
        cleaned = self.canonicalize(features)
        self.feature_mean.copy_(cleaned.mean(dim=0))
        self.feature_scale.copy_(cleaned.std(dim=0, unbiased=False).clamp_min(1e-6))

    def forward(self, features):
        normalized = (self.canonicalize(features) - self.feature_mean) / self.feature_scale
        return self.layers(normalized).squeeze(1)


class CreditProbability(nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, features):
        return torch.sigmoid(self.model(features))
