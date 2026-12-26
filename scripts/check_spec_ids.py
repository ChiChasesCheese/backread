"""Fail when a requirement has no test, or a test names a requirement that does not exist.

A change is checked once work on it has started, which is when its tasks.md has a ticked box.
"""

import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent


def ids_in(folder: Path) -> set[str]:
    return {
        found
        for spec in folder.glob("specs/*/spec.md")
        for found in re.findall(r"^### ([A-Z]{2}-\d+)", spec.read_text(encoding="utf-8"), re.M)
    }


changes = [p for p in sorted(root.glob("changes/*")) if (p / "tasks.md").is_file()]
planned = ids_in(root).union(*(ids_in(c) for c in changes))
started = [c for c in changes if "- [x]" in (c / "tasks.md").read_text(encoding="utf-8")]
required = ids_in(root).union(*(ids_in(c) for c in started))
tested = {
    f"{letters}-{number}"
    for test in root.glob("tests/**/test_*.py")
    for name in re.findall(r"^def (test_\w+)", test.read_text(encoding="utf-8"), re.M)
    for letters, number in re.findall(r"_([A-Z]{2})_(\d+)", name)
}
problems = [("no test", required - tested), ("no such requirement", tested - planned)]
for label, ids in problems:
    if ids:
        print(f"{label}: {', '.join(sorted(ids))}")
sys.exit(any(ids for _, ids in problems) or not required)
