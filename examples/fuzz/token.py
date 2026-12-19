"""Token expiry: the boundary second is where bugs live."""


def is_expired(now, expires_at):
    """True when ``now`` has reached ``expires_at`` (boundary counts)."""
    return now >= expires_at
