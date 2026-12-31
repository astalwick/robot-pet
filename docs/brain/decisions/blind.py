"""Pass a fresh output directory and explicit run folders. Keep the sibling key private."""
import json
import random
import re
import sys
from pathlib import Path


def visible(folder):
    lines = []
    for line in (folder / "timeline.txt").read_text().splitlines():
        who = line[10:26].strip()
        text = line[27:]
        if who in ("person", "person, quietly", "someone else", "robot", "eyes", "head", "wheels"):
            if who == "someone else":
                who = "person"
            if who in ("head", "eyes", "wheels"):
                command = json.loads(text)
                command.pop("heard_at", None)
                text = json.dumps(command)
            if who == "robot":
                text = re.sub(r"\[cut off here.*?\]","[cut off]",text)
            lines.append(f"{line[:8]} {who} {text}")
        elif not who and text.split(" ", 1)[0] in ("trip_arrived", "trip_blocked", "picture", "battery"):
            lines.append(line)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    output = Path(sys.argv[1])
    folders = [Path(name).resolve() for name in sys.argv[2:]]
    if not folders or len(set(folders)) != len(folders):
        sys.exit("Supply distinct run folders")
    output.mkdir()
    random.SystemRandom().shuffle(folders)
    key = {}
    for i, folder in enumerate(folders, 1):
        name = f"run-{i:03d}.txt"
        key[name] = folder.name
        (output / name).write_text(visible(folder))
    output.with_name(output.name + "-key.json").write_text(json.dumps(key, indent=2))
