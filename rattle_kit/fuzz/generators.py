"""Deterministic, boundary-biased input generation.

Every generator deliberately over-samples edges (min, max, 0, -1,
empty, NUL bytes, very long strings): hostile inputs live at the
boundaries, not in the middle of the range.
"""

import string

ALPHABETS = {
    "ascii": string.ascii_letters + string.digits,
    "alpha": string.ascii_letters,
    "digits": string.digits,
    "hex": "0123456789abcdef",
    "printable": string.printable.strip(),
    "text": string.ascii_letters + string.digits + " _-.,:;=/\n\t",
}

EDGE_PROBABILITY = 0.3


def _pick_edge(rng, edges):
    return rng.choice(edges) if edges and rng.random() < EDGE_PROBABILITY else None


def _length(rng, gen, default_max=32):
    lo = int(gen.get("min_len", 0))
    hi = int(gen.get("max_len", default_max))
    edge = _pick_edge(rng, [lo, hi, min(hi, lo + 1), max(lo, hi - 1)])
    return edge if edge is not None else rng.randint(lo, hi)


def generate_value(rng, gen):
    kind = gen["type"]
    if kind == "int":
        lo, hi = int(gen.get("min", -1000)), int(gen.get("max", 1000))
        edges = [v for v in (lo, hi, 0, -1, 1, lo + 1, hi - 1) if lo <= v <= hi]
        edge = _pick_edge(rng, edges)
        return edge if edge is not None else rng.randint(lo, hi)
    if kind == "float":
        lo, hi = float(gen.get("min", -1000.0)), float(gen.get("max", 1000.0))
        edges = [v for v in (lo, hi, 0.0, -0.0, 1.0, -1.0) if lo <= v <= hi]
        edge = _pick_edge(rng, edges)
        return edge if edge is not None else rng.uniform(lo, hi)
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "str":
        alphabet = ALPHABETS.get(gen.get("alphabet", "text"), gen.get("alphabet", "text"))
        n = _length(rng, gen)
        return "".join(rng.choice(alphabet) for _ in range(n))
    if kind == "bytes":
        n = _length(rng, gen, default_max=64)
        edge = _pick_edge(rng, [b"", b"\x00", b"\xff", b"\x00" * max(n, 1)])
        if edge is not None and len(edge) <= int(gen.get("max_len", 64)):
            return edge
        return rng.randbytes(n)
    if kind == "choice":
        return decode_value(rng.choice(gen["values"]))
    if kind == "list":
        n = _length(rng, gen, default_max=8)
        return [generate_value(rng, gen["of"]) for _ in range(n)]
    raise ValueError("unknown generator type %r" % kind)


def generate_args(rng, args_spec):
    return {arg["name"]: generate_value(rng, arg) for arg in args_spec}


def decode_value(value):
    """Decode JSON-friendly encodings: {"__bytes_hex__": "00ff"} -> b'\\x00\\xff'."""
    if isinstance(value, dict):
        if set(value) == {"__bytes_hex__"}:
            return bytes.fromhex(value["__bytes_hex__"])
        return {k: decode_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode_value(v) for v in value]
    return value


def encode_value(value):
    """Encode a value for JSON reports without losing bytes."""
    if isinstance(value, (bytes, bytearray)):
        return {"__bytes_hex__": bytes(value).hex(), "repr": repr(bytes(value))}
    if isinstance(value, dict):
        return {str(k): encode_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(v) for v in value]
    if isinstance(value, float) and value != value:  # NaN is not valid JSON
        return "NaN"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)
