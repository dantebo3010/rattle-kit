"""Runtime requires/ensures contracts.

Inspired by the contract style of Anthropic's Rattle, but for Python
today: these are runtime checks, not proofs. They catch violations on
the inputs that actually run; they say nothing about inputs that do not.
"""

from __future__ import annotations

import functools
import os


class ContractViolation(Exception):
    """Raised when a requires or ensures clause fails."""

    def __init__(self, function: str, clause: str, message: str | None = None):
        self.function = function
        self.clause = clause
        detail = f": {message}" if message else ""
        super().__init__(f"{function}: {clause} contract violated{detail}")


def _disabled() -> bool:
    return os.environ.get("RATTLE_ENSURES_OFF", "").strip().lower() in {"1", "true", "yes"}


def _check(clause: str, func, predicate, message, call_args) -> None:
    try:
        ok = predicate(*call_args)
    except ContractViolation:
        raise
    except Exception as exc:  # a broken clause is a violation, not a pass
        raise ContractViolation(
            func.__qualname__, clause, f"clause raised {type(exc).__name__}: {exc}"
        ) from exc
    if not ok:
        raise ContractViolation(func.__qualname__, clause, message)


def requires(predicate, message: str | None = None):
    """Precondition. The predicate receives the function's own arguments.

    @requires(lambda balance, amount: 0 < amount <= balance)
    def transfer(balance, amount): ...

    Requires: predicate accepts the function arguments in parameter order
    Ensures: a false predicate raises ContractViolation naming this clause
    """

    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if not _disabled():
                _check("requires", func, predicate, message, _bind(func, args, kwargs))
            return func(*args, **kwargs)

        wrapper.__ensures_contract__ = True
        return wrapper

    return decorate


def ensures(predicate, message: str | None = None):
    """Postcondition. The predicate receives (result, *function arguments).

    @ensures(lambda result, balance, amount: result == balance - amount)
    def transfer(balance, amount): ...

    Requires: predicate accepts (result, *function arguments)
    Ensures: a false predicate raises ContractViolation naming this clause
    """

    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            result = func(*args, **kwargs)
            if not _disabled():
                _check(
                    "ensures",
                    func,
                    predicate,
                    message,
                    (result, *_bind(func, args, kwargs)),
                )
            return result

        wrapper.__ensures_contract__ = True
        return wrapper

    return decorate


def _bind(func, args, kwargs):
    """Positional values for the predicate, in parameter order.

    Falls back to the raw call arguments if the signature cannot be bound
    (the function itself will raise the real TypeError when called).
    """
    if not kwargs:
        return args
    try:
        import inspect

        bound = inspect.signature(func).bind_partial(*args, **kwargs)
        bound.apply_defaults()
        return tuple(bound.arguments.values())
    except (TypeError, ValueError):
        return args
