"""Checkout: turn a cart into a confirmed order and take the stock."""
from dataclasses import dataclass

from tinyshop import receipts
from tinyshop.inventory import Inventory


@dataclass
class Order:
    """A confirmed purchase."""

    items: dict
    total: float
    receipt: str


def checkout(cart, inventory: Inventory):
    """Reserve stock for every line, then return the confirmed Order."""
    if not cart.items:
        raise ValueError("cannot check out an empty cart")
    for sku, qty in cart.items.items():
        if qty > inventory.available(sku):
            inventory.reserve(sku, qty)  # raises OutOfStock with a useful message
    for sku, qty in cart.items.items():
        inventory.reserve(sku, qty)
    return Order(items=dict(cart.items), total=cart.total(), receipt=receipts.render(cart))
