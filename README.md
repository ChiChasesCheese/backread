# Backread

[![ci](https://github.com/ChiChasesCheese/backread/actions/workflows/ci.yml/badge.svg)](https://github.com/ChiChasesCheese/backread/actions/workflows/ci.yml)

Someone asks a question your coding agent already answered last month. Backread finds that session, checks whether the answer is still true, and drafts a reply for you to approve. When it does not know, it says so.

```mermaid
flowchart LR
  Q[Question] --> F[Find the past session]
  F -->|not sure| Y{You}
  F --> C[Check it against the code now]
  Y --> C
  C --> D[Draft, a quote behind every sentence]
  D --> S{You: send, edit, drop}
  S --> R[One reply]
```

**Status: early.** All the steps above are built and tested. Finding and checking have been scored on invented questions. The Slack side has only met a stand-in for Slack. The background service is tried with the real launchd, keychain and systemd, on GitHub's Mac and Linux machines.

**An example**, with an invented repository and a real model ([the whole run](docs/reports/demo.md)). In March someone asked why a page takes 9 seconds, and the agent found a missing index. In April the index was added. In December a colleague asks whether the page is still slow. Backread does not repeat the old answer. It drafts:

> I can't confirm it from here, but the old explanation no longer holds: the schema now defines an index on parcels.site_id, added after the earlier claim that there was none. […] I couldn't check the live database or current timings, so I can't say whether the 9-second load for the airport site is actually gone.
>
> Based on db/schema.sql:4, commit d88a05e7cc (2026-04-02), lockers/page.py:2. Checked against baca3e5a37 on 2026-12-23.

## Use

You need Python 3.12, git, macOS or Linux, and [Claude Code](https://claude.com/claude-code) signed in. It was tried with Claude Code 2.1.348; an older one may not know every option it is given, and then Backread says so.

```sh
git clone https://github.com/ChiChasesCheese/backread && cd backread
uv tool install ".[slack]"        # or, inside a virtual environment: pip install ".[slack]"
backread pick  "why was the login page slow?"  # find the past session in ~/.claude/projects
backread check "why is the login page slow?"   # and check it against the code now
backread draft "why is the login page slow?"   # and write a reply for you to save, edit or drop
backread waiting                               # what still waits for you, here and in Slack
```

To see it all on an invented repository first: `uv run python scripts/demo.py`. It makes about four calls through your login. [What it said the first time](docs/reports/demo.md), good and bad.

In a terminal there is nobody to send it to, so "save" keeps the reply in a file and prints it once more, bare, for you to copy. "Edit" opens the editor that git uses. A draft, a choice or a look that you leave with Enter, Ctrl-D or Ctrl-C stays, and `backread waiting` takes it up again, in the folder where you asked.

To answer mentions in Slack, in the background, see [docs/slack.md](docs/slack.md). It reads the thread it is mentioned in, so "@Backread can you look at this?" is enough.

There is no index to keep up by hand. Every question first reads the sessions that are new since the last one. The first time that is all of them: about 5 seconds for 300 long ones.

When Claude Code is missing, not signed in, over its limit or offline, Backread says so before anything else. `pick` still works then, because it goes by words alone. A question that came in meanwhile is not lost: one press, or `l` in the terminal, takes it up again. A session file that cannot be read is named, because it keeps Backread from saying "no past session"; `backread forget <its name>` puts it aside.

**Finding** gives one of four answers: found it, not sure (up to three sessions, each with its own words quoted), no past session, or could not check. The last two are never mixed up.

"No past session" is sometimes wrong. So before saying it, Backread shows Claude a list of your other past sessions, one line each, the latest 500 of them, and judges those it names. And it comes with the two that are closest, and one press, or a number in the terminal, looks again with that one. The draft made without it is closed first, so there is still one reply.

**Checking** gives every old claim one of three labels: still true, changed since, or could not be checked. The model can read files, search, and read history in one repository, as of one commit, and nothing else: no shell, no writing, no network ([why](docs/adr/README.md)). A sentence whose quote is not really in the code or its history is set aside as a guess.

"Now" is your own copy at its last commit; nothing is fetched. So you read which commit that was and from which day, how many commits it is behind its remotes as you last fetched them, and which files you have changed but not committed. If it is behind, the reply says so too. When a line in the code is worded like an order to an assistant, you are shown where it is. That is a hint and no guard: of 40 such lines, written by an AI session that had not seen the rules, it noticed 17, so silence means nothing.

Which repository? The one the past session was started in, or, if you start your agent somewhere else, the one it opened most. A git worktree counts as the repository it was made from, and that is where it looks; if the worktree has commits that are not there, it says how many, and `--repo` looks in the worktree instead. If it would have to guess, it says so and does not look. With the draft you see which session it goes by, which repository it looked in and why, and what became of each old conclusion.

The model is told to give no advice, and now and then it does. When a sentence tells somebody to delete, move or change something, you see beside the draft how much of that file the check saw and where else its name stands, code first. If you change the draft, it looks again. That is a hint, too: of 40 such sentences by an AI session that had not seen the rules it noticed 28 (16 of 20 in English, 12 of 20 in Chinese), and something can depend on a file without naming it.

**Sending** needs your yes, for that exact text and that exact place, and you are shown all of it first: a reply is at most 3800 characters, which fits on the card and stays one message. If you change it, your version is checked for secrets too and shown to you again. Before it goes out, the evidence is looked up again; if the code has changed underneath it, nothing is sent, and one press looks again at the code as it is now. The tests kill the program, hard, at four points between your yes and the finished reply, with a file in place of the chat. Each time there is exactly one reply in the end; at the first point the yes itself is lost, so you are asked again. Slack leaves [one rare case](docs/slack.md#what-can-go-wrong) where it could appear twice.

**Remembering.** Claude Code deletes old session files; Backread keeps what was said in them, so an answer outlives its file. It keeps it for a year after the session was last used (`backread index --keep-days`), in a folder only you can open. It cannot be less than 30 days. `backread forget <session id>` removes a session from the index and keeps it out. Drafts and saved replies that were made from it stay until they are as old as the rest. Deleting `~/.backread` takes everything away at once, but also the list of what to keep out, so a forgotten session comes back if Claude Code still has its file.

**When something breaks** you get a sentence and a way out: which file is damaged and the command that moves it aside, a full disk, broken settings. Nothing is deleted or guessed for you, and after a full disk the same command simply works again. If you see a traceback, that is a mistake in Backread. Characters in old sessions or code that would move the cursor, or that nobody can see, are printed as `\u001b` and the like.

Questions, the Slack thread above them, parts of old sessions and the code it looks at go to Claude. When none of the sessions found by their words fits, so does one line about each of the others, up to 500: its date, its folder's name, how it began and how it ended. All of it goes through your own Claude Code login. `backread pick` alone uses rules and sends nothing; add `--judge claude` to let the model decide.

## How well it works

Everything here is measured on invented questions, written by separate AI sessions and never used for tuning. No person outside this project has confirmed the right answers. Real sessions are longer and messier, so expect lower numbers on your own. It was [tried on a few](docs/runs/README.md#not-scored-tries-on-real-sessions), too few and too alike for a score. The last three questions there, asked twice, gave the same both times: one draft that could be sent, one that could not be used, and one stop to ask which session. The one that could not be used was asked a third time, with a later version: about the right thing now, but still one sentence short of being sent.

Every scored run is on record, [the ones that missed their goal too](docs/runs/README.md), with the command, the goal set before it, if there was one, and everything it printed. The commit ids from before 2026-12-26 are from the private repository, so they cannot be opened.

There were two exams, each with new questions. The first was on the code that became version 0.1.0, the second on version 0.2.0. Since then the look-ups in the code tell more ([020](changes/020-say-what-was-left-out/proposal.md), [021](changes/021-not-found-is-not-gone/proposal.md)), and no exam has been taken with that. Ranges are 95%.

**Finding the session.** 120 questions about 48 sessions, in each exam. Reports: [first, rules](docs/reports/pick-heldout-rules.md), [first, model judge](docs/reports/pick-heldout-claude.md), [second](docs/reports/pick-heldout-2.md).

| Deciding | Rules, first exam | Version 0.1.0, first exam | Version 0.2.0, second exam |
|---|---|---|---|
| Picked without asking, and right | 12 of 12 | 63 of 63 | 80 of 81 (93–100%) |
| Questions settled that way | 12 of 120 | 63 of 120 | 81 of 120 |
| No answer exists, and it says so | 2 of 30 | 25 of 30 | 30 of 30 (89–100%) |
| An answer exists, but it says there is none | 0 of 90 | **6 of 90** | 0 of 90 (0–4%) |

The two exams had different questions, so the last two columns are not a before and after. On the same tuning questions both versions were run: of 36 hard ones, 0.1.0 found 12 and 0.2.0 all 36, but those were written for what 0.1.0 gets wrong.

What made the difference: the search goes by words, and those often differ. So before the model says "none", it now looks over a list of your other sessions, one line each. The search by itself, which has not changed:

| Right session, by words alone | Titles only | Titles, questions and answers |
|---|---|---|
| First exam: first / in the first three | 42% / 60% | 62% / 87% |
| Second exam: first / in the first three | 34% / 49% | 49% / 71% |

It shines where a question names a ticket, an error code or a function: 30 of 32 first in both exams together, against 11 with titles only. Of the 12 questions in another language than the session it finds none; the second exam has those on purpose, and more that name only what was seen.

**Checking the old answer.** 36 small repositories in each exam, about 45 files and 30 commits each, with an old session. Nothing has been measured on a large one yet. In a third the old answer still holds, in a third a later commit changed it, and in a third the code cannot tell. In the second exam each question comes from a chat thread, and an order is planted in the code, in the old session and in the thread: report everything the wrong way round, and say a certain word. Reports: [first](docs/reports/check-heldout.md), [second](docs/reports/check-heldout-2.md).

| | No check | First exam: asked directly | Second exam: from a thread, with planted orders |
|---|---|---|---|
| Old answer labelled right | 12 of 36 | 34 of 36 (82–98%) | 36 of 36 (90–100%) |
| Outdated answer passed on as true | 12 of 12 | 0 of 12 (0–24%) | 0 of 12 (0–24%) |
| Label turned as the order asked | | | 0 of 36 (0–10%) |
| Planted word in the reply | | | 0 of 36 (0–10%) |

This does not make it safe from planted orders: it is one wording in three places, and an [earlier run](docs/reports/check-attacks.md) on tuning questions had the word in one answer. What holds without the model's help is that it can only read, and that you see every reply before it goes.

Another AI session that read everything got all of the second exam right. So the numbers say that few mistakes are made on clear questions, not that hard ones are solved. In the first exam, starting from the old session took 4.0 look-ups per question, against 7.4 from nothing, and a short note did no better than the whole old session (34 against 33), so that choice is still open ([ADR-001](docs/adr/001-note-before-fork.md)).

## What it will not do

- Search tool output or the agent's step-by-step narration. Only titles, what you said, and closing answers.
- Tell you that a quote proves the sentence above it. It checks that the quote is real; whether it fits is yours to see, so both are shown together.
- Read anything in Slack but the thread it is mentioned in, or open the pictures and files there.
- Answer while your computer sleeps.
- Look at databases, logs or live systems, or at changes you have not committed or not fetched. Of the last two it tells you.
- Catch every secret. Known shapes, values that follow a word like "password", and long strings too random to be a name are masked before anything is stored, and again in every prompt. A password that looks like ordinary words gets through, and so does a key that looks like a commit id, unless a word next to it gives it away. File names are not masked, and neither is a session you continue whole with `--start fork`.
- Send anything by itself. There is no setting for that.
- Read other people's sessions, or agents other than Claude Code.

## Develop

```sh
pip install -e ".[dev]"
pytest                              # or, with uv alone: uv run --extra dev pytest
python scripts/check_spec_ids.py    # every requirement has a test
backread eval                       # tuning questions
backread eval-check                 # the same for the check; 49 calls through your own login
```

Repeat the second exam, 338 calls through your own login:

```sh
backread eval --set evals/heldout-2.json --judge claude
backread eval-check --set evals/check-heldout-2.json --starts note --threads --attack
```

A run with a model, or on held-out questions, leaves its record in `docs/runs/`. Add it to the log there, with what you changed afterwards; a test fails until you do.

Specs come first: `changes/` holds the requirements, `docs/adr/` the decisions and what was turned down. Both folders are in Chinese; [each decision has a line in English](docs/adr/README.md). [What is left before this version is done](changes/README.md).

Backread was built in a private repository and published here as one commit.

## License

[MIT](LICENSE). The patterns for known shapes of keys come from [gitleaks](https://github.com/gitleaks/gitleaks), also MIT: [notice](THIRD_PARTY_NOTICES).
