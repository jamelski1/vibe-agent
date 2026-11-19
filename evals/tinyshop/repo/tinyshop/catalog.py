"""Product catalog: the set of things the shop sells and their unit prices."""

PRODUCTS = {
    "mug": {"name": "Coffee mug", "price": 8.50},
    "tee": {"name": "T-shirt", "price": 15.00},
    "cap": {"name": "Baseball cap", "price": 12.25},
    "pen": {"name": "Ballpoint pen", "price": 1.20},
}


class UnknownProduct(KeyError):
    """Raised when a SKU is not in the catalog."""


def get_product(sku):
    """Return the catalog entry for a SKU."""
    try:
        return PRODUCTS[sku]
    except KeyError:
        raise UnknownProduct(sku) from None


def unit_price(sku):
    """Return the unit price of a SKU."""
    return get_product(sku)["price"]
