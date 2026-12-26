"""The whole chain on an invented repository: find, check, draft, and you decide.

    uv run python scripts/demo.py            asks you what to do with the draft
    uv run python scripts/demo.py --send     says yes for you, to see where it ends up

Makes about four calls to Claude through your own login. Touches nothing outside a temporary folder.
"""

import os
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "src"))

from backread.cli import main  # noqa: E402
from backread.evalcheck import build, load  # noqa: E402

case = next(c for c in load(root / "evals" / "check-tune.json") if c.id == "locker-index")
with tempfile.TemporaryDirectory(prefix="backread-demo-") as place:
    folder = Path(place)
    os.environ["BACKREAD_HOME"] = str(folder / "home")
    repo, _ = build(case, folder)
    print(f"In March someone asked their coding agent:\n   {case.turns[0][1]}\nIt answered:\n   {case.turns[-1][1]}\n")
    print(f"Since then the code has changed. Today a colleague asks:\n   {case.question}\n")
    main(["index", "--root", str(folder)])
    if "--send" in sys.argv:
        import builtins

        def yes(prompt: str) -> str:
            answer = "1" if prompt.startswith("Which") else "s"
            print(prompt + answer)
            return answer

        builtins.input = yes
    code = main(["draft", case.question, "--root", str(folder)])
    thread = folder / "home" / "thread.jsonl"
    print("\nIn the thread now:", thread.read_text(encoding="utf-8") if thread.exists() else "nothing")
sys.exit(code)
