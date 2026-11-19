"""Shopping cart: the items a customer intends to buy and what they cost."""
from tinyshop import catalog, pricing


class Cart:
    """Quantities by SKU, with an optional percentage discount."""

    def __init__(self, discount_percent=0):
        self.items = {}
        self.discount_percent = discount_percent

    def add(self, sku, quantity=1):
        """Add units of a SKU; the SKU must exist in the catalog."""
        catalog.get_product(sku)
        if quantity < 1:
            raise ValueError("quantity must be at least 1")
        self.items[sku] = self.items.get(sku, 0) + quantity

    def remove(self, sku):
        """Drop a SKU from the cart."""
        self.items.pop(sku, None)

    def subtotal(self):
        """Sum of line totals after discount, before tax."""
        gross = sum(pricing.line_total(catalog.unit_price(sku), qty) for sku, qty in self.items.items())
        return pricing.apply_discount(gross, self.discount_percent)

    def total(self):
        """Amount payable including tax."""
        return pricing.total_with_tax(self.subtotal())
