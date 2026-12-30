# Decision: how the workers read the change feed

**Status:** DECIDED 2026-12-29 by the nthlayer-workers lane (decide, don't
block), for opensrm-iibu and opensrm-ace3 (batch opensrm-emlf.3). It carries
out item 2 of `workers-event-triggered-reconcilers.md` and departs from it in
two places, both named below. Rob reverses by reading.

## Context

Item 2 says that correlate, respond and learn keep a `seq` cursor, wake when
the feed returns rows, and resync slowly from current state. Reading the three
modules showed what each one loses today, and what waking would do to it:

| Module | Reads now | What it can lose |
|---|---|---|
| correlate (session) | verdicts after a timestamp, newest 100 per type; newest 100 assessments per kind | the oldest of a burst over 100 |
| respond | newest 100 snapshots after a timestamp, newest 100 breaches after another | the same, and a snapshot stored after a later-stamped one |
| learn.retrospective | newest 100 snapshots after a timestamp | the same |
| learn.outcome | every verdict, oldest first, as it passes one hour and again seven days of age | nothing |

Core 5.7.0 returns each feed row's record (`include=record`), and
nthlayer-common 6.7.0 reads it (`iter_events(records=True)`).

## Decision

1. **One reader, `ChangeFeed`, shared by the three modules that lose rows.** It
   returns each new record of the types a module names, once, in `seq` order,
   and gives the module one value to keep in `component_state`.
2. **List, then follow**, as a Kubernetes informer does. The reader notes core's
   `last_seq`, lists the newest records, then follows the feed from that `seq`.
   One path serves four cases: the first run, an upgrade from a timestamp
   cursor, a replaced store, and the resync.
3. **The resync** repeats the list every five minutes, and at once after a
   restart. It covers records created since the last one, less three minutes for
   late arrivals. Records already read are known by id. It finds what a `seq`
   cursor cannot: rows a restored store wrote under numbers the cursor had
   already passed.
4. **Old cursors are carried over.** A saved timestamp cursor becomes the point
   the first list starts from, and the ids saved with it stay known.
5. **A cursor ahead of the feed (opensrm-ace3)** is read a second time, because
   core can report `last_seq` 0 on a database error (opensrm-ja4ai). If it is
   still ahead, the reader logs it and starts again at step 2. It does not
   replay from 0: that would read the store's whole history as new.
6. **A core that cannot serve the feed with records** (before 5.7.0) is read by
   list every cycle, as now, with one warning. So neither side has to be
   upgraded first, and the change is not breaking.
7. **An open correlate window holds the saved cursor back** to before its first
   event, because windows are saved without their events.
8. **respond keeps the breaches it has read** until each is old enough for the
   fallback. A snapshot always follows its breaches in the feed, so when one
   arrives its breaches are dropped, with no list of snapshots to search.

## Added in the gate (2026-12-29)

The edge-cases reviews asked what happens when core answers one of the two
reads and not the other. One stored record that core cannot send is enough: a
record nested too deep fails every feed page that holds it, and one NaN fails
every list. None of this may stop a module for good, so neither read waits for
the other without a limit. The choices were in the opensrm-iibu notes only.

9. **A cursor is given up when the feed keeps failing** for 30 seconds while
   core still lists. The reader lists, then follows from the newest row, and
   logs `feed_cursor_given_up`. Keeping the cursor would let one record stop
   correlate, respond and learn. Cost: with more than 1000 records of one type
   waiting, the older ones are missed, as before 9.1. If core does not list
   either, the cursor is kept.
10. **A type that cannot be listed is followed unlisted.** After 30 seconds the
    reader follows the feed from its end as it was when the wait began, and
    goes on trying the list. A cursor whose feed and one list both fail is
    kept for up to an hour.
11. **On a core with no feed, a failing list is shortened.** After 15 minutes
    the type is cut to its newest 100 records from the last 15 minutes
    (`feed_list_shortened`). Only a 500 from core counts towards the 15
    minutes: any other failure begins them again, since it says nothing about
    a record. They are not saved, so a restart begins them again too.
12. **A request that raises is made once more**, because core closes the
    connection after a 500 it did not handle.
13. **respond's breach fallback does not wait for a failing snapshot list.** A
    second incident is safer than none.

## Departures from item 2

- **Only respond is woken by the feed**, by a correlation snapshot or an
  approval. The interval still runs its time-based steps.
  - *correlate* closes a window as soon as it reads a breach. Woken by a
    breach's first row, it would close before that breach's neighbours landed,
    and one incident would become several. Its 10-second interval is what
    groups them, and stays.
  - *learn.retrospective* writes once an incident has been quiet for ten
    minutes. Waking sooner changes nothing and rereads every pending chain.
- **learn.outcome does not read the feed.** It acts when a verdict reaches an
  age, which no new row announces, and its sweeps already page through every
  verdict oldest first.

## Rejected

- **Replaying the feed from 0** on a first run or a replaced store: up to a
  year of breaches would open incidents.
- **Resetting to `last_seq` alone**: skips whatever landed since the last read.
- **Waking correlate after a settling delay**: a delay long enough to group a
  burst is about the interval it would replace.
- **Requiring core 5.7.0**: a breaking release for a case the list covers.

## Limits

- A list holds the newest 1000 records of a type (100 on a first run, as
  before). Past that the reader warns (`feed_list_truncated`). This matters
  only to an upgrade, a replaced store or an old core: otherwise the feed has
  the rest.
- A record the feed missed is found only if its `created_at` falls inside the
  resync's span.
- If core reports `last_seq` 0 twice running (opensrm-ja4ai) while a type
  cannot be listed, that type's rows before the new cursor are missed.

## Unwinds when

- correlate groups breaches by something other than arrival within an interval:
  then it can be woken too.
