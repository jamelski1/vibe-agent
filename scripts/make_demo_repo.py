"""Create a small git repository to try vibe on: `python scripts/make_demo_repo.py <new folder>`.

It is the tinyshop evaluation fixture plus a few later commits that give the map something to
show: a module without a docstring, a private helper, one function copied under new names, and a
lightly edited copy of it. No map is generated; that is left for you to do.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vibeagent import evalkit  # noqa: E402

FIXTURE = ROOT / "evals" / "tinyshop"

EXTRA = {
    "README.md": """# tinyshop

A small in-memory shop: a catalog, a cart, checkout against stock, and plain-text receipts.

    python -m tinyshop.cli mug=2 pen=5 --discount 10
    python -m unittest discover -s tests -t . -q

This repository exists to try Vibe Agent on. Things to try after generating the map:

1. Change a signature, for example give `tax_on` in `tinyshop/pricing.py` a second argument,
   then re-check: the map should report the interface change and who uses that function.
2. Add a new module that imports `tinyshop.pricing`, then update: it should appear under
   "Used by" for pricing.
3. Copy a function into another file under a new name, then update: it should be reported as
   a new duplicate.
4. Search the functions for "discount", "stock" or "receipt".
""",
    "tinyshop/coupons.py": '''"""Coupon codes: named discounts a customer can apply to a cart."""
from tinyshop.pricing import apply_discount

COUPONS = {"WELCOME10": 10, "SPRING25": 25}


class UnknownCoupon(KeyError):
    """Raised when a coupon code is not recognised."""


def _normalise(code):
    return code.strip().upper()


def discount_for(code):
    """Percentage discount granted by a coupon code."""
    try:
        return COUPONS[_normalise(code)]
    except KeyError:
        raise UnknownCoupon(code) from None


def redeem(code, amount):
    """Apply a coupon to an amount and return what is left to pay."""
    return apply_discount(amount, discount_for(code))
''',
    "tests/test_coupons.py": '''import unittest

from tinyshop.coupons import UnknownCoupon, redeem


class CouponsTest(unittest.TestCase):
    def test_redeem(self):
        self.assertEqual(redeem(" welcome10 ", 200), 180)

    def test_unknown(self):
        with self.assertRaises(UnknownCoupon):
            redeem("NOPE", 10)


if __name__ == "__main__":
    unittest.main()
''',
    # deliberately has no module docstring
    "tinyshop/reports.py": '''from tinyshop.orders import Order


def summarise(orders, minimum):
    """Total value and number of the orders at or above a minimum total."""
    total = 0
    count = 0
    for order in orders:
        if order.total >= minimum:
            total += order.total
            count += 1
    return {"total": round(total, 2), "count": count}


def best_order(orders: list[Order]):
    """The order with the highest total, or None if there are no orders."""
    return max(orders, key=lambda order: order.total, default=None)
''',
    "tinyshop/analytics.py": '''"""Sales analytics for the weekly dashboard."""


def big_spenders(purchases, threshold):
    """Total and count of purchases at or above a threshold."""
    acc = 0
    n = 0
    for purchase in purchases:
        if purchase.total >= threshold:
            acc += purchase.total
            n += 1
    return {"total": round(acc, 2), "count": n}


def big_spenders_precise(purchases, threshold):
    """Like big_spenders, with the total kept to three decimal places."""
    acc = 0
    n = 0
    for purchase in purchases:
        if purchase.total >= threshold:
            acc += purchase.total
            n += 1
    return {"total": round(acc, 3), "count": n}


def average_order(purchases):
    """Mean order value, or 0 when there are none."""
    if not purchases:
        return 0
    return round(sum(p.total for p in purchases) / len(purchases), 2)
''',
}

LATER = [
    {"date": "2026-02-02T10:00:00", "message": "Add checkout, receipts and CLI",
     "body": "Checkout verifies every line is in stock before reserving any, so a failed order leaves inventory untouched.",
     "paths": ["tinyshop/orders.py", "tinyshop/receipts.py", "tinyshop/cli.py", "tests/test_orders.py"]},
    {"date": "2026-03-10T10:00:00", "message": "Add coupon codes",
     "body": "Marketing wants named discounts; codes are matched case-insensitively because customers type them by hand.",
     "paths": ["tinyshop/coupons.py", "tests/test_coupons.py"]},
    {"date": "2026-04-21T10:00:00", "message": "Add order reports",
     "body": "Finance asked for a count and total of orders above a threshold for the monthly review.",
     "paths": ["tinyshop/reports.py"]},
    {"date": "2026-05-06T10:00:00", "message": "Add analytics for the weekly dashboard",
     "body": "Written separately from reports by the dashboard team, which is why the threshold logic appears twice.",
     "paths": ["tinyshop/analytics.py"]},
    {"date": "2026-05-07T10:00:00", "message": "Add README", "paths": ["README.md"]},
]


def make(dest: Path) -> Path:
    dest = Path(dest).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest} already exists and is not empty; choose a new folder.")
    task = json.loads((FIXTURE / "task.json").read_text(encoding="utf-8"))
    task["history"] = task["history"][:2] + LATER
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "repo"
        shutil.copytree(FIXTURE / "repo", stage, ignore=shutil.ignore_patterns("__pycache__"))
        for rel, text in EXTRA.items():
            with open(stage / rel, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        evalkit.build_workspace(Path(tmp), task, dest)
    return dest


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.strip().splitlines()[0])
    print(f"created {make(Path(sys.argv[1]))}")
