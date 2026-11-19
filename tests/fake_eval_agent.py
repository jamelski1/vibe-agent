"""Stand-in external agent for the evaluation test: changes nothing, reports its token usage."""
import json
import os
import sys

prompt = sys.stdin.read()
with open(os.environ["VIBE_EVAL_USAGE"], "w", encoding="utf-8") as f:
    json.dump({"context_tokens": 1000 + (500 if ".vibe/AGENTS.md" in prompt else 0)}, f)
