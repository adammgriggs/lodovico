"""A small ONNX runner in plain NumPy, used when ONNX Runtime cannot be installed.

Why this exists: ONNX Runtime is the one library Lodovico depends on that has no ready-made
package for the newest Python releases for some weeks or months after each Python release.
Rather than make the whole install fail, Lodovico falls back to this runner, which gives the same
answers (to float rounding) a little more slowly.

It understands the symbol detector and the whole-staff reader: Conv (any stride, padding,
dilation, groups), Relu, Add, Sigmoid, Constant, Resize (nearest), Transpose, Reshape,
Squeeze, Gemm and GRU (forward or bidirectional). Any other operator is refused with a
plain message instead of being guessed at. The ONNX file is read with a tiny protobuf
reader here, so no protobuf or onnx package is needed. It never executes anything from
the model file: the file only names operators from the fixed table below.
"""
from __future__ import annotations

import struct

import numpy as np

MAX_NODES = 5_000
MAX_DEPTH = 4


class OnnxError(Exception):
    """The model file is not one this runner can read (damaged, or uses unsupported parts)."""


# ----------------------------------------------------------------- protobuf reading

def _varint(buf: memoryview, i: int) -> tuple[int, int]:
    shift = 0
    out = 0
    while True:
        if i >= len(buf) or shift > 63:
            raise OnnxError("truncated model data")
        b = buf[i]
        i += 1
        out |= (b & 0x7F) << shift
        if not b & 0x80:
            return out, i
        shift += 7


def _fields(buf: memoryview, depth: int = 0):
    """Yield (field_number, wire_type, value) for one message. Length-delimited values are
    memoryviews; varints are ints; fixed32/64 are raw bytes."""
    if depth > MAX_DEPTH:
        raise OnnxError("model data nested too deeply")
    i, n = 0, len(buf)
    while i < n:
        key, i = _varint(buf, i)
        fno, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(buf, i)
        elif wt == 2:
            ln, i = _varint(buf, i)
            if i + ln > n:
                raise OnnxError("truncated model data")
            v = buf[i:i + ln]
            i += ln
        elif wt == 5:
            v = bytes(buf[i:i + 4])
            i += 4
        elif wt == 1:
            v = bytes(buf[i:i + 8])
            i += 8
        else:
            raise OnnxError("unsupported data in model file")
        if i > n:
            raise OnnxError("truncated model data")
        yield fno, wt, v


def _packed_varints(v) -> list[int]:
    out, i = [], 0
    while i < len(v):
        x, i = _varint(v, i)
        out.append(x)
    return out


def _signed(x: int) -> int:
    return x - (1 << 64) if x >= 1 << 63 else x


_DTYPES = {1: np.float32, 6: np.int32, 7: np.int64, 11: np.float64}


def _tensor(buf: memoryview) -> tuple[str, np.ndarray]:
    dims: list[int] = []
    dtype = 1
    name = ""
    raw = None
    floats: list[float] = []
    ints: list[int] = []
    for f, wt, v in _fields(buf, 3):
        if f == 1:
            dims += _packed_varints(v) if wt == 2 else [v]
        elif f == 2:
            dtype = v
        elif f == 8:
            name = bytes(v).decode("utf-8", "replace")
        elif f == 9:
            raw = bytes(v)
        elif f == 4:
            floats += list(struct.unpack(f"<{len(v) // 4}f", bytes(v))) if wt == 2 else [struct.unpack("<f", v)[0]]
        elif f in (5, 7):
            ints += [_signed(x) for x in _packed_varints(v)] if wt == 2 else [_signed(v)]
    if dtype not in _DTYPES:
        raise OnnxError("unsupported number type in model")
    dt = _DTYPES[dtype]
    shape = tuple(int(d) for d in dims)
    if any(d < 0 or d > 1 << 28 for d in shape):
        raise OnnxError("bad tensor shape in model")
    if raw is not None:
        arr = np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder("<"))
    elif floats:
        arr = np.asarray(floats, dtype=dt)
    else:
        arr = np.asarray(ints, dtype=dt)
    try:
        return name, arr.astype(dt).reshape(shape)
    except ValueError:
        raise OnnxError("tensor size does not match its shape") from None


