"""Run from this directory. One JSONL row per observation, resume by id."""
import argparse
import asyncio
import json
import os
import re
import time
from pathlib import Path
from statistics import median

import httpx
from openai import AsyncOpenAI, APIError
import prompts


def cases(split):
    for number, row in enumerate(Path(split + ".txt").read_text().splitlines(), 1):
        if row.startswith("#"):
            continue
        task, speaking, stage, words, target = row.split("|")
        for quiet in ([None] if stage == "body" else [False, True]):
            state = dict(task=None if task == "-" else task, speaking=speaking == "1", stage=stage, newest=words, quiet=quiet)
            yield str(number) + ("q" if quiet else ""), state, target.split()


def rules(state):
    words = state["newest"].lower()
    if state["stage"] == "body":
        urgent = "battery" not in words or int(words.split()[-2]) <= 10
        return ["same", "body" if urgent else "background", "still"]
    if re.match(r"(mm|uh huh|right,|honey,|mom,|dad,|grandma,|\w+, )", words) and "bloop" not in words:
        return ["same", "background", "still"]
    if state["quiet"] and "bloop" not in words:
        return ["same", "background", "still"]
    change = "same"
    if state["task"]:
        if re.search("report|tell me|mention|highlights|result", words):
            change = "report"
        elif re.search("instead|forget|cancel|stop|wait|also|check|go to", words):
            change = "revise"
    if state["stage"] == "partial" and "bloop" not in words:
        return [change, "unclear", "wait"]
    return [change, "person", "glance"]


async def classify(client, provider, questions, state):
    if provider == "jev":
        response = await client.post("https://api.typesafe.ai/v1/systemone",
            headers={"Authorization": "Bearer " + os.environ["JEV_API_KEY"]},
            json={"model": "jev-1.16.0", "state": state, "questions": questions})
        response.raise_for_status()
        data = response.json()
        return [data["answers"][key]["choice"] for key in questions], data["usage"]
    response = await client.responses.create(model="gpt-6-luna", reasoning={"effort": "low"}, store=False,
        instructions="Return a JSON object mapping each question name to one choice key. " + json.dumps(questions),
        text={"format": {"type": "json_object"}}, input="JSON state: " + json.dumps(state))
    data = json.loads(response.output_text)
    return [data[key] for key in questions], response.usage.model_dump()


async def collect(split, provider, name):
    questions = prompts.questions(getattr(prompts, name))
    path = Path(f"{split}-{provider}-{name}.jsonl")
    path.touch()
    done = {row["id"] for row in read(path)}
    async with (httpx.AsyncClient(timeout=8) if provider == "jev" else AsyncOpenAI(max_retries=0, timeout=12)) as client:
        for key, state, _ in cases(split):
            if key in done:
                continue
            start = time.monotonic()
            try:
                answers, usage = await classify(client, provider, questions, state)
            except (APIError, httpx.HTTPError, ValueError, KeyError) as error:
                answers, usage = [None] * 3, {"failure": type(error).__name__}
                print(key, usage, getattr(error, "code", None), flush=True)
                if not path.stat().st_size:
                    raise SystemExit("First request failed")
            with path.open("a") as out:
                print(json.dumps(dict(id=key, answers=answers, seconds=round(time.monotonic()-start,3), usage=usage)), file=out)


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def score(split):
    for path in [None, *sorted(Path().glob(split+"-*.jsonl"))]:
        rows = {row["id"]:row for row in read(path)} if path else {}
        misses = [[], [], []]
        totals = [0, 0, 0]
        for key, state, target in cases(split):
            answers = rows.get(key, {}).get("answers", [None]*3) if path else rules(state)
            stage = state["stage"]
            for i, relevant in enumerate([stage=="final" and state["task"], stage!="partial", stage=="partial"]):
                if relevant:
                    totals[i] += 1
                    if answers[i] != target[i]:
                        misses[i].append(key)
        print(path or "rules", [f"{n-len(m)}/{n}" for n,m in zip(totals,misses)],
              median(row["seconds"] for row in rows.values()) if rows else 0, misses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["dev","test"])
    parser.add_argument("provider", nargs="?", choices=["jev","luna"])
    parser.add_argument("prompt", nargs="?")
    args = parser.parse_args()
    if args.provider:
        asyncio.run(collect(args.split, args.provider, args.prompt))
    score(args.split)
