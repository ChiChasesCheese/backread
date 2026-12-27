# Picking a past session: `heldout-2` questions

48 invented sessions, 120 invented questions, 30 of which have no answer. Run 2026-12-27, judge: `claude (sonnet)`. Brackets are 95% intervals.

## Finding the session

| | Titles only | Titles, asks and answers | Gain |
|---|---|---|---|
| Right one first | 31/90 = 34% (25%–45%) | 44/90 = 49% (39%–59%) | +14 points (+3 to +26) |
| Right one in the first three | 44/90 = 49% (39%–59%) | 64/90 = 71% (61%–79%) | +22 points (+13 to +32) |

Right one in the first 2: 63/90 = 70% (60%–78%).

| Kind | Titles only, first | First | First three |
|---|---|---|---|
| identifier | 5/14 | 12/14 | 13/14 |
| near_duplicate | 11/18 | 11/18 | 18/18 |
| other_language | 0/12 | 0/12 | 0/12 |
| still | 7/12 | 9/12 | 11/12 |
| superseded | 6/10 | 4/10 | 9/10 |
| symptom | 2/24 | 8/24 | 13/24 |

## Deciding whether to use it

| | |
|---|---|
| Used one without asking, and it was right | 80/81 = 99% (93%–100%) |
| Questions settled that way | 81/120 = 68% (59%–75%) |
| Had an answer, and it was picked or shown | 87/90 = 97% (91%–99%) |
| Had no answer, and it said so | 30/30 = 100% (89%–100%) |
| Said "none", and that was true | 30/30 = 100% (89%–100%) |
| Said "none" wrongly, but offered the right one with it | – |

Run once, on 2026-12-27 at 09:52 UTC, at commit 4038106, on another computer with its own Claude Code login: 193 calls, none
failed, all by claude-sonnet-5-5. Nobody who worked on the code has read the questions, and the run shows totals only.

| Goal, set before the run | Result | |
|---|---|---|
| says "none" when there is none: at least 90% | 30 of 30 | met |
| "none", and that is true: at least 90% | 30 of 30 | met |
| right when it picks without asking: at least 90% | 80 of 81 | met |
| there is an answer, but it says "none": only reported | 0 of 90 (0% to 4%) | |

Three of the 90 were still missed: one wrong session was picked without asking, and twice the ones offered did not hold the
right one.

## What the search finds, and what the look over the list adds

By its words alone the search has the right session first in 44 of 90, less than on the first exam (56 of 90). These
questions are harder on purpose: 12 are in another language than the session, and there the search finds none; 24 only
name what was seen. The search itself is the same in both. What changed is what happens when nothing found fits: the
model then looks over one line about each of the other sessions
([ADR-008](../adr/008-look-over-the-list.md)). That way 87 of 90 are picked or shown, though the search has only 64 of them
in its first three.

## What this does not show

- **How the version before would have done here.** It was not run on these questions. On tuning questions, both were:
  12 of 36 before, 36 of 36 after ([runs 8 to 12](../runs/README.md#8-to-10-what-the-published-version-gets-wrong)).
- **Real sessions.** These are invented, 48 at a time, and the whole list fits into one call. From 500 on, only the latest
  500 are looked over.
- **Hard questions.** Another AI session that read everything got all 120 right. Few mistakes on clear questions is what
  this shows.
