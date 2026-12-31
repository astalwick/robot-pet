"""Freeze one complete development winner per provider before any held-out requests."""
import json
from pathlib import Path
from compare import cases, read

selected = {}
for provider in ("jev","luna"):
    scores = {}
    for prompt in ("SHORT","CONTEXT","REVISED"):
        rows = read(Path(f"dev-{provider}-{prompt}.jsonl"))
        totals = [0,0,0]
        hits = [0,0,0]
        for (key, state, target), row in zip(cases("dev"), rows, strict=True):
            assert key == row["id"]
            stage = state["stage"]
            for i, relevant in enumerate([stage=="final" and state["task"], stage!="partial", stage=="partial"]):
                if relevant:
                    totals[i] += 1
                    hits[i] += row["answers"][i] == target[i]
        scores[prompt] = sum(hit / n for hit,n in zip(hits, totals))/3
    print(provider, scores)
    selected[provider] = max(scores, key=scores.get)
with open("selected.json","x") as out:
    print(json.dumps(selected), file=out)
