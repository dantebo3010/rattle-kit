"""Deliberately buggy fixtures. rattle-fuzz must catch every one."""


def transfer_buggy(balance, amount):
    # No validation: overdrafts go negative, negative amounts create money.
    return balance - amount


def is_expired_buggy(now, expires_at):
    # Boundary bug: a token is still accepted during its expiry second.
    return now > expires_at


def parse_header_buggy(data):
    # Crashes with IndexError / UnicodeDecodeError on hostile bytes
    # instead of raising ValueError.
    text = data.decode("ascii")
    result = {}
    for line in text.splitlines():
        key, value = line.split("=")[0], line.split("=")[1]
        result[key] = value
    return result
