"""Generate data/toy_ops.jsonl: problems about invented arithmetic operations.

The operation names are made up, so a model cannot answer without seeing worked
examples of the same operation from the corpus. Some problems nest two operations
and need examples of both. Synthetic and small — use it to exercise the pipeline,
not to draw conclusions.
"""
import json
import random
from pathlib import Path

OPS = {
    "zarn":   (lambda a, b: a * b + a,        "multiply {a} by {b} to get {p}, then add {a}"),
    "blen":   (lambda a, b: a * a - b,        "square {a} to get {p}, then subtract {b}"),
    "quist":  (lambda a, b: 3 * a - 2 * b,    "triple {a} to get {p}, then subtract twice {b}"),
    "morv":   (lambda a, b: (a + b) * 2 + 1,  "add {a} and {b} to get {p}, double it, then add 1"),
    "telk":   (lambda a, b: a * b - a - b,    "multiply {a} by {b} to get {p}, then subtract both {a} and {b}"),
    "drume":  (lambda a, b: max(a, b) * 2 + min(a, b), "double the larger of {a} and {b} to get {p}, then add the smaller"),
    "feth":   (lambda a, b: (a * b) % 7,      "multiply {a} by {b} to get {p}, then take the remainder mod 7"),
    "oskar":  (lambda a, b: a * 10 + b * b,   "multiply {a} by 10 to get {p}, then add the square of {b}"),
    "plim":   (lambda a, b: abs(a - b) * 5,   "take the gap between {a} and {b}, which is {p}, and multiply by 5"),
    "wend":   (lambda a, b: a + b + a * b,    "add {a} and {b} to get {p}, then add their product"),
}
FIRST = {"zarn": lambda a, b: a * b, "blen": lambda a, b: a * a, "quist": lambda a, b: 3 * a,
         "morv": lambda a, b: a + b, "telk": lambda a, b: a * b, "drume": lambda a, b: max(a, b) * 2,
         "feth": lambda a, b: a * b, "oskar": lambda a, b: a * 10, "plim": lambda a, b: abs(a - b),
         "wend": lambda a, b: a + b}
SINGLE = ["Compute {op}({a}, {b}).", "In the Veldt number system, what is {op}({a}, {b})?",
          "A ledger entry reads {op}({a}, {b}). What value does it record?",
          "Evaluate the Veldt operation {op}({a}, {b}) and give the result.",
          "What number do you get from {op}({a}, {b})?"]
NESTED = ["Compute {o}({i}({a}, {b}), {c}).", "In the Veldt number system, what is {o}({i}({a}, {b}), {c})?",
          "Evaluate {o}({i}({a}, {b}), {c}) and give the result."]
N_CORPUS, N_SINGLE, N_NESTED = 12, 3, 12  # per op, per op per split, per split


def main():
    rng = random.Random(11)
    rows, seen = [], set()

    def single(op, split):
        while True:
            a, b = rng.randint(2, 12), rng.randint(2, 12)
            text = rng.choice(SINGLE).format(op=op, a=a, b=b)
            if (op, a, b) not in seen and text not in seen:
                seen.update({(op, a, b), text})
                break
        f, how = OPS[op]
        row = {"problem": text, "answer": str(f(a, b)), "split": split, "topic": op}
        if split == "corpus":
            row["solution"] = f"To evaluate {op}({a}, {b}): " + how.format(a=a, b=b, p=FIRST[op](a, b)) + f". The result is {f(a, b)}."
        return row

    for op in OPS:
        rows += [single(op, "corpus") for _ in range(N_CORPUS)]
        for split in ("search", "test"):
            rows += [single(op, split) for _ in range(N_SINGLE)]
    for split in ("search", "test"):
        for _ in range(N_NESTED):
            while True:
                o, i = rng.sample(sorted(OPS), 2)
                a, b, c = rng.randint(2, 6), rng.randint(2, 6), rng.randint(2, 9)
                text = rng.choice(NESTED).format(o=o, i=i, a=a, b=b, c=c)
                inner = OPS[i][0](a, b)
                if text not in seen and inner > 0:
                    seen.add(text)
                    break
            rows.append({"problem": text, "answer": str(OPS[o][0](inner, c)), "split": split, "topic": f"{o}+{i}"})
    rng.shuffle(rows)
    out = Path(__file__).resolve().parent.parent / "data" / "toy_ops.jsonl"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for n, r in enumerate(rows):
            f.write(json.dumps({"id": f"p{n:04d}", **r}) + "\n")
    print(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()
