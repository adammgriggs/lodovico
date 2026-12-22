"""The whole-staff network, for training and for writing the ONNX file.

Lodovico itself does not import this module. Training (``tools/symbols/train_ctc.py``)
and a project's optional adaptation do. Both need PyTorch; writing the ONNX file
also needs the ``onnx`` package. The graph is built by hand so it contains only
the operators the built-in NumPy runner implements: Conv, Relu, Squeeze,
Transpose, GRU, Reshape and Gemm.

The weights are our own. Nothing is loaded from another optical-music program.
"""
from __future__ import annotations

import io

from .agnostic import N_CLASSES
from .ctc import IN_H

HIDDEN = 48
CONV = (
    # out channels, kernel (h, w), stride (h, w), padding
    (16, (3, 3), (2, 2), (1, 1)),
    (32, (3, 3), (2, 2), (1, 1)),
    (48, (3, 3), (2, 1), (1, 1)),
    (64, (3, 3), (2, 1), (1, 1)),
    (64, (4, 1), (1, 1), (0, 0)),
)


def _torch():
    try:
        import torch
    except ImportError:
        from .. import errors as E
        raise E.UsageError(
            "Adapting or training the staff reader needs the training libraries.",
            'Install them with: pip install -e ".[train]" . The original reader is unchanged.') from None
    return torch


def build():
    """A new network (PyTorch). Call only when PyTorch is installed."""
    torch = _torch()
    import torch.nn as nn

    class StaffCRNN(nn.Module):
        def __init__(self):
            super().__init__()
            layers = []
            cin = 1
            for cout, k, s, p in CONV:
                layers.append(nn.Conv2d(cin, cout, k, stride=s, padding=p))
                cin = cout
            self.convs = nn.ModuleList(layers)
            self.gru = nn.GRU(cin, HIDDEN, batch_first=False, bidirectional=True)
            self.fc = nn.Linear(HIDDEN * 2, N_CLASSES)

        def forward(self, x):
            for conv in self.convs:
                x = torch.relu(conv(x))
            # (batch, channels, 1, time) -> (time, batch, channels)
            x = x.squeeze(2).permute(2, 0, 1).contiguous()
            y, _h = self.gru(x)
            return self.fc(y)

    net = StaffCRNN()
    net.eval()
    return net


def load_bytes(raw: bytes):
    """A network whose weights are the bytes written by ``save_bytes``."""
    torch = _torch()
    try:
        obj = torch.load(io.BytesIO(raw), map_location="cpu", weights_only=True)
    except TypeError:
        obj = torch.load(io.BytesIO(raw), map_location="cpu")
    except Exception as e:  # noqa: BLE001
        from .. import errors as E
        raise E.UsageError("The adapted reader's training weights are damaged, so they were not used.",
                           "Reset the adapted reader and try again.", detail=repr(e)[:200]) from None
    state = obj.get("state") if isinstance(obj, dict) else None
    if not isinstance(state, dict):
        from .. import errors as E
        raise E.UsageError("The adapted reader's training weights are damaged, so they were not used.",
                           "Reset the adapted reader and try again.")
    net = build()
    try:
        net.load_state_dict(state)
    except (RuntimeError, ValueError) as e:
        from .. import errors as E
        raise E.UsageError("The adapted reader's training weights do not match this Lodovico.",
                           "Reset the adapted reader. The original reader is unchanged.",
                           detail=str(e)[:200]) from None
    net.eval()
    return net


def save_bytes(net) -> bytes:
    torch = _torch()
    buf = io.BytesIO()
    torch.save({"state": {k: v.detach().cpu() for k, v in net.state_dict().items()}}, buf)
    return buf.getvalue()


def _zrh(w):
    """PyTorch gate order (reset, update, new) -> ONNX order (update, reset, new)."""
    import numpy as np
    r, z, n = np.split(np.asarray(w, dtype=np.float32), 3, axis=0)
    return np.concatenate([z, r, n], axis=0)


def export_onnx(net) -> bytes:
    """The ONNX file (opset 17) for this network. Needs the ``onnx`` package."""
    try:
        import onnx
        from onnx import TensorProto, helper, numpy_helper
    except ImportError:
        from .. import errors as E
        raise E.UsageError(
            "Writing the staff reader needs the onnx package.",
            'Install the training libraries with: pip install -e ".[train]" .') from None
    import numpy as np
    sd = {k: v.detach().cpu().numpy().astype(np.float32) for k, v in net.state_dict().items()}
    inits = []
    nodes = []
    x = "strip"
    for i, _spec in enumerate(CONV):
        w = np.ascontiguousarray(sd[f"convs.{i}.weight"])
        b = np.ascontiguousarray(sd[f"convs.{i}.bias"])
        inits.append(numpy_helper.from_array(w, f"conv{i}_w"))
        inits.append(numpy_helper.from_array(b, f"conv{i}_b"))
        _c, k, s, p = CONV[i]
        y = f"conv{i}"
        nodes.append(helper.make_node(
            "Conv", [x, f"conv{i}_w", f"conv{i}_b"], [y],
            kernel_shape=list(k), strides=list(s), pads=[p[0], p[1], p[0], p[1]]))
        r = f"relu{i}"
        nodes.append(helper.make_node("Relu", [y], [r]))
        x = r
    inits.append(numpy_helper.from_array(np.asarray([2], np.int64), "sq_axes"))
    nodes.append(helper.make_node("Squeeze", [x, "sq_axes"], ["sq"]))
    nodes.append(helper.make_node("Transpose", ["sq"], ["seq"], perm=[2, 0, 1]))
    w_gru = np.stack([_zrh(sd["gru.weight_ih_l0"]), _zrh(sd["gru.weight_ih_l0_reverse"])])
    r_gru = np.stack([_zrh(sd["gru.weight_hh_l0"]), _zrh(sd["gru.weight_hh_l0_reverse"])])
    b_gru = np.stack([
        np.concatenate([_zrh(sd["gru.bias_ih_l0"]), _zrh(sd["gru.bias_hh_l0"])]),
        np.concatenate([_zrh(sd["gru.bias_ih_l0_reverse"]), _zrh(sd["gru.bias_hh_l0_reverse"])]),
    ])
    inits.append(numpy_helper.from_array(np.ascontiguousarray(w_gru), "gru_w"))
    inits.append(numpy_helper.from_array(np.ascontiguousarray(r_gru), "gru_r"))
    inits.append(numpy_helper.from_array(np.ascontiguousarray(b_gru), "gru_b"))
    nodes.append(helper.make_node(
        "GRU", ["seq", "gru_w", "gru_r", "gru_b"], ["gru_y"],
        hidden_size=HIDDEN, direction="bidirectional", linear_before_reset=1))
    inits.append(numpy_helper.from_array(np.asarray([-1, HIDDEN * 2], np.int64), "rs_shape"))
    nodes.append(helper.make_node("Reshape", ["gru_y", "rs_shape"], ["flat"]))
    weight = np.ascontiguousarray(sd["fc.weight"].T)  # (2H, classes)
    bias = np.ascontiguousarray(sd["fc.bias"])
    inits.append(numpy_helper.from_array(weight, "fc_w"))
    inits.append(numpy_helper.from_array(bias, "fc_b"))
    nodes.append(helper.make_node("Gemm", ["flat", "fc_w", "fc_b"], ["logits"]))
    graph = helper.make_graph(
        nodes, "staff-ctc",
        [helper.make_tensor_value_info("strip", TensorProto.FLOAT, [1, 1, IN_H, "width"])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["time", N_CLASSES])],
        inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    return model.SerializeToString()
