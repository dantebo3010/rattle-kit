"""Money transfer with a contract: conservation, no creation, no overdraft."""


def transfer(balance, amount):
    """Return the new balance after moving ``amount`` out of ``balance``.

    Requires: balance >= 0
    Ensures: result + amount == balance, 0 <= result <= balance,
             or ValueError for a non-positive or uncovered amount.
    """
    if amount <= 0:
        raise ValueError("amount must be positive")
    if amount > balance:
        raise ValueError("insufficient funds")
    return balance - amount