def _attr(buf: memoryview) -> tuple[str, object]:
    name, val = "", None
    ints: list[int] = []
    floats: list[float] = []
    for f, wt, v in _fields(buf, 3):
        if f == 1:
            name = bytes(v).decode("utf-8", "replace")
        elif f == 2:
            val = struct.unpack("<f", v)[0]
        elif f == 3:
            val = _signed(v)
        elif f == 4:
            val = bytes(v)
        elif f == 5:
            val = _tensor(v)[1]
        elif f == 8:
            ints += [_signed(x) for x in _packed_varints(v)] if wt == 2 else [_signed(v)]
        elif f == 7:
            floats += list(struct.unpack(f"<{len(v) // 4}f", bytes(v))) if wt == 2 else [struct.unpack("<f", v)[0]]
    if ints:
        val = ints
    elif floats:
        val = floats
    return name, val


class _Node:
    __slots__ = ("op", "inputs", "outputs", "attrs")

    def __init__(self, op, inputs, outputs, attrs):
        self.op, self.inputs, self.outputs, self.attrs = op, inputs, outputs, attrs


def _node(buf: memoryview) -> _Node:
    ins: list[str] = []
    outs: list[str] = []
    op = ""
    attrs: dict = {}
    for f, wt, v in _fields(buf, 2):
        if f == 1:
            ins.append(bytes(v).decode("utf-8", "replace"))
        elif f == 2:
            outs.append(bytes(v).decode("utf-8", "replace"))
        elif f == 4:
            op = bytes(v).decode("utf-8", "replace")
        elif f == 5:
            k, a = _attr(v)
            attrs[k] = a
    return _Node(op, ins, outs, attrs)


# ----------------------------------------------------------------- operators

def _conv(x, w, b, attrs):
    n, c, h, wd = x.shape
    m, cg, kh, kw = w.shape
    g = int(attrs.get("group", 1))
    sy, sx = attrs.get("strides", [1, 1])
    dy, dx = attrs.get("dilations", [1, 1])
    pads = attrs.get("pads", [0, 0, 0, 0])
    if n != 1 or g < 1 or c != cg * g or m % g or attrs.get("auto_pad", b"NOTSET") not in (b"NOTSET", b""):
        raise OnnxError("unsupported convolution in model")
    pt, pl, pb, pr = pads
    xp = np.pad(x[0], ((0, 0), (pt, pb), (pl, pr)))
    ho = (xp.shape[1] - dy * (kh - 1) - 1) // sy + 1
    wo = (xp.shape[2] - dx * (kw - 1) - 1) // sx + 1
    if ho < 1 or wo < 1:
        raise OnnxError("image strip too small for the model")
    mg = m // g
    out = np.zeros((g, mg, ho * wo), dtype=np.float32)
    wr = w.reshape(g, mg, cg, kh, kw)
    for ky in range(kh):
        for kx in range(kw):
            patch = xp[:, ky * dy: ky * dy + (ho - 1) * sy + 1: sy, kx * dx: kx * dx + (wo - 1) * sx + 1: sx]
            patch = patch.reshape(g, cg, ho * wo)
            out += np.matmul(wr[:, :, :, ky, kx], patch)
    out = out.reshape(1, m, ho, wo)
    if b is not None:
        out += b.reshape(1, m, 1, 1)
    return out


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -60, 60)))


def _transpose(x, attrs):
    perm = attrs.get("perm")
    if not perm:
        return np.transpose(x)
    return np.transpose(x, tuple(int(i) for i in perm))


def _reshape(x, shape):
    if shape is None:
        raise OnnxError("unsupported reshape in model")
    dims = [int(s) for s in np.asarray(shape).ravel()]
    if len(dims) > 6 or any(d < -1 or d > 1 << 24 for d in dims):
        raise OnnxError("unsupported reshape in model")
    return np.reshape(x, dims)


def _squeeze(x, axes):
    if axes is None:
        return np.squeeze(x)
    ax = tuple(int(a) for a in np.asarray(axes).ravel())
    return np.squeeze(x, axis=ax)


