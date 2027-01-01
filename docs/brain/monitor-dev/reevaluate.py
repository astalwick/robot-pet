"""Replay scored snapshots as development material. Uses paid Jev calls. Pass the output file to resume."""
import asyncio
import json
import os
from pathlib import Path
import sys

import httpx

from brain import attention, monitor


async def evaluate(client, scene, event):
    record = {}
    for attempt in range(3):
        answers = await attention.judge(client, os.environ["JEV_API_KEY"],
                                        lambda kind, **details: record.update(details),
                                        event["state"], monitor.QUESTIONS)
        if answers:
            return dict(scene=scene, at=event["at"], **record)
        print(record, file=sys.stderr)
        await asyncio.sleep(1)
    raise SystemExit("No judgment. Resume with the same file.")


async def main():
    output = Path(sys.argv[1])
    root = Path("data/voice2-rehearsal/brain-monitor")
    cases = []
    for run in map(json.loads, Path("data/evaluation-20261231/runs.jsonl").read_text().splitlines()):
        if run["arm"] == "monitor":
            events = root / run["folder"][0] / "events.jsonl"
            cases.extend((run["scene"], event) for event in map(json.loads, events.read_text().splitlines())
                         if event["kind"] == "judgment")
    offset = len(output.read_text().splitlines()) if output.exists() else 0
    async with httpx.AsyncClient() as client:
        with output.open("a") as destination:
            for start in range(offset, len(cases), 4):
                batch = cases[start:start + 4]
                for result in await asyncio.gather(*(evaluate(client, *case) for case in batch)):
                    print(json.dumps(result), file=destination, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
