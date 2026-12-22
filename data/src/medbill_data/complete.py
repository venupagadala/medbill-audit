"""Read values that the contract leaves optional but a complete sample always has."""


def known[T](value: T | None) -> T:
    """A value that extraction may not read, but that must be present in a sample document."""
    if value is None:
        raise ValueError("A sample document is missing a value")
    return value
