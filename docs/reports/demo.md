# The whole chain, once, with a real model

`python scripts/demo.py --send`, on 2026-12-22 at commit 671eac4, with sonnet, on a computer signed in to Claude Code.
The repository, the old session and the question are invented. The reply goes to a file, not to a chat.

**March:** "The locker page takes 9 seconds for the airport site. Why?" The answer was that `db/schema.sql` defines no
index on `parcels.site_id`. An index was added in April.

**December:** "Is the parcel locker page still slow for big sites? Someone asked me again."

The draft, as it was written:

> I can't confirm it from here, but the old explanation no longer holds: the schema now defines an index on
> parcels.site_id, added after the earlier claim that there was none. The page query still filters only by site_id, so
> it can use that parcels_site index instead of scanning the whole table. I couldn't check the live database or current
> timings, so I can't say whether the 9-second load for the airport site is actually gone.
>
> Based on db/schema.sql:4, commit d88a05e7cc (2026-04-02), lockers/page.py:2. Checked against baca3e5a37 on
> 2026-12-23.

With `--send` the script answers in the person's place, so nobody read this draft before it went out. It was written to
the thread once. [Everything it printed](../runs/2026-12-23T0025Z-demo/output.txt).

## What was good

It did not repeat the old answer. It found the commit that made it out of date, and it said what the code cannot show.

## What was not

- **It was not sure about the only past session there was.** The judge wrote that the session "doesn't say whether it's
  still slow now". That is not the judge's question: whether an old answer still holds is checked in the next step. So it
  asked which one was meant, and the script pressed 1. Changing the judge's instructions makes a new version, which needs new exam questions, so this
  waits for the next version of the pick (change 001).
- **It said "more than one past session could be meant" about one session.** Fixed.
- **The date was a day ahead,** because it was the day in UTC. Fixed: it is now the day where the owner is.

One run shows that the parts fit together. It is not a score.
