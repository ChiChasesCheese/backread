"""Check a set of re-check questions for mistakes. Prints ids and problems, never the questions."""

import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from backread.evalcheck import load, problems

cases = load(Path(sys.argv[1]))
with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
    found = dict(zip([c.id for c in cases], pool.map(lambda c: problems(c, Path(folder)), cases), strict=True))
print(dict(Counter(c.now.value for c in cases)))
for name, wrong in found.items():
    for one in wrong:
        print(f"{name}: {one}")
sys.exit(any(found.values()))
