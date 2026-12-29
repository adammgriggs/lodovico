"""The whole-staff network, for training and for writing the ONNX file.

Five convolution layers find small visual patterns and reduce the staff picture
to a left-to-right sequence. Two stacked recurrent layers read that sequence in
both directions. One output layer then names the shape at each step, and another
names its position on the staff. Learning shapes separately from positions means
a minim is learned once, not as seventeen unrelated signs.

Training and adaptation share the loss at the end of this module. The labels
give the order of signs but not their horizontal locations, so the loss first
finds the most likely location of each known sign and uses those locations to
teach the position layer.

Lodovico itself does not import this module. Training (``tools/symbols/train_ctc.py``)
and a project's optional adaptation do. Both need PyTorch; writing the ONNX file
also needs the ``onnx`` package. The graph is built by hand so it contains only
the operators the built-in NumPy runner implements: Conv, Relu, Squeeze,
Transpose, GRU, Reshape and Gemm.

The weights are our own. Nothing is loaded from another optical-music program.
"""
from __future__ import annotations

import io

from .agnostic import IGNORE_POSITION, N_POSITIONS, N_SHAPE_CLASSES
from .ctc import IN_H

HIDDEN = 192
LAYERS = 2
CONV = (
    # out channels, kernel (h, w), stride (h, w), padding
    (32, (3, 3), (2, 2), (1, 1)),
    (64, (3, 3), (2, 2), (1, 1)),
    (96, (3, 3), (2, 1), (1, 1)),
    (128, (3, 3), (2, 1), (1, 1)),
    (128, (4, 1), (1, 1), (0, 0)),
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
            self.gru = nn.GRU(cin, HIDDEN, num_layers=LAYERS, batch_first=False, bidirectional=True)
            self.shape_head = nn.Linear(HIDDEN * 2, N_SHAPE_CLASSES)
            self.pos_head = nn.Linear(HIDDEN * 2, N_POSITIONS)

        def forward(self, x):
            for conv in self.convs:
                x = torch.relu(conv(x))
            # (batch, channels, 1, time) -> (time, batch, channels)
            x = x.squeeze(2).permute(2, 0, 1).contiguous()
            y, _h = self.gru(x)
            return self.shape_head(y), self.pos_head(y)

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
    x = "seq"
    inits.append(numpy_helper.from_array(np.asarray([-1, HIDDEN * 2], np.int64), "head_shape"))
    # Export one recurrent layer at a time. The two directions of the first
    # layer are put side by side to form the input of the second layer.
    for layer in range(LAYERS):
        pre = f"gru{layer}"
        suffix = ("", "_reverse")
        for kind, label in (("weight_ih", "w"), ("weight_hh", "r")):
            arr = np.stack([_zrh(sd[f"gru.{kind}_l{layer}{rev}"]) for rev in suffix])
            inits.append(numpy_helper.from_array(np.ascontiguousarray(arr), f"{pre}_{label}"))
        bias = np.stack([
            np.concatenate([_zrh(sd[f"gru.bias_ih_l{layer}{rev}"]), _zrh(sd[f"gru.bias_hh_l{layer}{rev}"])])
            for rev in suffix])
        inits.append(numpy_helper.from_array(np.ascontiguousarray(bias), f"{pre}_b"))
        nodes.append(helper.make_node(
            "GRU", [x, f"{pre}_w", f"{pre}_r", f"{pre}_b"], [f"{pre}_y"],
            hidden_size=HIDDEN, direction="bidirectional", linear_before_reset=1))
        flat = "flat" if layer == LAYERS - 1 else f"{pre}_flat"
        nodes.append(helper.make_node("Reshape", [f"{pre}_y", "head_shape"], [flat]))
        if layer != LAYERS - 1:
            inits.append(numpy_helper.from_array(np.asarray([-1, 1, HIDDEN * 2], np.int64), f"{pre}_seq_shape"))
            nodes.append(helper.make_node("Reshape", [flat, f"{pre}_seq_shape"], [f"{pre}_seq"]))
            x = f"{pre}_seq"
    for name, output in (("shape_head", "shape_logits"), ("pos_head", "pos_logits")):
        inits.append(numpy_helper.from_array(np.ascontiguousarray(sd[f"{name}.weight"].T), f"{name}_w"))
        inits.append(numpy_helper.from_array(np.ascontiguousarray(sd[f"{name}.bias"]), f"{name}_b"))
        nodes.append(helper.make_node("Gemm", ["flat", f"{name}_w", f"{name}_b"], [output]))
    graph = helper.make_graph(
        nodes, "staff-ctc-2",
        [helper.make_tensor_value_info("strip", TensorProto.FLOAT, [1, 1, IN_H, "width"])],
        [helper.make_tensor_value_info("shape_logits", TensorProto.FLOAT, ["time", N_SHAPE_CLASSES]),
         helper.make_tensor_value_info("pos_logits", TensorProto.FLOAT, ["time", N_POSITIONS])],
        inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    return model.SerializeToString()


def frame_count(width: int) -> int:
    """How many left-to-right steps the convolutions leave for a given picture width."""
    for _c, k, s, p in CONV:
        width = (width + 2 * p[1] - k[1]) // s[1] + 1
    return int(width)


def required_frames(shapes) -> int:
    """The fewest steps needed for these shapes: repeated shapes need a blank between them."""
    return len(shapes) + sum(1 for a, b in zip(shapes, shapes[1:]) if a == b)


def forced_positions(shape_logits, targets, input_lengths=None):
    """Find which output step most likely belongs to each known sign.

    The known shapes are arranged in order with a blank before, between and
    after them. The search walks through the picture from left to right. At each
    step it may stay where it is, move to the next entry, or skip a blank to a
    different shape. It keeps only the best path reaching each entry. Walking
    backwards at the end gives the single most likely alignment (the Viterbi path).

    Returns a (time, batch) array of positions. Blanks, signs without a staff
    position, and padding are IGNORE_POSITION. The search only chooses places
    for the position loss; gradients are not calculated through the search.
    """
    import math
    torch = _torch()
    with torch.no_grad():
        logp = shape_logits.detach().log_softmax(2)
        T, B, _c = logp.shape
        dev = logp.device
        if not B:
            return torch.full((T, B), IGNORE_POSITION, dtype=torch.long, device=dev)
        lengths = [T] * B if input_lengths is None else [min(T, int(n)) for n in input_lengths]
        S = 2 * max(len(sh) for sh, _pos in targets) + 1
        ext = torch.zeros((B, S), dtype=torch.long)
        pos = torch.full((B, S), IGNORE_POSITION, dtype=torch.long)
        valid = torch.zeros((B, S), dtype=torch.bool)
        for b, (shapes, positions) in enumerate(targets):
            n = len(shapes)
            valid[b, :2 * n + 1] = True
            if n:
                ext[b, 1:2 * n:2] = torch.tensor(list(shapes), dtype=torch.long)
                pos[b, 1:2 * n:2] = torch.tensor(list(positions), dtype=torch.long)
        ext, valid = ext.to(dev), valid.to(dev)
        emit = logp.gather(2, ext[None].expand(T, B, S)).masked_fill(~valid[None], float("-inf"))

        # Skipping a blank is allowed only into a different real shape, so two
        # identical neighbouring shapes remain separate signs.
        skip = torch.zeros((B, S), dtype=torch.bool, device=dev)
        skip[:, 2:] = (ext[:, 2:] != 0) & (ext[:, 2:] != ext[:, :-2])
        neg = torch.full((B, 1), float("-inf"), device=dev)
        score = torch.full((B, S), float("-inf"), device=dev)
        score[:, 0] = emit[0, :, 0]
        if S > 1:
            score[:, 1] = emit[0, :, 1]
        back = torch.zeros((T, B, S), dtype=torch.uint8, device=dev)

        # Keep each staff's scores at its own ending, ignoring added padding.
        final_rows = [score.clone() for _ in range(B)]
        ends: dict[int, list[int]] = {}
        for b, n in enumerate(lengths):
            ends.setdefault(n, []).append(b)
        for t in range(1, T):
            one = torch.cat([neg, score[:, :-1]], dim=1) if S > 1 else neg
            two = torch.cat([neg, neg, score[:, :-2]], dim=1) if S > 2 else torch.full_like(score, float("-inf"))
            two = two.masked_fill(~skip, float("-inf"))
            move = one > score
            best = torch.where(move, one, score)
            jump = two > best
            score = torch.where(jump, two, best) + emit[t]
            back[t] = torch.where(jump, 2, move.to(torch.uint8)).to(torch.uint8)
            for b in ends.get(t + 1, []):
                final_rows[b] = score[b].clone()

        final = torch.stack(final_rows).cpu().tolist()
        backward = back.cpu().tolist()
        positions = pos.tolist()
        aligned = [[IGNORE_POSITION] * B for _ in range(T)]
        for b, (shapes, _positions) in enumerate(targets):
            if not shapes or lengths[b] < required_frames(shapes):
                continue
            last = 2 * len(shapes)
            state = last if final[b][last] >= final[b][last - 1] else last - 1
            if not math.isfinite(final[b][state]):
                continue
            for t in range(lengths[b] - 1, -1, -1):
                aligned[t][b] = positions[b][state]
                if t:
                    state -= backward[t][b][state]
        return torch.tensor(aligned, dtype=torch.long, device=dev)


def training_loss(net, xs, targets):
    """Compute the loss shared by initial training and later adaptation.

    Each item of xs is one prepared staff picture. targets holds each
    staff's shapes and positions. Shorter pictures are extended with blank
    paper to form a batch, but their actual lengths are remembered.

    The shape loss (CTC) compares whole sequences without needing horizontal
    locations. The position loss uses the most likely alignment of those shapes
    and teaches only signs that occupy a staff position. Returns None when no
    staff in the batch is wide enough for its labels.
    """
    torch = _torch()
    import numpy as np
    kept_x, kept_t = [], []
    for x, target in zip(xs, targets):
        x = torch.from_numpy(np.ascontiguousarray(x)) if isinstance(x, np.ndarray) else torch.as_tensor(x)
        if target[0] and frame_count(int(x.shape[-1])) >= required_frames(target[0]):
            kept_x.append(x)
            kept_t.append(target)
    if not kept_x:
        return None
    w = max(int(x.shape[-1]) for x in kept_x)
    inp = torch.cat([torch.nn.functional.pad(x, (0, w - int(x.shape[-1]))) for x in kept_x], 0)
    shape_logits, pos_logits = net(inp)
    lengths = [frame_count(int(x.shape[-1])) for x in kept_x]
    flat = torch.tensor([v for sh, _p in kept_t for v in sh], dtype=torch.long, device=inp.device)
    ctc = torch.nn.functional.ctc_loss(
        shape_logits.log_softmax(2), flat,
        torch.tensor(lengths, dtype=torch.long),
        torch.tensor([len(sh) for sh, _p in kept_t], dtype=torch.long),
        blank=0, zero_infinity=True)
    positions = forced_positions(shape_logits, kept_t, lengths)
    chosen = positions != IGNORE_POSITION
    if bool(chosen.any()):
        return ctc + torch.nn.functional.cross_entropy(pos_logits[chosen], positions[chosen])
    return ctc
