"""Task domains. Each module defines what a harness looks like and how it is scored.

A domain module provides:
  METHODS        set of method names `class Harness` must define
  SUPPORT_SPLIT  name of the split handed to the harness (training stream / corpus)
  mock_backend(support, evalrows) -> offline test double with .complete(prompt, system, max_tokens)
  build(Harness, llm, support)    -> harness instance (model calls here count as the update phase)
  answer(harness, row)            -> str prediction for one evaluation row
  grade(pred, row, support)       -> dict with at least {"correct": bool}; merged into the result line
  summarize(results)              -> dict of extra aggregate scores

The matching <name>.md is spliced into the proposer's SKILL.md; seeds live in seeds/<name>/.
"""
import importlib

NAMES = ["textclf", "rag"]


def load(name: str):
    if name not in NAMES:
        raise SystemExit(f"unknown domain {name!r}; choose from {NAMES}")
    return importlib.import_module(f"{__name__}.{name}")
