"""Receipts: the plain-text summary a customer gets after checkout."""
from tinyshop import catalog
from tinyshop.pricing import format_money, line_total, tax_on, total_with_tax


def render(cart):
    """Return a multi-line receipt for a cart."""
    lines = []
    for sku, qty in sorted(cart.items.items()):
        product = catalog.get_product(sku)
        lines.append(f"{qty} x {product['name']:<16}{format_money(line_total(product['price'], qty)):>10}")
    subtotal = cart.subtotal()
    lines.append(f"{'Subtotal':<20}{format_money(subtotal):>10}")
    lines.append(f"{'Tax':<20}{format_money(tax_on(subtotal)):>10}")
    lines.append(f"{'Total':<20}{format_money(total_with_tax(subtotal)):>10}")
    return "\n".join(lines)
