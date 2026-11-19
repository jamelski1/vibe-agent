"""Generate data/toy_tickets.jsonl: synthetic support tickets routed to opaque queue codes.

The queue codes carry no meaning on their own, so a harness can only do well by
learning the routing rules from the training stream. Synthetic and small — use it
to exercise the pipeline, not to draw conclusions.
"""
import json
import random
from pathlib import Path

QUEUES = {
    "QX-104": ["I was charged twice for the same order", "there is a duplicate charge on my card",
               "my card shows two identical payments", "you billed me double this month"],
    "QX-117": ["I want a refund for an item under $50", "please refund my small $20 purchase",
               "can I get my $35 back for the phone case", "refund the $12 cable I returned"],
    "QX-203": ["I need a refund for my $900 laptop", "please refund the $1,400 television",
               "I returned a $650 camera and want my money back", "refund request for a $2,000 sofa"],
    "QX-218": ["my package never arrived", "tracking says delivered but nothing is here",
               "the parcel has been stuck in transit for two weeks", "my order is lost in the mail"],
    "QX-306": ["the box arrived crushed and the item is broken", "my order came with a cracked screen",
               "the package was soaked and the contents are ruined", "the item arrived damaged in shipping"],
    "QX-311": ["I received the wrong item", "you sent me a blue one but I ordered red",
               "the box contained someone else's order", "this is not the size I ordered"],
    "QX-420": ["I cannot log in to my account", "the password reset email never comes",
               "my account is locked after too many attempts", "two-factor codes are not being accepted"],
    "QX-433": ["someone else is using my account", "there are orders on my account I did not place",
               "I got a login alert from another country", "my account email was changed without me"],
    "QX-509": ["please cancel my subscription", "I want to stop my monthly plan",
               "how do I turn off auto-renewal", "end my membership before the next billing date"],
    "QX-512": ["I want to upgrade my plan", "can I switch to the annual tier",
               "how do I add more seats to my subscription", "move me to the premium membership"],
    "QX-615": ["the app crashes when I open it", "the checkout page will not load",
               "I get an error code when uploading a photo", "the website freezes on the cart screen"],
    "QX-622": ["do you ship to Canada", "what are your store hours on holidays",
               "is this product compatible with older models", "do you offer gift wrapping"],
}
OPENERS = ["Hi,", "Hello team,", "Hey,", "Good morning,", "Urgent:", "Quick question:", "Hi there,",
           "To whom it may concern,", "Following up:", ""]
CLOSERS = ["Thanks.", "Please help.", "Order #{n}.", "This is the second time I am writing.",
           "I have been a customer for years.", "Let me know what you need from me.", "Regards, {name}", ""]
NAMES = ["Sam", "Priya", "Lena", "Omar", "Tess", "Diego", "Mina", "Jo"]
PER_SPLIT = {"train": 10, "search": 5, "test": 5}


def main():
    rng = random.Random(7)
    rows, seen = [], set()
    for label, issues in QUEUES.items():
        texts = []
        while len(texts) < sum(PER_SPLIT.values()):
            t = " ".join(x for x in (
                rng.choice(OPENERS), rng.choice(issues) + ".",
                rng.choice(CLOSERS).format(n=rng.randint(10000, 99999), name=rng.choice(NAMES)),
            ) if x)
            if t not in seen:
                seen.add(t)
                texts.append(t)
        i = 0
        for split, n in PER_SPLIT.items():
            for _ in range(n):
                rows.append({"text": texts[i], "label": label, "split": split})
                i += 1
    rng.shuffle(rows)
    for i, r in enumerate(rows):
        r["id"] = f"ex{i:04d}"
    out = Path(__file__).resolve().parent.parent / "data" / "toy_tickets.jsonl"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({k: r[k] for k in ("id", "text", "label", "split")}) + "\n")
    print(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()
