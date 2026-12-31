"""Paired checks against both rules and each frozen model."""
from collections import Counter
import json
from pathlib import Path
from statistics import median
from compare import cases, read, rules

selected = json.loads(Path("selected.json").read_text())
rows = {}
for provider, prompt in selected.items():
    rows[provider] = {row["id"]: row for row in read(Path(f"test-{provider}-{prompt}.jsonl"))}
    times = sorted(row["seconds"] for row in rows[provider].values())
    print(provider, "median", median(times), "p95", times[int(.95*len(times))], "over 300ms", sum(t>.3 for t in times))
    usage = [row["usage"] for path in Path().glob(f"*-{provider}-*.jsonl") for row in read(path)]
    print("total tokens", sum(item.get("input_tokens",0) for item in usage), sum(item.get("output_tokens",0) for item in usage))
for i, name in enumerate(("commitment","priority","reaction")):
    hits = Counter()
    classes = Counter()
    pairs = Counter()
    changes = Counter()
    for key, state, target in cases("test"):
        stage = state["stage"]
        if not [stage=="final" and state["task"], stage!="partial", stage=="partial"][i]:
            continue
        answers = {"rule":rules(state)[i],"level_free":rules(dict(state,quiet=False))[i]}
        for provider in rows:
            answers[provider] = rows[provider][key]["answers"][i]
            if key.endswith("q") and answers[provider]!=rows[provider][key[:-1]]["answers"][i]:
                changes[provider]+=1
        truth = target[i]
        classes[truth]+=1
        for model, answer in answers.items():
            hits[model,truth] += answer==truth
            hits[model] += answer==truth
        pairs[answers["jev"]==truth, answers["luna"]==truth]+=1
    print(name, sum(classes.values()), pairs, changes)
    for model in answers:
        print(model, hits[model], " ".join(f"{label} {hits[model,label]}/{n}" for label,n in classes.items()))
