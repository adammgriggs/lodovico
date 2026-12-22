"""The symbol detector: a small fully convolutional centre-heatmap network, written from scratch.

Input: a straightened staff strip, 1 x 112 x W (the 100-px strip padded by 6 px top and
bottom), grey 0..1 with ink dark. Output at stride 4: a heatmap per class (sigmoid), the box
size (log of width and height in strip pixels) and the sub-cell offset of the centre.
About 0.4 M parameters; depthwise-separable convolutions; exported to ONNX (opset 17).
"""
from __future__ import annotations

import torch
from torch import nn

PAD = 6
IN_H = 112
STRIDE = 4


def _cbr(cin, cout, k=3, s=1, groups=1, d=1):
    return nn.Sequential(nn.Conv2d(cin, cout, k, s, padding=d * (k // 2), dilation=d, groups=groups, bias=False),
                         nn.BatchNorm2d(cout), nn.ReLU(inplace=True))


class DS(nn.Module):
    """Depthwise 3x3 + pointwise 1x1, with a residual when the shape allows."""

    def __init__(self, cin, cout, s=1, d=1):
        super().__init__()
        self.dw = _cbr(cin, cin, 3, s, groups=cin, d=d)
        self.pw = _cbr(cin, cout, 1)
        self.res = s == 1 and cin == cout

    def forward(self, x):
        y = self.pw(self.dw(x))
        return x + y if self.res else y


class Detector(nn.Module):
    def __init__(self, n_classes: int, width: int = 1):
        super().__init__()
        c1, c2, c3, c4 = 24 * width, 48 * width, 96 * width, 160 * width
        self.stem = nn.Sequential(_cbr(1, 16, 3, 1), _cbr(16, c1, 3, 2))          # /2
        self.s2 = nn.Sequential(DS(c1, c2, 2), DS(c2, c2), DS(c2, c2))           # /4
        self.s3 = nn.Sequential(DS(c2, c3, 2), DS(c3, c3), DS(c3, c3), DS(c3, c3, d=2))   # /8
        self.s4 = nn.Sequential(DS(c3, c4, 2), DS(c4, c4), DS(c4, c4, d=2), DS(c4, c4))   # /16
        n = 64
        self.l2, self.l3, self.l4 = nn.Conv2d(c2, n, 1), nn.Conv2d(c3, n, 1), nn.Conv2d(c4, n, 1)
        self.up = nn.Upsample(scale_factor=2, mode="nearest")
        self.fuse3 = DS(n, n)
        self.fuse2 = nn.Sequential(DS(n, n), DS(n, n))
        self.hm = nn.Sequential(_cbr(n, n), nn.Conv2d(n, n_classes, 1))
        self.wh = nn.Sequential(_cbr(n, n), nn.Conv2d(n, 2, 1))
        self.off = nn.Sequential(_cbr(n, n), nn.Conv2d(n, 2, 1))
        nn.init.constant_(self.hm[-1].bias, -2.19)

    def forward(self, x):
        x2 = self.s2(self.stem(x))
        x3 = self.s3(x2)
        x4 = self.s4(x3)
        p3 = self.fuse3(self.l3(x3) + self.up(self.l4(x4)))
        p2 = self.fuse2(self.l2(x2) + self.up(p3))
        return torch.sigmoid(self.hm(p2)), self.wh(p2), self.off(p2)
