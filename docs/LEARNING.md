# Learning from our own posts

## Numbers
`analytics.metrics` reads CSV files and the official YouTube Analytics answer into snapshots over time.

| Count | Meaning | Where |
|---|---|---|
| `views` | a play started | own column |
| engaged views | YouTube: watched past the opening | `extra.engaged_views` |
| `qualified_views` | what a payer counts | own column, only from a column you name as such |

One column cannot serve two counts. Rounded numbers ("1.2K"), more qualified than plain views, reports that begin after the post went up, and unknown videos are refused or listed, never guessed. Importing a file twice changes nothing. `clipfactory import-metrics FILE --format FORMAT.json` does it; the format is a `CsvFormat` as JSON, for example
`{"name": "my sheet", "platform": "youtube", "url": "post_url", "captured_at": "date", "views": "views", "likes": "likes"}`. YouTube does not document the headings of its CSV export, so no ready-made mapping is claimed: write a `CsvFormat` for the file you have, or use the sheet `date, platform, post_url, views, qualified_views, engaged_views, likes, comments, shares, avg_watch_s`.

## Money
| State | Moves when |
|---|---|
| estimated | a submission is in and qualified views are known |
| pending | the campaign accepted it |
| approved | a person read the amount on the payer's page |
| received | a payout statement was imported (`operator reconcile --record`) or a person recorded one payment with its proof (`operator received`) |

`submissions.cross_check` lists where posts, submissions and the ledger disagree. `units.unit_costs` gives cost per clip, per human minute and per GPU hour. Calls that ran side by side count once, reviews nobody timed are said to be missing, and income counts only when received.

## Two kinds of evidence
**A test** is written down first (`learning.register`): a hypothesis, one thing that changes, at least 20 clips per version (30 by default), a stop date. `assign` draws the version by chance before the clip is posted. The plan cannot be edited. While it runs you see counts and no results, because looking early and stopping on a good day is how chance wins. Clips count for the version they were drawn for, even if something else was made.

**A pattern** is anything else in past posts. It never recommends a default; at most it says "worth a test". Good footage may simply have got a certain style. Recordings are the unit, not clips: forty clips of one lucky recording are one piece of luck. Below 20 clips from 5 recordings the table says "too few to say".

Ranges in patterns are pulled towards the average by as much as the data are thin (partial pooling; Gelman et al., *Bayesian Data Analysis*, 5.4). In our simulation of six styles with small true effects this more than halved the squared error on the apparent winner (`test_stats.py`).

**How big a test must be.** With an assumed spread of 1.3 in log views, 30 clips per version usually notice a difference of 2.6 times, 100 of 1.7 times, 400 of 1.3 times. Most real effects of a caption style are smaller. Expect "no clear difference", and prefer fewer, bolder tests. Replace 1.3 with our own number once there are posts.

## What changes by itself
Only this: a finished test with a clear winner may move that value's share by at most 5 percentage points from what a person set (`learning.nudge`). The limit is on the total distance, so ten tests move it no further than one. Everything larger is a sentence in the report for a person to act on.

`clipfactory report learning` shows what people's answers teach the selector (weights, edges) and how much is missing before it may teach anything.
`learning.report(store, platform="youtube")` prints the posts in plain words, tests first, patterns under the heading "not proof".

20 clips, 5 recordings, 5 points and the 25% window around "7 days old" are house rules.
