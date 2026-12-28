"""Encode numeric PostgreSQL sequence values as short URL path segments."""

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def encode_base62(value: int) -> str:
    """Convert an integer to Base62 without truncating its most significant digits."""
    if value < 0:
        raise ValueError("short code identifiers must be nonnegative")
    chars = []
    while value:
        # Repeated division yields digits from right to left.
        value, digit = divmod(value, len(ALPHABET))
        chars.append(ALPHABET[digit])
    return "".join(reversed(chars)) or ALPHABET[0]