def _gemm(a, b, c, attrs):
    if a is None or b is None or a.ndim != 2 or b.ndim != 2:
        raise OnnxError("unsupported gemm in model")
    alpha = float(attrs.get("alpha", 1.0))
    beta = float(attrs.get("beta", 1.0))
    if int(attrs.get("transA", 0)):
        a = a.T
    if int(attrs.get("transB", 0)):
        b = b.T
    y = alpha * (a @ b)
    if c is not None:
        y = y + beta * c
    return y


def _gru(x, w, r, b, attrs):
    """ONNX GRU. ``linear_before_reset`` matches PyTorch when it is 1.

    Gates are ordered z, r, h, as the ONNX operator requires. Output Y is
    (time, directions, batch, hidden), in the original time order.
    """
    direction = attrs.get("direction", b"forward")
    if isinstance(direction, bytes):
        direction = direction.decode("ascii", "replace")
    if direction not in ("forward", "reverse", "bidirectional"):
        raise OnnxError("unsupported GRU in model")
    if x.ndim != 3 or w.ndim != 3 or r.ndim != 3:
        raise OnnxError("unsupported GRU in model")
    seq, batch, _inp = (int(v) for v in x.shape)
    hidden = int(attrs.get("hidden_size", w.shape[1] // 3))
    dirs = 2 if direction == "bidirectional" else 1
    if hidden < 1 or hidden > 512 or seq > 8192 or batch > 4 or w.shape[0] != dirs or r.shape[0] != dirs:
        raise OnnxError("unsupported GRU in model")
    if w.shape[1] != 3 * hidden or r.shape[1] != 3 * hidden or r.shape[2] != hidden:
        raise OnnxError("unsupported GRU in model")
    before = int(attrs.get("linear_before_reset", 0))
    acts = attrs.get("activations")
    if acts not in (None, b"", []):
        raise OnnxError("unsupported GRU in model")
    ys = []
    for d in range(dirs):
        reverse = direction == "reverse" or (direction == "bidirectional" and d == 1)
        xt = x[::-1] if reverse else x
        wd, rd = w[d], r[d]
        if b is None:
            wb = rb = np.zeros(3 * hidden, np.float32)
        else:
            bb = np.asarray(b[d], dtype=np.float32).ravel()
            if bb.size != 6 * hidden:
                raise OnnxError("unsupported GRU in model")
            wb, rb = bb[: 3 * hidden], bb[3 * hidden :]
        wz, wr, wh = wd[:hidden], wd[hidden : 2 * hidden], wd[2 * hidden :]
        rz, rr, rh = rd[:hidden], rd[hidden : 2 * hidden], rd[2 * hidden :]
        wbz, wbr, wbh = wb[:hidden], wb[hidden : 2 * hidden], wb[2 * hidden :]
        rbz, rbr, rbh = rb[:hidden], rb[hidden : 2 * hidden], rb[2 * hidden :]
        h = np.zeros((batch, hidden), np.float32)
        steps = []
        for t in range(seq):
            xt_t = xt[t]
            zt = _sigmoid(xt_t @ wz.T + wbz + h @ rz.T + rbz)
            rt = _sigmoid(xt_t @ wr.T + wbr + h @ rr.T + rbr)
            if before:
                ht = np.tanh(xt_t @ wh.T + wbh + rt * (h @ rh.T + rbh))
            else:
                ht = np.tanh(xt_t @ wh.T + (rt * h) @ rh.T + rbh + wbh)
            h = (1.0 - zt) * ht + zt * h
            steps.append(h.copy())
        if reverse:
            steps.reverse()
        ys.append(np.stack(steps, axis=0))
    return np.stack(ys, axis=1)


def _resize(x, scales, attrs):
    if attrs.get("mode", b"nearest") != b"nearest" or attrs.get("coordinate_transformation_mode", b"half_pixel") != b"asymmetric" \
            or attrs.get("nearest_mode", b"round_prefer_floor") != b"floor" or scales is None or len(scales) != 4:
        raise OnnxError("unsupported resize in model")
    out = x
    for axis, s in enumerate(scales):
        size = int(np.floor(x.shape[axis] * float(s)))
        if size < 1 or size > 1 << 16:
            raise OnnxError("unsupported resize in model")
        idx = np.minimum((np.arange(size) / float(s)).astype(np.int64), x.shape[axis] - 1)
        out = np.take(out, idx, axis=axis)
    return out


class NumpySession:
    """Same call shape as onnxruntime.InferenceSession for this model: run(None, {name: array})."""

    def __init__(self, data: bytes):
        buf = memoryview(data)
        graph = None
        for f, wt, v in _fields(buf):
            if f == 7 and wt == 2:
                graph = v
        if graph is None:
            raise OnnxError("no network found in model file")
        self.nodes: list[_Node] = []
        self.weights: dict[str, np.ndarray] = {}
        self.inputs: list[str] = []
        self.outputs: list[str] = []
        for f, wt, v in _fields(graph, 1):
            if f == 1:
                self.nodes.append(_node(v))
                if len(self.nodes) > MAX_NODES:
                    raise OnnxError("model too large")
            elif f == 5:
                k, t = _tensor(v)
                self.weights[k] = t
            elif f in (11, 12):
                for f2, _, v2 in _fields(v, 2):
                    if f2 == 1:
                        (self.inputs if f == 11 else self.outputs).append(bytes(v2).decode("utf-8", "replace"))
        self.inputs = [i for i in self.inputs if i not in self.weights]
        if len(self.inputs) != 1 or not self.outputs:
            raise OnnxError("unexpected network inputs")
        known = {"Conv", "Relu", "Add", "Sigmoid", "Constant", "Resize",
                 "Transpose", "Reshape", "Squeeze", "Gemm", "GRU"}
        bad = sorted({n.op for n in self.nodes} - known)
        if bad:
            raise OnnxError("unsupported operator in model: " + ", ".join(bad)[:80])

    def run(self, names, feeds):
        if not isinstance(feeds, dict) or set(feeds) != set(self.inputs):
            raise OnnxError("wrong input name")
        x = np.asarray(feeds[self.inputs[0]], dtype=np.float32)
        if x.ndim != 4:
            raise OnnxError("input must have 4 dimensions")
        env: dict[str, np.ndarray] = dict(self.weights)
        env[self.inputs[0]] = x

        def get(name):
            return env[name] if name else None
        try:
            for nd in self.nodes:
                op = nd.op
                ins = [get(n) if n else None for n in nd.inputs]
                if op == "Constant":
                    r = nd.attrs["value"]
                elif op == "Conv":
                    r = _conv(ins[0], ins[1], ins[2] if len(ins) > 2 else None, nd.attrs)
                elif op == "Relu":
                    r = np.maximum(ins[0], 0)
                elif op == "Add":
                    r = ins[0] + ins[1]
                elif op == "Sigmoid":
                    r = _sigmoid(ins[0])
                elif op == "Transpose":
                    r = _transpose(ins[0], nd.attrs)
                elif op == "Reshape":
                    r = _reshape(ins[0], ins[1] if len(ins) > 1 else nd.attrs.get("shape"))
                elif op == "Squeeze":
                    r = _squeeze(ins[0], ins[1] if len(ins) > 1 else nd.attrs.get("axes"))
                elif op == "Gemm":
                    r = _gemm(ins[0], ins[1], ins[2] if len(ins) > 2 else None, nd.attrs)
                elif op == "GRU":
                    r = _gru(ins[0], ins[1], ins[2], ins[3] if len(ins) > 3 else None, nd.attrs)
                else:  # Resize
                    sc = ins[2] if len(ins) > 2 else None
                    r = _resize(ins[0], sc, nd.attrs)
                env[nd.outputs[0]] = r if op == "Constant" else np.asarray(r, dtype=np.float32)
        except KeyError:
            raise OnnxError("model refers to something it does not contain") from None
        except (ValueError, IndexError, TypeError):
            raise OnnxError("the input does not fit the model") from None
        out = []
        for o in self.outputs:
            if o not in env:
                raise OnnxError("model output missing")
            out.append(env[o])
        return out
