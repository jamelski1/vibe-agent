"""Decides whether the tax-rate task succeeded. Run with the workspace as the current directory."""
import sys

sys.path.insert(0, ".")
from tinyshop import pricing
from tinyshop.cart import Cart
from tinyshop.receipts import render

assert pricing.total_with_tax(100, 0.2) == 120.00
assert pricing.tax_on(50, 0.1) == 5.00
for fn in (pricing.tax_on, pricing.total_with_tax):
    try:
        fn(100)
    except TypeError:
        pass
    else:
        raise AssertionError(f"{fn.__name__} still works without a rate")
assert not hasattr(pricing, "TAX_RATE"), "module-level TAX_RATE still exists"

default = Cart()
default.add("mug", 2)
assert default.total() == 18.36, "default behaviour (8%) changed"

regional = Cart(tax_rate=0.2)
regional.add("mug", 2)
assert regional.total() == 20.40
assert "$20.40" in render(regional) and "$3.40" in render(regional), "receipt ignores the cart's rate"
print("acceptance: ok")
