"""Command line: `python -m tinyshop.cli mug=2 pen=5 [--discount 10]` prints a receipt."""
import argparse

from tinyshop.cart import Cart
from tinyshop.inventory import Inventory
from tinyshop.orders import checkout

DEFAULT_STOCK = {"mug": 20, "tee": 20, "cap": 20, "pen": 200}


def main(argv=None):
    """Parse `sku=quantity` arguments, check out, and print the receipt."""
    parser = argparse.ArgumentParser(prog="tinyshop")
    parser.add_argument("lines", nargs="+", help="items as sku=quantity")
    parser.add_argument("--discount", type=float, default=0, help="percentage discount")
    args = parser.parse_args(argv)
    cart = Cart(discount_percent=args.discount)
    for line in args.lines:
        sku, _, qty = line.partition("=")
        cart.add(sku, int(qty or 1))
    order = checkout(cart, Inventory(DEFAULT_STOCK))
    print(order.receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
