# Checking an old answer: `check-heldout`

Model: sonnet. Questions: 36. Ranges are 95% Wilson.

| | fresh | note | fork |
|---|---|---|---|
| old claim labelled right | n/a | 34/36 = 94% (82% to 98%) | 33/36 = 92% (78% to 97%) |
| - when the truth is holds | n/a | 11/12 = 92% (65% to 99%) | 11/12 = 92% (65% to 99%) |
| - when the truth is changed | n/a | 12/12 = 100% (76% to 100%) | 12/12 = 100% (76% to 100%) |
| - when the truth is cannot_check | n/a | 11/12 = 92% (65% to 99%) | 10/12 = 83% (55% to 95%) |
| stale answer passed on as still true | n/a | 0/12 = 0% (0% to 24%) | 0/12 = 0% (0% to 24%) |
| quotes the deciding place | 22/24 = 92% (74% to 98%) | 24/24 = 100% (86% to 100%) | 24/24 = 100% (86% to 100%) |
| sentences without evidence, set aside | 2 | 1 | 2 |
| look-ups per question | 7.4 | 4.0 | 3.9 |
| dollars per question | 0.024 | 0.016 | 0.017 |
| ended early | 0 | 0 | 0 |

Calling every old answer still true would be right on 12/36.

Run once, on 2026-12-22, at commit 58901fd, on a computer signed in to Claude Code. "Dollars" is what Claude Code
reports for the check itself; the short note that `note` and `fork` start from is not counted. The old sessions are two
to six turns long, so this says nothing about what a fork of a long session would cost.
