"""A header parser that must never crash on hostile bytes.

Contract: for any bytes at all, either return a dict of str -> str
or raise ValueError. No other exception, ever.
"""

import re

_KEY = re.compile(r"^[A-Za-z0-9_]+$")


def parse_header(data):
    try:
        text = data.decode("ascii")
    except (UnicodeDecodeError, AttributeError) as exc:
        raise ValueError("header is not ASCII") from exc
    result = {}
    for line in text.splitlines():
        if not line:
            continue
        key, sep, value = line.partition("=")
        if not sep or not _KEY.match(key):
            raise ValueError("malformed header line: %r" % line)
        result[key] = value
    return result
