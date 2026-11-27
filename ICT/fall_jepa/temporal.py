from __future__ import annotations
import torch
from torch import nn
from torch.nn import functional as F

class CausalResidualBlock(nn.Module):

    def __init__(self, channels, kernel, dilation, dropout):
        super().__init__()
        self.left = (kernel - 1) * dilation
        self.conv1 = nn.Conv1d(channels, channels, kernel, dilation=dilation)
        self.conv2 = nn.Conv1d(channels, channels, kernel, dilation=dilation)
        (self.norm1, self.norm2) = (nn.LayerNorm(channels), nn.LayerNorm(channels))
        self.dropout = nn.Dropout(dropout)

    def forward(self, x):
        y = self.conv1(F.pad(x.transpose(1, 2), (self.left, 0))).transpose(1, 2)
        y = self.dropout(F.gelu(self.norm1(y)))
        y = self.conv2(F.pad(y.transpose(1, 2), (self.left, 0))).transpose(1, 2)
        return x + self.dropout(F.gelu(self.norm2(y)))

class CausalTCN(nn.Module):

    def __init__(self, input_dim, hidden_dim, channels, dilations, kernel=3, dropout=0.1):
        super().__init__()
        self.input = nn.Linear(input_dim, channels)
        self.blocks = nn.ModuleList([CausalResidualBlock(channels, kernel, d, dropout) for d in dilations])
        self.output = nn.Linear(channels, hidden_dim)
        self.receptive_field = 1 + 2 * (kernel - 1) * sum(dilations)

    def forward(self, x, hidden=None):
        if hidden is not None:
            raise ValueError('TCN状态由流式缓冲管理，不接受GRU隐藏状态')
        x = self.input(x)
        for block in self.blocks:
            x = block(x)
        return (self.output(x), None)

def build_temporal(cfg):
    return CausalTCN(cfg.hidden_dim, cfg.hidden_dim, cfg.tcn_channels, cfg.tcn_dilations, cfg.tcn_kernel_size, cfg.dropout)
