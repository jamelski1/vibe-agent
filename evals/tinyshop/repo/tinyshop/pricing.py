"""Money arithmetic: line totals, discounts, tax and formatting."""

TAX_RATE = 0.08


def line_total(price, quantity):
    """Price of `quantity` units, rounded to cents."""
    return round(price * quantity, 2)


def apply_discount(amount, percent):
    """Reduce an amount by a percentage between 0 and 100."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(amount * (1 - percent / 100), 2)


def tax_on(subtotal):
    """Sales tax due on a subtotal."""
    return round(subtotal * TAX_RATE, 2)


def total_with_tax(subtotal):
    """Subtotal plus sales tax."""
    return round(subtotal + tax_on(subtotal), 2)


def format_money(amount):
    """Render an amount as dollars and cents."""
    return f"${amount:,.2f}"
