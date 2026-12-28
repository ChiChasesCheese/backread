# Questions

Everything here is invented: the people, the systems and the code.

| File | What it is | Used for |
|---|---|---|
| `tune.json` | 40 sessions, 90 questions | tuning how a session is picked |
| `tune-rules.txt` | what the rules find for each of those 90, in order and with a score | a test compares it, so that no change to the ranking goes unseen |
| `tune-2.json` | 40 more sessions and the 40 of `tune.json`, 48 questions: in another language than the session, "is that still so?", and symptoms in quite other words | tuning, for what the first exam got wrong |
| `heldout.json` | 48 sessions, 120 questions | one scored run per version |
| `check-tune.json` | 12 small repositories, each with an old session, a question, and a chat thread that asks the same | tuning the re-check, and reading a thread |
| `check-tune-2.json` | 8 more, with longer and messier threads, half of them in Chinese | the same |
| `check-tune-alike.json` | 12 repositories of 650 files, in which one word has a famous owner and four small records are called by it, too. The question means a small one | tuning, to find out what went wrong on a real repository. It does not show it: the version that failed there gets 11 of 12 here. Only for a check that starts afresh |
| `check-heldout.json` | 36 more of the same kind | one scored run per version |
| `heldout-2.json` | 48 new sessions, 120 new questions: 24 symptoms, 18 near duplicates, 14 names, 12 in another language, 12 "is that still so?", 10 corrected later, 30 without an answer | the same, for the versions after 0.1.0 |
| `check-heldout-2.json` | 36 new cases, each with a chat thread of 3 to 11 messages | the same |
| `advice-tuned.txt` | 80 sentences for a reply, half of them advice, half English; the plain ones have words like "delete" in them, too | writing the rules that notice advice; no model |
| `advice-unseen.txt` | 80 more, split off at random | one count, the first; nobody reads which ones are missed |

The held-out files were written by separate AI sessions, which got the format and an example set but no results.
Reports on them show totals only, and so do the [records of the runs](../docs/runs/README.md). Knowing which question failed would turn them into a second tuning set.
Now that they are public, with their answers, the next version needs new ones. Both pairs have been used once: the first on
2026-12-22, the second on 2026-12-27.

**Are the answers right?** No person independent of this project has confirmed any of them. For the second pair, another AI session answered
everything without seeing the key, and compared afterwards: 120 of 120 and 36 of 36 the same. It may share habits with
the author, so that shows that the key is consistent, not that it is beyond doubt. The first pair never had such a check.
`scripts/check_cases.py` checks what a script can, for example that the deciding line really is in the code, or was added
after the old session.

**What they cannot tell.**

- In the first version of `check-heldout-2.json` the label could be told from the thread alone: where it had not changed,
  somebody had always just seen the problem again. 29 cases were rewritten, and another session answered those without
  the key once more: 29 of 29.
- In `check-heldout.json` and `check-tune.json`, every "could not be checked" case has an old session that names a cause
  outside the code. Whoever sees that needs no look at the code for this third of the questions. In
  `check-heldout-2.json` that is so for 8 of the 12, and 4 of the others sound like it too.
- Careful readers get everything right. So a high score says that few mistakes are made on clear questions, not that
  hard ones are solved.
