# Picking a past session: `heldout` questions

48 invented sessions, 120 invented questions, 30 of which have no answer. Run 2026-12-22, judge: `claude (sonnet)`. Brackets are 95% intervals.

## Finding the session

| | Titles only | Titles, asks and answers | Gain |
|---|---|---|---|
| Right one first | 38/90 = 42% (33%–53%) | 56/90 = 62% (52%–72%) | +20 points (+8 to +32) |
| Right one in the first three | 54/90 = 60% (50%–70%) | 78/90 = 87% (78%–92%) | +27 points (+17 to +37) |

| Kind | Titles only, first | First | First three |
|---|---|---|---|
| identifier | 6/18 | 18/18 | 18/18 |
| near_duplicate | 13/24 | 16/24 | 23/24 |
| superseded | 4/12 | 5/12 | 12/12 |
| symptom | 15/36 | 17/36 | 25/36 |

## Deciding whether to use it

| | |
|---|---|
| Used one without asking, and it was right | 63/63 = 100% (94%–100%) |
| Questions settled that way | 63/120 = 52% (44%–61%) |
| Had an answer, and it was picked or shown | 81/90 = 90% (82%–95%) |
| Had no answer, and it said so | 25/30 = 83% (66%–93%) |
| Said "none", and that was true | 25/31 = 81% (64%–91%) |

Run once on another computer with its own Claude Code login, at commit 1686ec5, with no failed calls. This file was
written afterwards from that run's report; the questions and the code are in the repository, so it can be run again.
