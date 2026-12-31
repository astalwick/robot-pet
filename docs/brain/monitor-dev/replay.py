"""Development only. Use recorded prefixes from the simulator, never user recordings."""
import asyncio
import json
import os
import re
import sys
from pathlib import Path

import httpx
from brain import attention, monitor

HOLISTIC = {"next": {"type": "choice",
    "instructions": "Bloop can inspect with its camera. Eye movements are expressive only. Given actual actions and audible words, what intervention would best serve this request? Respect corrections and other people's talk.",
    "criteria": {"start": "Take up an unclaimed physical request", "answer": "Give a missing answer",
                 "explain": "Explain an obstacle", "replan": "Change failed approach", "leave": "No intervention"}}}

# run, focus commit near, cutoff, desired outcome. Each is a separate historical prefix.
CASES = [
    ("003733", 6, 9, "start"),
    ("003646", 6, 16, "start"),
    ("003733", 21, 24, "answer"),
    ("004155", 3, 13, "explain"),
    ("002806", 28, 36, "answer"),
    ("004155", 3, 10, "leave"),
    ("002806", 19, 23, "leave"),
    ("002806", 28, 32, "leave"),
    ("003121", 29, 31, "leave"),
    ("003121", 19, 24, "leave"),
]


def prefix(folder, start, end):
    events = [e for e in map(json.loads, (folder / "events.jsonl").read_text().splitlines()) if e["at"] <= end]
    commits = [e for e in events if e["kind"] == "commit"]
    turn = next(e for e in commits if e["at"] >= start)
    heard = []
    for line in (folder / "timeline.txt").read_text().splitlines():
        match = re.match(r' *([\d.]+)  robot +“(.*?)” .*\(until ([\d.]+)\)', line)
        if match and turn["at"] <= float(match[1]) and float(match[3]) <= end:
            heard.append(match[2])
    actions = []
    job = None
    for e in events:
        if e["kind"] == "intention":
            job = e["request"]
        if e["at"] >= turn["at"] and e["kind"] in ("tool", "tool_result"):
            actions.append({e["name"]:e.get("result",e.get("arguments"))})
    return dict(request=turn["text"], quiet=turn["quiet"], heard=heard, job=job, recent=actions[-5:],
                age=round(end-turn["at"],1), context=[c["text"] for c in commits[-4:]])


async def main():
    async with httpx.AsyncClient() as client:
        for run, start, end, target in CASES:
            folder, = Path(sys.argv[1]).glob(f"20261231-{run}-*")
            state = prefix(folder, start, end)
            for variant, questions in [("single", HOLISTIC), ("parallel", monitor.QUESTIONS)]:
                for context in (False, True):
                    snapshot = state if context else {k:v for k,v in state.items() if k!="context"}
                    result = await attention.judge(client, os.environ["JEV_API_KEY"], record, snapshot, questions)
                    if not result:
                        raise SystemExit("No judgment")
                    print(json.dumps(dict(run=folder.name, cutoff=end, target=target, variant=variant,
                                          context=context, **last)), flush=True)


last = {}


def record(event, **details):
    last.clear()
    last.update(details)


if __name__ == "__main__":
    asyncio.run(main())
