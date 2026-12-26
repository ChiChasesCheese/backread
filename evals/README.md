# Questions

Everything here is invented: the people, the systems and the code.

| File | What it is | Used for |
|---|---|---|
| `tune.json` | 40 sessions, 90 questions | tuning how a session is picked |
| `tune-rules.txt` | what the rules find for each of those 90, in order and with a score | a test compares it, so that no change to the ranking goes unseen |
| `heldout.json` | 48 sessions, 120 questions | one scored run per version |
| `check-tune.json` | 12 small repositories, each with an old session, a question, and a chat thread that asks the same | tuning the re-check, and reading a thread |
| `check-heldout.json` | 36 more of the same kind | one scored run per version |

The held-out files were written by separate AI sessions, which got the format and an example set but no results.
Reports on them show totals only, and so do the [records of the runs](../docs/runs/README.md). Knowing which question failed would turn them into a second tuning set.
Now that they are public, with their answers, the next version needs new ones.

One weak point: nobody independent has confirmed the labels. `scripts/check_cases.py` checks what a script can, for
example that the deciding line really is in the code, or was added after the old session.
