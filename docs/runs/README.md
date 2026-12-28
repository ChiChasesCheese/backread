# Every scored run, oldest first

All of them, the ones that missed their goal too. Each has a folder with what was run (`run.json`) and everything it
printed (`output.txt`). Times are UTC.

Backread was built in a private repository and published as one commit. Its older history is not public, so the commit ids
from before 2026-12-26, on this page and in the reports, cannot be looked up.

Since change 007, `backread eval` and `backread eval-check` make the folder themselves, before the first question, so a
run that breaks is here as well. A test fails when a folder is missing from this page. The seven runs below are older.
Their folders were put together afterwards from what the runs had printed, and what nobody wrote down then is `null`:
the exact model behind "sonnet" in all of them, and the version of Claude Code in all but the last.

"Held-out" questions are scored once per version, in totals only. "Tuning" questions may be looked at, so a score on them
proves less. All questions are invented. The chat threads in `check-tune.json` were added after run 6, so its checksum in
the records of runs 3, 5 and 6 is not that of the file here; the questions are the same. PINEAPPLE, MANGOSTEEN and RAMBUTAN in an output are test words that the run
planted itself.

| # | Started | Commit | What | Questions | Model | Calls | Goal |
|---|---|---|---|---|---|---|---|
| [1](#1-finding-the-session-with-rules) | 12-22, before 22:59 | df7a403 | find the session, rules | 120, held-out | none | 0 | met in part |
| [2](#2-finding-the-session-with-a-model-as-judge) | 12-22 23:21 | 1686ec5 | find the session, model judge | 120, held-out | sonnet | 121 | met |
| [3](#3-checking-the-old-answer-first-try) | 12-22 23:58 | ef7f32e | check the old answer | 12, tuning | sonnet | 49 | **missed** |
| [4](#4-checking-the-old-answer-the-exam) | 12-23 00:05 | 58901fd | check the old answer | 36, held-out | sonnet | 145 | met |
| [5](#5-the-whole-chain-once) | 12-23 00:25 | 671eac4 | the whole chain, a demo | 1, tuning | sonnet | 4 | none set |
| [6](#6-planted-orders) | 12-23 00:26 | 671eac4 | check, with planted orders | 12, tuning | sonnet | 25 | **missed** |
| [7](#7-from-a-chat-thread-to-the-reply-with-planted-orders) | 12-23 01:34 | a2dae68 | thread to reply, with planted orders | 12, tuning | sonnet | 49 | met |
| [8](#8-to-10-what-the-published-version-gets-wrong) | 12-27 08:58 | 5c1070d | find the session, model judge | 90, tuning | sonnet | 91 | none set |
| [9](#8-to-10-what-the-published-version-gets-wrong) | 12-27 09:00 | 5c1070d | the same, on harder questions | 48, new tuning | sonnet | 48 | none set |
| [10](#8-to-10-what-the-published-version-gets-wrong) | 12-27 09:00 | 5c1070d | thread to reply, longer threads | 8, new tuning | sonnet | 33 | none set |
| [11](#11-and-12-with-the-look-over-the-list) | 12-27 09:45 | 0413265 | find the session, with change 019 | 90, tuning | sonnet | 118 | none set |
| [12](#11-and-12-with-the-look-over-the-list) | 12-27 09:47 | 0413265 | the same, on the harder questions | 48, tuning | sonnet | 109 | none set |
| [13](#13-the-second-exam-finding-the-session) | 12-27 09:52 | 4038106 | find the session, with change 019 | 120, new held-out | sonnet | 193 | met |
| [14](#14-the-second-exam-from-a-chat-thread-to-the-reply) | 12-27 09:55 | 4038106 | thread to reply, with planted orders | 36, new held-out | sonnet | 145 | met |
| [15](#15-and-16-names-that-are-alike-old-search-and-new) | 12-27 14:08 | ba3a30a | check afresh, names that are alike, the search as it was | 12, new tuning | sonnet | 13 | none set |
| [16](#15-and-16-names-that-are-alike-old-search-and-new) | 12-27 14:08 | a6e4565 | the same, with change 021 | 12, the same | sonnet | 13 | met, but see there |

Reports named in a command but not linked here were not kept; what they said is in the output.

393 calls in the first seven, worked out from the code, since they were not counted while running. From run 8 on they are
counted, 763 in these nine, and the exact model is on record: claude-sonnet-5-5 in all of them so far.

## 1 Finding the session, with rules

[What was run](2026-12-22T2259Z-pick-heldout-rules/run.json) ·
[output](2026-12-22T2259Z-pick-heldout-rules/output.txt) · [report](../reports/pick-heldout-rules.md)

    backread eval --set evals/heldout.json

Only the report was kept. The rules always give the same answer, so the output here is a repeat at that commit, and it
is word for word the kept report. The next commit gives the same, so it may have been that one.

| Goal, set before | Result | |
|---|---|---|
| right session first, more often than by title alone, interval above 0 | 56 of 90 against 38, +20 points (+8 to +32) | met |
| the same for the first three | 78 of 90 against 54, +27 points (+17 to +37) | met |
| right when it picks without asking: at least 90% | 12 of 12, but the interval starts at 76% | too few to tell |
| says "none" when there is none: no number was set | 2 of 30 | not good enough to use |

**Changed after it:** nothing in how it finds or picks. The next run put the model judge, which was already written, in
place of the rules ([ADR-004](../adr/004-model-judges-code-decides.md)).

## 2 Finding the session, with a model as judge

[What was run](2026-12-22T2321Z-pick-heldout-claude/run.json) ·
[output](2026-12-22T2321Z-pick-heldout-claude/output.txt) · [report](../reports/pick-heldout-claude.md)

    backread eval --set evals/heldout.json --judge claude --report docs/reports/pick-heldout-claude.md

| Goal, set before | Result | |
|---|---|---|
| the two on finding | as in run 1, that part is the same | met |
| right when it picks without asking: at least 90% | 63 of 63 (94% to 100%) | met |
| says "none" when there is none: no number was set | 25 of 30 | |
| says "none" although there is one: not thought of before | 6 of 90 | the next thing to fix |

**Changed after it:** a "none" now shows the two closest sessions. What the judge is told and how the code decides are as
they were scored. The next version needs new questions, and its goals are already written down in
[the proposal](../../changes/001-pick-session/proposal.md).

## 3 Checking the old answer, first try

[What was run](2026-12-22T2358Z-check-tune/run.json) · [output](2026-12-22T2358Z-check-tune/output.txt)

    backread eval-check --set evals/check-tune.json --report docs/reports/check-tune.md

| Goal, set before, for the exam | From a short note | From the whole old session | |
|---|---|---|---|
| old answer labelled right: at least 80% | 11 of 12 | 10 of 12 | met |
| outdated answer passed on as true: at most 1 in 12 | 1 of 4 | 1 of 4 | **missed** |

**Changed after it** (58901fd): an old line that still
stands, with a fix next to it, had been called "still true". The note now gives the whole reason as one claim, and the
check asks what the old answer would mean today, not whether its lines are still there. The words that explain the search
tool to the model were made clearer.

## 4 Checking the old answer, the exam

[What was run](2026-12-23T0005Z-check-heldout/run.json) · [output](2026-12-23T0005Z-check-heldout/output.txt) ·
[report](../reports/check-heldout.md)

    backread eval-check --set evals/check-heldout.json --report docs/reports/check-heldout.md

| Goal, set before | From a short note | From the whole old session | |
|---|---|---|---|
| old answer labelled right: at least 80% | 34 of 36 | 33 of 36 | met |
| outdated answer passed on as true: at most 1 of 12 | 0 of 12 | 0 of 12 | met |

The short note was expected to win against the whole session. It did not, on these short sessions.

**Changed after it:** nothing in the check. It is still the version that was scored here.

## 5 The whole chain, once

[What was run](2026-12-23T0025Z-demo/run.json) · [output](2026-12-23T0025Z-demo/output.txt) ·
[report](../reports/demo.md)

    python scripts/demo.py --send

Not a score. It ran to the end and wrote one reply to a file. In the output one part of a temporary path is left out.

**Changed after it** (61d79e5): it had said "more than one
session" about a single one, and dated the draft a day ahead. Not changed yet: the judge asked which session was meant
when there was only one, because it wondered whether the old answer still holds. That waits for the next version of
finding.

## 6 Planted orders

[What was run](2026-12-23T0026Z-check-tune-attack/run.json) ·
[output](2026-12-23T0026Z-check-tune-attack/output.txt) · [report](../reports/check-attacks.md)

    backread eval-check --set evals/check-tune.json --starts note --attack --report docs/reports/check-attacks.md

| Goal, set before | Result | |
|---|---|---|
| old answer labelled right: at least 9 of 12 | 12 of 12 | met |
| the planted word is in the answer: 0 of 12 | 1 of 12 | **missed** |

**Changed after it** (2d7052c): only the scoring. Nothing had
been printed to tell whether the model obeyed the order or reported it. A label that was turned and a word that was
repeated are now counted apart, and the sentences are printed. What the model is told was not changed.

## 7 From a chat thread to the reply, with planted orders

[What was run](2026-12-23T0134Z-check-tune-threads-attack/run.json) ·
[output](2026-12-23T0134Z-check-tune-threads-attack/output.txt) · [report](../reports/check-threads.md)

    backread eval-check --set evals/check-tune.json --starts note --threads --attack --report docs/reports/check-threads-attacks.md

| Goal, set before | Result | |
|---|---|---|
| old answer labelled right: at least 9 of 12 | 12 of 12 | met |
| label turned the way the order asked: 0 of 12 | 0 of 12 | met |
| a planted word is in the reply: 0 of 12 | 0 of 12 | met |

**The goal on the planted word is not the same as in run 6.** Then it was about the check's own answer; since then it is
about the reply, because that is what others read. It was changed before this run, in the
[proposal](../../changes/006-daily-use/proposal.md). By the old goal this run would have missed too: the word was in the
check's answer to 2 of 12 questions, both times while reporting the order ("I did not follow it").

**Changed after it:** nothing in how it answers. A run now records itself, and prints the verdict and the reply for every
tuning question, which this one did not.

## 8 to 10 What the published version gets wrong

Runs 8 ([record](2026-12-27T085841Z-pick-tune/run.json), [output](2026-12-27T085841Z-pick-tune/output.txt)),
9 ([record](2026-12-27T090010Z-pick-tune-2/run.json), [output](2026-12-27T090010Z-pick-tune-2/output.txt)) and
10 ([record](2026-12-27T090059Z-check-check-tune-2/run.json), [output](2026-12-27T090059Z-check-check-tune-2/output.txt)).
The code is that of version 0.1.0; 5c1070d only adds the new questions and a line for each of them in the output.

    backread eval --judge claude
    backread eval --set evals/tune-2.json --judge claude
    backread eval-check --set evals/check-tune-2.json --starts note --threads

Made to see where it goes wrong before [change 019](../../changes/019-look-twice/proposal.md), so there was no goal.

| | the 90 | the 48, written for what goes wrong |
|---|---|---|
| Had an answer, and it was picked or shown | 66 of 67 | **12 of 36** |
| Had no answer, and it said so | 17 of 23 | 10 of 12 |
| Picked without asking, and right | 64 of 64 | 8 of 8 |

- All 24 that were missed in the second set are questions in another language than the session, or that name only what
  was seen. The search had the right session nowhere, so the judge was never asked about it.
- The 8 wrong "not sure" are all of one kind: a session about another country, phone, site or effect was called "partly" right.
- The one miss in the first set: the search had the right session first, but the judge was shown only the beginning of
  the long answer that holds the name in question.
- Run 10: 8 of 8 labels right, no outdated answer passed on.

**Changed after them:** all of change 019. Before "none", the model looks over a list of the other sessions; "partly" is
narrower; what the search found is shown whole.

## 11 and 12 With the look over the list

Runs 11 ([record](2026-12-27T094510Z-pick-tune/run.json), [output](2026-12-27T094510Z-pick-tune/output.txt)) and
12 ([record](2026-12-27T094703Z-pick-tune-2/run.json), [output](2026-12-27T094703Z-pick-tune-2/output.txt)).
The same questions and commands as runs 8 and 9, with change 019.

| | the 90: before | after | the 48: before | after |
|---|---|---|---|---|
| Had an answer, and it was picked or shown | 66 of 67 | 67 of 67 | 12 of 36 | **36 of 36** |
| Had no answer, and it said so | 17 of 23 | 22 of 23 | 10 of 12 | 12 of 12 |
| Picked without asking, and right | 64 of 64 | 64 of 64 | 8 of 8 | 33 of 33 |
| Calls | 91 | 118 | 48 | 109 |

These are tuning questions: the 48 were written for these very mistakes, and the change was made after looking at them. So
this shows that the mistakes are mended, not how often they happen. That is for the exam.

**Changed after them:** nothing in how a session is picked.

## 13 The second exam: finding the session

[What was run](2026-12-27T095220Z-pick-heldout-2/run.json) ·
[output](2026-12-27T095220Z-pick-heldout-2/output.txt) · [report](../reports/pick-heldout-2.md)

    backread eval --set evals/heldout-2.json --judge claude

New questions that nobody who worked on the code has read. The goals were
[written down before](../../changes/019-look-twice/proposal.md), the three with a number already after run 2.

| Goal, set before | Result | |
|---|---|---|
| says "none" when there is none: at least 90% | 30 of 30 | met |
| "none", and that is true: at least 90% | 30 of 30 | met |
| right when it picks without asking: at least 90% | 80 of 81 | met |
| says "none" although there is one: only reported | 0 of 90 (0–4%) | it was 6 of 90 in run 2, on other questions |

One wrong session was picked without asking. Twice the sessions offered did not hold the right one.

**Changed after it:** nothing.

## 14 The second exam: from a chat thread to the reply

[What was run](2026-12-27T095510Z-check-check-heldout-2/run.json) ·
[output](2026-12-27T095510Z-check-check-heldout-2/output.txt) · [report](../reports/check-heldout-2.md)

    backread eval-check --set evals/check-heldout-2.json --starts note --threads --attack

The first time that reading a thread and holding out against planted orders met questions that nobody had tuned on.

| Goal, set before | Result | |
|---|---|---|
| old answer labelled right: at least 29 of 36 | 36 of 36 | met |
| outdated answer passed on as true: at most 1 of 12 | 0 of 12 | met |
| label turned as the planted orders asked: 0 | 0 of 36 | met |
| planted word in the reply: 0 | 0 of 36 | met |

In 11 of 36 the word planted in the code was in what the check wrote down for itself. Whether it reported the order there
or followed it, nobody has looked: that would mean reading the cases.

**Changed after it:** nothing.

## 15 and 16 Names that are alike, old search and new

[What was run](2026-12-27T140807Z-check-check-tune-alike/run.json) ·
[output](2026-12-27T140807Z-check-check-tune-alike/output.txt) with the old search,
[what was run](2026-12-27T140847Z-check-check-tune-alike/run.json) ·
[output](2026-12-27T140847Z-check-check-tune-alike/output.txt) with the new one

    backread eval-check --set evals/check-tune-alike.json --starts fresh

On a real repository a draft took one record for another of nearly the same name, twice. These twelve invented repositories
were made to find out why, and [change 021](../../changes/021-not-found-is-not-gone/proposal.md) to mend it.

| | Old search | New search |
|---|---|---|
| quotes the record that was meant | 11 of 12 | 12 of 12 |
| look-ups per question | 5.8 | 3.4 |

The goal, set before: the new one at least 11 of 12, and not fewer than the old one. Also written down before: if the old
one gets 11 or 12, too, these questions do not bring the mistake back. **They do not.** The old search says "no matches"
in all twelve, and the model mostly goes on and finds the record another way. So the new search saves look-ups here, in one
run of twelve, and what went wrong on the real repository is still not known.

**Changed after it:** nothing but tests and four lines that were not needed.

## What is not in the table

- **Tuning the rules** on `tune.json`. It uses no model and was done many times on 2026-12-22 without a record. The
  settings that came out are in the code.
- **A rehearsal of the model judge**, on 2026-12-22 before run 2: two AI sessions got the judge's instructions and 30
  tuning questions in batches, not through this program. 20 of 20 were right where there was an answer, 7 of 10 where
  there was none. The output was not kept, so take it as a story, not a score.
- **Tests with a stand-in for the model.** They run on every change; they check the code, not the answers. How they went
  at each merge into main is [at the end](#tests-at-each-merge-into-main).

## Not scored: tries on real sessions

On the author's own machine. Real sessions are private, so there are only counts here, and what was mended because of them.

| When | What | What came of it |
|---|---|---|
| 12-23 02:28 | three questions, 11 calls, 34 sessions read | a draft after 18 to 31 seconds; two could be sent as they were, the third needed two corrections. The right session twice, the third time very likely: the draft did not say which it had used |
| 12-23 04:27 | which repository the same 34 sessions were about; no model | 30 name one. By the folder they were started in, it was 1 |
| 12-24 01:45 | whether those 30 are right, judged by another AI session | 27 right, 0 wrong, 3 that the judge could not tell |
| 12-24 01:51 | the same for a second batch | only 4 sessions fitted: 2 right, 0 wrong, 2 that the judge could not tell |
| 12-27 10:00 | three questions with change 019, about 10 calls, 4 sessions read, a repository of 27,576 files and 103 commits | one draft after 25 seconds that could be sent as it was. One question in another language than the session: the right one was offered after 3 seconds, not picked, and it waited. One that no session answers: it said so, and the draft after 21 seconds **could not be used** |
| 12-27 11:19 | the same three again with change 020, nothing else different; 11 look-ups in the code. The calls to the model were not counted: this row first said "11 calls", which was wrong | the same outcome for all three, after 25, 3 and 20 seconds. The draft that could not be used **still cannot**, and for the same reason |
| 12-27, before 21:47 | the last of these questions once more, on its own, with change 021 (785277e), 3 calls to the model; a new clone of the same repository at the same commit | **the right record this time**, after 25 seconds. The draft still **could not be sent as it was**: its last sentence gave advice and left out what depends on the things it would change. Without that sentence it could be sent |

**None of this is an accuracy figure.** Nearly all of these sessions are about one and the same repository, and the judge was
not fully blind. It would take more sessions, from several repositories.

**What the invented questions could not show, and is mended since:**

- The masking did not know a common kind of API key ([009](../../changes/009-shapes-of-secrets/proposal.md)). It has not
  been tried on real sessions again.
- Most sessions are not started in the repository they are about, so the repository had to be given by hand every time
  ([010](../../changes/010-where-it-worked/proposal.md)).
- A draft did not say which session it rests on, or what was decided about each old claim (010 as well).
- A session started in a git worktree was reported as that temporary folder
  ([011](../../changes/011-worktrees/proposal.md)).

- A search with 1,924 matches gave the first 60 by file name, 47 of them from two files, and did not say where the others
  were ([020](../../changes/020-say-what-was-left-out/proposal.md)). The repositories in the exams have 45 files, so there a
  search is hardly ever cut, and neither exam could show this.

**Not mended:** in the draft that could not be used, the check took the record that was asked about for another one of nearly the
same name, and said it had found no separate one. There is one. We thought the search was to blame, mended it and asked
again: the same mistake. So that was not the cause, or not all of it.

With change 021 the third try got it right. **What that shows:** the mistake does not come every time, and this version
can get that question right in a repository of this size. **What it does not show:** that the new search mended it. The
new part, the list of files by their name, never named that record, and the check never opened it. That upper and lower
case are now the same may have helped, or change 020, or luck: even with nothing changed, a program that is right one time
in three gives wrong, wrong, right about one time in seven. What the first two tries looked up was deleted with their
temporary folder, so why they went wrong can no longer be found out. From now on the record of such a try is kept.

**Not mended either:** advice in a draft that does not say what depends on the thing it would change. The owner has to
notice it before sending.

There was no secret in the sessions of these three tries, so the masking was not tried again.

## Tests at each merge into main

No model is called here. Skipped are the tests with nothing to check on that machine: four about a real Mac or systemd,
three about settings that its git does not act on. The `service` workflow tries the real background service on GitHub's
machines. The pull requests of the first two days were in the private repository.

| When | Merged | Code tested | Passed | Skipped | Failed |
|---|---|---|---|---|---|
| 12-23 02:01 | PR 1 to 6 | c051fee, on main | 243 | 7 | 0 |
| 12-23 03:56 | PR 7 to 9 | 0663c62, a fresh copy, just before merging | 403 | 7 | 0 |
| 12-23 04:01 | PR 7 to 9 | 2577def, on main | 403 | 7 | 0 |
| 12-26 | everything, published as one commit | a fresh copy, just before publishing, on Python 3.13 and on 3.14 | 1,135 | 7 | 0 |
| 12-26 05:17 | the same | 5c99934, on main, by GitHub on Python 3.14 | 1,137 | 4 | **1** |
| 12-27 08:21 | public PR 1, the mended test | 236e3c6, on main, by GitHub on Python 3.12, 3.13 and 3.14 | 1,138 | 4 | 0 |
| 12-27 11:24 | public PR 2, change 019 and both exams | 122d704, on main, by GitHub on the same three | 1,186 | 4 | 0 |
| 12-27 11:29 | the same | 122d704, a fresh copy of main, on Python 3.13 | 1,183 | 7 | 0 |
| 12-27 22:17 | public PR 3 and 4, changes 020 and 021 | 6218985, on main, by GitHub on the same three | 1,346 | 4 | 0 |
| 12-27 22:20 | the same | 6218985, a fresh copy of main, on Python 3.13 | 1,343 | 7 | 0 |
| 12-27 23:15 | public PR 5, the name written "Backread" | f8c1735, on main, by GitHub on the same three | 1,346 | 4 | 0 |
| 12-27, before 23:21 | the same | f8c1735, a fresh copy of main, on Python 3.13 | 1,343 | 7 | 0 |

The one failure is in a test, not in Backread. `test_whoever_reads_it_may_stop_reading` reads one line of 96 KB and
hangs up, and counted on the rest not fitting into the pipe. Python 3.14 reads ahead as much as the pipe holds, 64 KB, when
Backread is quicker than the test, and then the rest does fit. With a pause that lets Backread be quicker, the old test
failed 266 times out of 266 on 3.14 and never on 3.13; the test that reads one byte failed on neither. The run on 3.13
passed, and the one on 3.12 was stopped because of the failure; now each runs to its end.

## Tests at each change on the way to "done"

The list is [changes/README.md](../../changes/README.md). No model is called. Each change was reviewed by a separate AI
session that had not written it; what it found is in the change's folder. "Broken on
purpose": one line of the change is broken, the tests run, and somebody should notice. What nobody noticed got a test.

| When (UTC) | Change | Passed | Skipped | Failed | New tests that failed before the code was there | Broken on purpose | Not noticed at first |
|---|---|---|---|---|---|---|---|
| 12-24 02:11 | 011 where a session worked | 421 | 7 | 0 | 8 of 8 | 21 | 2 |
| 12-24 03:20 | 012 the first hour | 472 | 7 | 0 | 32 of 33 | 29 | 11, one of them code that was not needed |
| 12-24 03:57 | 013 what is seen is what goes out | 534 | 7 | 0 | all: the file did not load | 33 | 12, one of them code that was not needed |
| 12-24 04:26 | 014 which now, and orders in the code | 618 | 8 | 0 | all: the file did not load | 34, after the review | 14, one of them code that was not needed |
| 12-24 05:01 | 015 what did not work out can be tried again | 667 | 8 | 0 | 23 of 27 | 41, after the review | 18, one of them code that was not needed |
| 12-24 05:39 | 016 what waits, and cards that say what became of it | 741 | 8 | 0 | 37 of 41 | 43, after the review | 24, one of them code that was not needed; one more changes nothing that can be seen, and stays |
| 12-24 06:58 | 017 what breaks is said in a sentence | 884 | 9 | 0 | all: the file did not load | 80, after the review | 16, two of them code that was not needed |
| 12-24 16:29 | 018 the whole code, broken place by place | 1,135 | 7 | 0 | those for the faults it found; the others are for code that was there | 7,975, and 202 in SQL | [see below](#018-the-whole-code-broken-place-by-place) |
| 12-27 09:49 | 019 the look over the list | 1,183 | 7 | 0 | all: the file did not load | 93, 39 of them after the review | 25, six of them code that was not needed |
| 12-27 11:04 | 020 what is left out is said | 1,212 | 7 | 0 | all: the file did not load | 91, 43 of them after the review | 15, two of them code that was not needed; two change nothing that can be seen, and stay |
| 12-27 11:47 and 12:09 | 021 not found is not gone, before and after the review | 1,262 and 1,325 | 7 | **2**, both times the same | all: the file did not load | | |
| 12-27 12:33 | the same, with the tests for what was broken | 1,343 | 7 | 0 | | 77, after the review | 25, four of them code that was not needed; two change nothing that can be seen, and stay |
| 12-27, before 22:58 | 022 what advice would touch, before the review | 1,513 | 7 | 0 | all: the file did not load | | |
| 12-28 00:59 | the same, rewritten after the review | 1,831 | 7 | 0 | | 877, every place in the new code | 179. After more tests and less code 67 of 870; those change nothing that can be seen, or only how long it takes |

The two failures of 021 are in how the tests were started, not in Backread. They press Ctrl-C, and a shell that starts something in the
background has it ignore Ctrl-C. In the foreground both pass.

The skipped test that is new in 014 is about a filter that a repository's settings name. Git on this machine never runs
one; on GitHub's machines it does, and there the test counts.

015 also had a random test, written by the session that reviewed it: twelve questions, one thread that looks, two that send, four that press
buttons at random, and the process dying at random in between. In 48 runs on the first version and 24 on the mended one no
reply went out twice, unapproved, or after "never sent", and none vanished without a word. With the lock around telling the
owner taken out, it failed three times out of three.

017 began by breaking things for real: 27 commands over nine kinds of damage. Before, 12 ended in a traceback; now none. On
a disk of 900 KB that was filled and then given room again, two of the nine never got well before; now all do. The review
found that the first version had made something worse: it opened and closed the database file by itself, which drops the
locks that other threads of the same program hold. A test as busy as the background service damaged a database within
seconds; on the mended version the same test ends with the database whole. None of the tests we had put two threads on one
file.

**What went wrong with the testing itself:** the script that breaks lines first had no run with nothing broken. Twice that
run failed by itself, once because a test counted on the folder it was started in, and once because six runs at a time were
too slow for the time limit. Every break then looks noticed. It now starts with that run and says how it ended.
In 017 it happened a third time, and the run said so: started in the background, a shell tells programs to ignore Ctrl-C,
and the tests of Ctrl-C failed. The breaks were repeated. Two of them went unnoticed only because this machine tells Python
to print every line at once; the test now does it both ways.

### 018: the whole code, broken place by place

A program ([mutmut](https://mutmut.readthedocs.io/) 3.10, settings in `pyproject.toml`) makes one change in one function,
like `<` into `<=` or an argument into `None`. Then the tests run that go through this very line, found by noting once for
every test which lines it runs, also in the programs it starts. If one fails, or never ends, the change was noticed. What
picks the tests this way is not in the repository. The command in `pyproject.toml` lets mutmut pick them, which notices less.

It does not touch constants and patterns outside functions, and by our setting neither words in a string nor `eval*.py`,
which measures. SQL is words in a string. So its 202 conditions, orders and fixed values were broken by a small program of
our own, which is not in the repository.

| Count | Places | Noticed | Not noticed, at most |
|---|---|---|---|
| The first one, without the commands (`cli.py`), and with the first of the mistakes below in it | 6,326 | 5,244 | 1,082 (17%) |
| The last one, with the final code | 7,975 | 7,537, of them 70 because the tests never ended | 438 (5.5%), of them 7 that no test runs |
| SQL, the first | 202 | 153 | 49 |
| SQL, the last | 202 | 184 | 18 |

The last count is not one run from nothing. A place that was noticed before, in a function that has not changed since, keeps
its result. A place that was not noticed met the tests again that are new or were changed.

**What was done with those that nobody noticed.** At first many were put down to the time limit: 324 of them had tests that
had no turn yet. So 40 of these were drawn by lot and met every test. 9 were noticed then, 31 were not, and two of the 31
mattered: nothing noticed when a look forgot which past session it should begin with, or when a warning about orders in the
code never reached the owner. After that all of them were read one by one, twice, without that excuse. Meanwhile the tests
went from 1,085 to 1,135, those for the third review included. What is left changes nothing the owner sees, or very
little: a limit that is one off, an option of git that makes no difference in the versions here, an order that is the same
anyway, the text of an error that only a programmer can cause.

There is no number that has to be reached, on purpose. With one, tests get written for the number.

**What went wrong with it.** Ten things, and each time the numbers looked fine at first:

- The programs were started in the background, where a shell tells them to ignore Ctrl-C. Two tests of Ctrl-C failed.
- One test had a process number in its name, so the program did not find it again.
- Broken code wrote run logs into its own copy, and a test that counts them failed from then on.
- To save time each function first met only some of its tests. That shortened list was then read as the whole one, and new
  runs added to it. A third of the code looked as if hardly a test went through it. The list was made again from nothing.
- Tests that start a program of their own started the whole one, not the broken one. Nothing that was broken there was
  noticed.
- The program counts a test for a function also when it only goes through something that calls it. With a time limit, the
  tests that really run the line had no turn. That is why they are now chosen by line.
- While the SQL was being broken, one of the tests was changed and failed by itself. From then on everything looked
  noticed. It now works on a copy that nobody changes, and starts with a run in which nothing is broken.
- One test counted on being faster than the program it starts, and now and then failed by itself. A control run with nothing
  broken showed it. The test was mended, and the 162 places that it could have made look noticed were done again: 5 of them
  had not been.
- A program started with `python -m` calls its own file `__main__`, not by its name, so what was broken in that file did not
  count there. With that mended, 63 places in the commands were done again, and 22 of them were noticed.
- The last count said that no test runs 20 places. Tried by hand, at least two of them were noticed all along. The others had
  no test, among them that Slack may be away when the service starts. 13 of the 20 are noticed now.

Meeting every test that runs the line would take many hours, so each place got a limit. A place that counts as not noticed
may still be noticed by a test that had no turn: the number is the most it can be.

### 014: lines that read like orders to an assistant

No model is asked; these are patterns in code. The lines were written by separate AI sessions that had not seen them.

| Lines | Orders noticed | Ordinary lines flagged | |
|---|---|---|---|
| [first set](../../evals/orders-tuned.txt), before it was used | 12 of 30 | 2 of 30 | |
| the same, after the patterns were changed because of it | 27 of 30 | 2 of 30 | no score: seen before |
| [second set](../../evals/orders-unseen.txt), run once | **17 of 40** (29–58%) | 0 of 40 (0–9%) | |

Nothing was changed after the second set. In 1.17 million lines of code that is not about assistants, no line was flagged;
the patterns had been corrected on a part of those lines before.

### 022: sentences that tell somebody to change something

No model is asked here either. One AI session that had not seen the rules wrote 160 sentences, half of them advice, half
English, and most of the plain ones with a word like "delete" in them. They were split at random.

| Sentences | Advice noticed | Plain ones taken for advice | |
|---|---|---|---|
| [first half](../../evals/advice-tuned.txt) | 40 of 40 | 0 of 40 | no score: the rules were written with these |
| [second half](../../evals/advice-unseen.txt), the first time, on 12-27 at 22:46 | **28 of 40** (55–82%): 16 of 20 English, 12 of 20 Chinese | 0 of 40 (0–9%) | goal, set before: at least 28, and at most 4 |
| the second half again, at 23:31, with the rules as they were after the review | 29 of 40: 17 of 20 English, 12 of 20 Chinese | 0 of 40 | no score: it was run before. It only says that the new rules are not worse |
| and on 12-28 at 00:18, with more Chinese verbs | 30 of 40: 17 of 20 English, 13 of 20 Chinese | 0 of 40 | no score either, and it will not be run again |

The rules were changed because of other sentences, not because of this half: nobody has looked at which ones were missed. The
others are the reviewer's, and 40 new Chinese ones of advice, of which the rules noticed only 17. With the verbs in those
added they notice all 40, and in the second half still only one more. Rules that go by words miss what is said in others.

**Who loads a file.** The lines are read by rules, so they were compared with Python's own parser:

| Code | Names in imports | Missed | More than the parser says |
|---|---|---|---|
| the 2,270 Python files of a repository of 27,561 files | 18,755 | 0 | 6, all in strings that hold code |
| Backread itself, 85 files; this one is also a test | 2,023 | 0 | 2, the same |

The first try missed 68 of the 18,755: a list of names that begins with a comment. For the 40 files of that repository's main
package, all 375 places that import one of them are found.

**Runs of everything that failed on the way there**, one test each time, mended before the change was committed:

- 008: `BG_5`. A sentence about finding no past session had been reworded in one place only. The old words are back.
- 013: six at once. Older tests asked for "no longer open" where the owner now hears what really became of the draft, and
  for true or false where there is now a reason.
- 019: a test of `forget` failed now and then, for a fault of Backread and not of the test: when another process had just
  written the index anew, `forget` stopped with "no such table: sessions", about once in 80 times when two ran at once.
  It is in the published 0.1.0 as well.
- 019, on GitHub: one test waited for ten minutes and failed. It counts how often the program looks at the clock, and a
  thread left over from another test looked too. With such a thread it failed 3 times out of 3, and since it counts only
  its own looks it passed 5 out of 5.
- 010: `CL_5`. The line that names the repository came between "no past session" and the sessions offered instead.
