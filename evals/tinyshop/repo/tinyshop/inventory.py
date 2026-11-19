"""Stock levels: how many units of each SKU are on hand."""


class OutOfStock(Exception):
    """Raised when an order asks for more units than are on hand."""


class Inventory:
    """Mutable stock counts keyed by SKU."""

    def __init__(self, stock=None):
        self._stock = dict(stock or {})

    def available(self, sku):
        """Units on hand for a SKU."""
        return self._stock.get(sku, 0)

    def reserve(self, sku, quantity):
        """Take units out of stock, or raise OutOfStock."""
        if quantity > self.available(sku):
            raise OutOfStock(f"{sku}: wanted {quantity}, have {self.available(sku)}")
        self._stock[sku] = self.available(sku) - quantity

    def restock(self, sku, quantity):
        """Add units to stock."""
        self._stock[sku] = self.available(sku) + quantity
