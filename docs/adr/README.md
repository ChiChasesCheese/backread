# Decisions

The pages are in Chinese. In English, one line each:

| | Decided | Instead of |
|---|---|---|
| [001](001-note-before-fork.md) | Start the check from a one-page note about the old session, in which every claim carries its quote. In our own test it did no better than the whole session, only no worse. | continuing the whole old session, or starting from nothing |
| [002](002-four-outcomes.md) | Four outcomes: found, not sure, none, could not look. A broken index must never read as "nobody asked this before". | always giving the closest one, or raising an error |
| [003](003-one-process-sqlite.md) | One process and one SQLite file on your own machine. | LangGraph, Temporal, Postgres or a vector database, each with the point at which to look again |
| [004](004-model-judges-code-decides.md) | The model judges each candidate; the code only accepts a "yes" whose quote is really in that session. | a higher score limit or vector search, neither of which can say "none", or trusting the model's word |
| [005](005-probes-not-bash.md) | The model gets four read-only look-ups. | Bash with a list of allowed commands, which has been got round before; a container; Claude Code's own file tools, which reach outside the repository |
| [006](006-thread-becomes-one-question.md) | A chat thread is first turned into one question that stands by itself, and only that goes on. | giving the whole thread to every step, or reading only its first message |
| [007](007-tasks-stay-in-the-repo.md) | Tasks stay in `changes/*/tasks.md`, next to the code. | beads, a task database, tried here against conditions written down beforehand |
| [008](008-look-over-the-list.md) | Before "no past session", the model looks over a list of the others, one line each, up to 500. | vector search, which needs one more model and index and still only says "closest"; looking at the list every time |
