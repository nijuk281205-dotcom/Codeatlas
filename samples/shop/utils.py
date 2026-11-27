"""Small helpers shared across the project."""


def money(x):
    return f"Rs {x:,.2f}"


def validate_sku(sku):
    if not sku or not sku.isalnum():
        raise ValueError("bad sku")
    return sku.upper()


def unused_helper():
    return 42
