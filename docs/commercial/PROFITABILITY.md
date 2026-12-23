# Can it make money?

Research date 2026-12-23. ESTIMATE throughout: these are simulated ranges for a new, unknown, solo operation, not a forecast for any person. Inputs with sources: `data/financial_assumptions.json`. How they are used: `src/clipfactory/finance/`.

Rebuild every table on this page and in `docs/ECONOMICS.md` with one command (about 50 seconds):

```
python -m clipfactory.finance.profitability
```

<!-- table:stamp -->
Inputs `3a3d3749e110`, seed 7, 2,000 trials, 360 days. Cells are p10 / p50 / p90.
<!-- /table -->

How to read a cell: in 1 trial out of 10 the result is below the first number, half are below the middle, and 1 in 10 is above the last. "Received" is money that reached the bank. "Net cash" takes off money spent. "Net after time" also charges the operator's hours at $15 to $50, most likely $22, which is what buyers offered for this work.

## Answer

1. **Nothing here pays for its own time in a typical case.** No stream reaches that point within a year in half of the trials.
2. **Paid campaigns on new accounts (B) are a small lottery.** At 10 clips a day the middle result is about $170 received in 180 days for some 400 hours of work. The top tenth gets $4,300 or more. All of that gap is views.
3. **A clipping service on retainers (D) is the better bet, if anyone buys it.** The middle result is about $1,500 received by day 180, at about $8 an hour with selling time counted, or $19 an hour in a steady month with three clients. The sales rate behind it rests on one person's story.
4. **Platform ads (A) and revenue share (E) are $0 at small scale.** From 2027-02-01 YouTube pays nothing from the Shorts pool below 10M views in 90 days, and asks for 20M to join.
5. **More clips do not help.** Going from 10 to 100 a day adds about $10 a month in the middle case and 20 hours of work a day. Stay at 5 or fewer.
6. **Expect no money in the first 30 days** in any stream or scenario.

## Streams compared

<!-- table:headline -->
| Stream | Clips/day | Received by day 30 | Received by day 60 | Received by day 90 | Received by day 180 | Received per human hour, day 180 |
|---|---|---|---|---|---|---|
| A Own commentary channel, platform ads | 2 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $128 | $0.00 / $0.00 / $0.56 |
| B Paid campaigns, new accounts | 10 | $0 / $0 / $0 | $0 / $0 / $434 | $0 / $34 / $1,341 | $0 / $172 / $4,310 | $0.00 / $0.41 / $10.63 |
| C Streamer pays per view (if a deal is won) | 5 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $2 / $66 / $2,011 | $0.01 / $0.32 / $10.72 |
| C Streamer pays per clip (if a job is won) | 5 | $0 / $0 / $0 | $0 / $0 / $53 | $0 / $88 / $343 | $428 / $821 / $1,390 | $1.94 / $4.05 / $7.83 |
| D Clipping service, retainers | clients only | $0 / $0 / $0 | $0 / $0 / $160 | $0 / $115 / $866 | $0 / $1,544 / $4,642 | $0.00 / $7.82 / $18.15 |
| F Original-content factory, Shorts | 1 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0.00 / $0.00 / $0.00 |
<!-- /table -->

- C assumes the deal is already won. The chance of winning one is UNKNOWN, so do not rank C against B or D on this table.
- D assumes the offer can be sold at all, at 0.2 to 1.5 new clients a month. If nobody buys, D is $0 minus costs.
- E has no row: a revenue share needs a partner whose channel already passes the YouTube bar. See the next table.
- **Sponsorship and affiliate are not modelled.** The research found no commission rate, no click rate and no price for either at this size. Any number would be invented. Expect $0 until an audience exists.

## Monthly income by views

This asks only what a month of a given size would earn. It says nothing about how likely that month is.

<!-- table:views -->
| Earned in a month with | 10,000 views | 100,000 views | 500,000 views | 1,000,000 views | 5,000,000 views | 10,000,000 views | 50,000,000 views |
|---|---|---|---|---|---|---|---|
| A YouTube Shorts ads | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $1,113 / $1,735 / $2,453 | $5,567 / $8,676 / $12,266 |
| A TikTok Creator Rewards | $0 / $0 / $0 | $0 / $0 / $0 | $32 / $145 / $489 | $64 / $290 / $978 | $318 / $1,452 / $4,888 | $636 / $2,904 / $9,776 | $3,182 / $14,521 / $48,878 |
| B Paid campaigns, new accounts | $0 / $0 / $0 | $0 / $6 / $15 | $43 / $103 / $185 | $117 / $260 / $451 | $234 / $1,022 / $2,387 | $234 / $1,179 / $4,256 | $234 / $1,197 / $10,356 |
| C Streamer pays per view (if a deal is won) | $2 / $2 / $3 | $17 / $23 / $30 | $83 / $115 / $150 | $165 / $229 / $301 | $826 / $1,147 / $1,503 | $1,652 / $2,295 / $3,007 | $8,258 / $11,473 / $15,033 |
| E Revenue share on a creator's Shorts | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $182 / $338 / $540 | $363 / $677 / $1,080 | $1,815 / $3,384 / $5,401 |
| F Long-form YouTube, channel already accepted | $21 / $32 / $44 | $206 / $315 / $436 | $1,028 / $1,577 / $2,179 | $2,056 / $3,154 / $4,357 | $10,282 / $15,768 / $21,785 | $20,563 / $31,537 / $43,571 | $102,815 / $157,685 / $217,853 |
<!-- /table -->

- YouTube Shorts and revenue share jump from $0 at the view bar. At 5M views a month a channel has 15M in 90 days, which is enough to keep an existing place but not to join.
- TikTok and YouTube ad rows apply **only if the channel passes the originality review.** Plain clips do not, even with the owner's permission, so for them read $0.
- Campaign pay flattens near $1,200 because budgets run out: the median open campaign has $785 left and 41 creators in it. The high end is an operator who reaches many well-funded campaigns.
- Campaign rows spread the views over 10 clips a day on three platforms. At 10,000 views a month almost no post reaches the usual minimum.
- Long-form pays the most per view by far. A long-form view is also much harder to get, so do not read across rows as equal effort.

## Five scenarios

Paid campaigns at 10 clips a day. Each scenario fixes how well the accounts do and leaves everything else uncertain. A likelihood is given only where someone measured it, and then only for views.

<!-- table:scenarios -->
| Scenario | Views, month 1 | Received by day 30 | Received by day 60 | Received by day 90 | Received by day 180 | Net cash, day 180 | Net after time, day 180 | How likely |
|---|---|---|---|---|---|---|---|---|
| 1 Pessimistic: reach is cut | 16K / 31K / 57K | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $0 | -$826 / -$607 / -$437 | -$19,328 / -$12,032 / -$7,289 | Unknown. Nobody publishes the bottom of the distribution. Clips repeatedly judged unoriginal would land here. |
| 2 Low: under half the median reach | 51K / 97K / 178K | $0 / $0 / $0 | $0 / $0 / $0 | $0 / $0 / $30 | $0 / $25 / $128 | -$798 / -$565 / -$366 | -$19,300 / -$11,979 / -$7,258 | Unknown. |
| 3 Median account | 109K / 206K / 378K | $0 / $0 / $0 | $0 / $0 / $39 | $0 / $29 / $120 | $23 / $139 / $416 | -$728 / -$448 / -$126 | -$19,146 / -$11,839 / -$7,062 | About half of new accounts that keep posting do worse on views (viral.app, vendor data). That is a likelihood for views, not income. |
| 4 Strong: top tenth on views | 3.3M / 6.2M / 11.4M | $0 / $0 / $0 | $0 / $414 / $1,691 | $325 / $1,503 / $4,814 | $1,010 / $4,855 / $15,983 | $401 / $4,199 / $15,338 | -$14,755 / -$6,637 / $4,500 | About 1 in 10 on views (viral.app, vendor data, accounts that kept posting 20 or more videos). |
| 5 Exceptional: top reach, open budgets and a direct deal | 3.3M / 6.2M / 11.4M | $0 / $0 / $0 | $0 / $766 / $2,165 | $1,112 / $2,601 / $5,642 | $5,039 / $10,096 / $19,570 | $4,404 / $9,485 / $18,951 | -$10,401 / -$1,589 / $8,704 | Unknown. One set of interviews put about 1% of clippers above $1,000 a month (Reddit, anecdote). |
<!-- /table -->

No probability can honestly be put on the income column. The nearest evidence is an anecdote: under 5% of clippers above $100 a month and about 1% above $1,000 (`CLIPPING_INDUSTRY.md` S45, low confidence).

## How many clips a day

Paid campaigns, new accounts. "Late" is the average month over the last 90 days of the year.

<!-- table:volume -->
| Clips/day | Views a month, late | Received a month, late | Received per clip, day 180 | Human hours a day | Received per human hour | Net a month after time, late | Chance of needing over 2 h a day |
|---|---|---|---|---|---|---|---|
| 5 | 36K / 254K / 6.6M | $0 / $50 / $959 | $0.00 / $0.16 / $4.17 | 0.7 / 1.1 / 1.7 | $0.00 / $0.72 / $17.82 | -$1,516 / -$845 / -$78 | 0% |
| 10 | 52K / 384K / 9.7M | $0 / $65 / $1,100 | $0.00 / $0.10 / $2.39 | 1.5 / 2.3 / 3.3 | $0.00 / $0.41 / $10.63 | -$3,024 / -$1,748 / -$620 | 65% |
| 25 | 82K / 621K / 15.7M | $0 / $75 / $1,373 | $0.00 / $0.05 / $1.12 | 3.7 / 5.7 / 8.3 | $0.00 / $0.20 / $5.25 | -$7,660 / -$4,529 / -$2,270 | 100% |
| 50 | 108K / 868K / 22.4M | $0 / $74 / $1,528 | $0.00 / $0.02 / $0.63 | 7.3 / 11.4 / 16.6 | $0.00 / $0.10 / $2.95 | -$15,486 / -$9,304 / -$5,076 | 100% |
| 100 | 142K / 1.2M / 31.3M | $0 / $76 / $1,650 | $0.00 / $0.01 / $0.35 | 14.6 / 22.7 / 33.2 | $0.00 / $0.05 / $1.56 | -$31,155 / -$18,773 / -$10,669 | 100% |
<!-- /table -->

**Recommendation: at most 5 clips a day, and fewer if review shows weak clips.**

- The machine can render far more than a person can check, post by hand and submit within 30 minutes.
- Two hours a day covers 5 clips in almost every trial. At 10 it fails in about two of three.
- 25 or more a day needs staff, looks like the mass posting that platforms penalise, and adds almost no money. How fast reach falls with volume is our assumption; nobody has measured it.

## 30, 60, 90 and 180 days

Paid campaigns, 10 clips a day:

<!-- table:path-b -->
| By day | Views | Gross earned | Received | Cash costs | Net cash | Net after time | Generic tax set-aside |
|---|---|---|---|---|---|---|---|
| 30 | 31K / 224K / 5.5M | $0 / $12 / $438 | $0 / $0 / $0 | $112 / $207 / $347 | -$347 / -$207 / -$111 | -$3,342 / -$2,121 / -$1,307 | $0 / $0 / $0 |
| 60 | 67K / 492K / 11.7M | $0 / $49 / $1,361 | $0 / $0 / $434 | $180 / $283 / $433 | -$407 / -$239 / $163 | -$6,454 / -$3,975 / -$2,288 | $0 / $0 / $41 |
| 90 | 105K / 775K / 18.1M | $0 / $96 / $2,342 | $0 / $34 / $1,341 | $244 / $362 / $522 | -$473 / -$267 / $990 | -$9,490 / -$5,694 / -$3,131 | $0 / $0 / $268 |
| 180 | 237K / 1.8M / 41.8M | $3 / $258 / $5,409 | $0 / $172 / $4,310 | $437 / $607 / $826 | -$729 / -$390 / $3,736 | -$18,551 / -$10,860 / -$5,161 | $0 / $0 / $1,030 |
| 360 | 546K / 4.0M / 98.6M | $9 / $683 / $12,178 | $0 / $560 / $10,905 | $831 / $1,169 / $1,646 | -$1,378 / -$606 / $9,666 | -$36,785 / -$21,302 / -$9,222 | $0 / $0 / $2,655 |
<!-- /table -->

Retainer service, no clips of our own:

<!-- table:path-d -->
| By day | Views | Gross earned | Received | Cash costs | Net cash | Net after time | Generic tax set-aside |
|---|---|---|---|---|---|---|---|
| 30 | 0 / 0 / 0 | $0 / $0 / $0 | $0 / $0 / $0 | $102 / $195 / $335 | -$335 / -$195 / -$102 | -$1,283 / -$840 / -$550 | $0 / $0 / $0 |
| 60 | 0 / 0 / 0 | $0 / $0 / $519 | $0 / $0 / $160 | $157 / $258 / $401 | -$389 / -$229 / -$63 | -$2,539 / -$1,615 / -$1,037 | $0 / $0 / $0 |
| 90 | 0 / 0 / 0 | $0 / $342 / $1,443 | $0 / $115 / $866 | $209 / $318 / $468 | -$412 / -$201 / $539 | -$3,824 / -$2,352 / -$1,439 | $0 / $0 / $145 |
| 180 | 0 / 0 / 0 | $0 / $1,922 / $5,557 | $0 / $1,544 / $4,642 | $355 / $507 / $696 | -$488 / $1,026 / $4,098 | -$7,277 / -$4,208 / -$1,922 | $0 / $274 / $1,148 |
| 360 | 0 / 0 / 0 | $1,170 / $6,820 / $15,929 | $955 / $6,314 / $14,690 | $632 / $894 / $1,196 | $69 / $5,446 / $13,757 | -$14,013 / -$7,146 / -$776 | $21 / $1,419 / $3,928 |
<!-- /table -->

The last column is a generic set-aside of 14% to 42% of cash profit: self-employment tax alone at the low end, plus a 24% federal bracket and state tax at the high end [S2][S3][S5]. It is not advice or a calculation for anyone, and it is not taken off any other column.

## Time to money

The percentage is the share of trials in which it happens within a year. Days are rounded up to blocks of ten, so the earliest payouts may be a week sooner.

<!-- table:timing -->
| Stream | First money received, day | Cash break-even, day | Break-even with time counted, day | Ahead after time at day 360 |
|---|---|---|---|---|
| A Own commentary channel, platform ads | 140 / never / never (15%) | never / never / never (10%) | never / never / never (3%) | 3% |
| B Paid campaigns, new accounts | 50 / 80 / never (83%) | 60 / never / never (39%) | never / never / never (5%) | 5% |
| C Streamer pays per view (if a deal is won) | 100 / 140 / 180 (100%) | 140 / never / never (35%) | never / never / never (10%) | 10% |
| C Streamer pays per clip (if a job is won) | 60 / 90 / 130 (100%) | 90 / 140 / 240 (97%) | never / never / never (0%) | 0% |
| D Clipping service, retainers | 60 / 90 / 260 (94%) | 70 / 120 / 330 (91%) | never / never / never (8%) | 8% |
| F Original-content factory, Shorts | never / never / never (0%) | never / never / never (0%) | never / never / never (0%) | 0% |
<!-- /table -->

Break-even for campaigns, as average views per post in a month:

<!-- table:break-even -->
| Clips/day | Views per post to cover cash costs | Views per post to cover time as well |
|---|---|---|
| 5 | 980 (0.32M a month) | 15,570 (5.10M a month) |
| 10 | 720 (0.47M a month) | not reached |
<!-- /table -->

The median new TikTok account averages about 730 views a post when it posts once a day, and less when it posts more.

## Per unit

<!-- table:unit -->
| Stream, day 1 to 180 | Received per clip | Per 1,000 posted views | Per 1,000 qualified views | Per GPU hour | Per human hour | Cash cost per clip | Full cost per clip |
|---|---|---|---|---|---|---|---|
| A Own commentary channel, platform ads | $0.00 / $0.00 / $0.35 | $0.00 / $0.00 / $0.02 | $0.00 / $0.00 / $1.17 | $0.00 / $0.00 / $3.27 | $0.00 / $0.00 / $0.56 | $1.03 / $1.45 / $1.97 | $12.54 / $20.39 / $32.67 |
| B Paid campaigns, new accounts | $0.00 / $0.10 / $2.39 | $0.00 / $0.07 / $0.24 | $0.00 / $0.32 / $0.63 | $0.00 / $0.90 / $43.41 | $0.00 / $0.41 / $10.63 | $0.24 / $0.34 / $0.46 | $4.05 / $6.68 / $10.74 |
| C Streamer pays per view (if a deal is won) | $0.00 / $0.07 / $2.23 | $0.01 / $0.07 / $0.13 | $0.05 / $0.19 / $0.28 | $0.01 / $0.83 / $30.64 | $0.01 / $0.32 / $10.72 | $0.44 / $0.62 / $0.84 | $4.31 / $6.94 / $11.03 |
| C Streamer pays per clip (if a job is won) | $0.48 / $0.91 / $1.54 | n/a | n/a | $1.57 / $9.96 / $58.91 | $1.94 / $4.05 / $7.83 | $0.44 / $0.62 / $0.84 | $4.31 / $6.94 / $11.03 |
| D Clipping service, retainers | $8.77 / $13.19 / $17.18 | n/a | n/a | $20.82 / $136.02 / $735.70 | $0.00 / $7.82 / $18.15 | $1.38 / $3.48 / $13.29 | $21.10 / $44.60 / $135.86 |
| F Original-content factory, Shorts | $0.00 / $0.00 / $0.00 | $0.00 / $0.00 / $0.00 | $0.00 / $0.00 / $0.00 | $0.00 / $0.00 / $0.00 | $0.00 / $0.00 / $0.00 | $2.11 / $2.96 / $4.00 | $9.53 / $12.24 / $16.32 |
<!-- /table -->

- A clip here is one edit, posted to three platforms in B.
- Electricity is about 1 cent a clip (5 minutes at 550 W and 24 cents a kWh [S1]) and 14 cents at the worst inputs. The GPU figure is unmeasured, and it does not matter.
- Cash cost per clip is mostly fixed: setup, a tax preparer's extra time [S4], a tool or two.
- D's full cost per clip is high because early selling hours are spread over few clips.

## The service by number of clients

A steady month, with 10 to 40 hours of selling included.

<!-- table:clients -->
| Clients | Gross a month | Hours a month | Gross per hour | Net cash a month | Net after time a month | Chance of needing over 60 h |
|---|---|---|---|---|---|---|
| 1 | $339 / $411 / $498 | 27.1 / 37.7 / 55.7 | $7.07 / $10.91 / $16.02 | $275 / $351 / $437 | -$1,468 / -$709 / -$288 | 7% |
| 2 | $678 / $822 / $997 | 36.3 / 51.1 / 84.8 | $9.49 / $15.99 / $23.61 | $616 / $762 / $937 | -$1,910 / -$694 / -$87 | 31% |
| 3 | $1,016 / $1,232 / $1,495 | 44.7 / 63.7 / 115.0 | $10.62 / $19.09 / $28.46 | $954 / $1,171 / $1,435 | -$2,347 / -$671 / $127 | 57% |
| 5 | $1,694 / $2,054 / $2,491 | 61.4 / 90.1 / 174.5 | $11.62 / $22.47 / $34.64 | $1,629 / $1,989 / $2,431 | -$3,354 / -$625 / $579 | 91% |
| 10 | $3,388 / $4,108 / $4,983 | 100.3 / 155.7 / 324.2 | $12.50 / $25.96 / $42.07 | $3,322 / $4,036 / $4,917 | -$5,901 / -$518 / $1,742 | 100% |
<!-- /table -->

Two hours a day holds two clients in about two trials of three, and three clients in fewer than half. Beyond that the minutes per clip decide everything:

<!-- table:minutes -->
| Minutes per delivered clip | Gross per hour, 3 clients | Chance 3 clients need over 60 h | Gross per hour, 5 clients | Net after time a month, 5 clients |
|---|---|---|---|---|
| 5 | $21.74 / $28.47 / $38.28 | 2% | $27.91 / $36.33 / $47.93 | -$393 / $410 / $1,085 |
| 10 | $19.15 / $24.88 / $32.65 | 9% | $23.83 / $30.64 / $39.59 | -$785 / $120 / $858 |
| 15 | $17.18 / $22.08 / $28.63 | 28% | $20.93 / $26.58 / $33.88 | -$1,172 / -$173 / $637 |
| 25 | $14.26 / $18.10 / $23.02 | 86% | $16.64 / $20.95 / $26.22 | -$1,959 / -$743 / $207 |
| 45 | $10.59 / $13.27 / $16.56 | 100% | $11.79 / $14.74 / $18.21 | -$3,558 / -$1,896 / -$658 |
<!-- /table -->

## What matters most

Each row moves one input from its 10th to its 90th percentile. Net at day 180.

Campaigns, cash only:

<!-- table:tornado-b -->
| Rank | Assumption | p10 to p90 of the input | Net cash at its low end | Net cash at its high end |
|---|---|---|---|---|
| 1 | `views.median_per_clip` | 80 to 16,000 views per post | -$848 / -$610 / -$437 | $431 / $4,096 / $15,029 |
| 2 | `streams.B.cap_per_month_micros` | $300.00 to $15,000.00 a month | -$749 / -$367 / $523 | -$749 / -$366 / $13,488 |
| 3 | `views.saturation_exponent` | 0.35 to 0.8 exponent | -$720 / -$277 / $5,146 | -$771 / -$424 / $3,070 |
| 4 | `streams.B.amount_micros` | $0.84 to $1.66 per 1,000 views | -$753 / -$411 / $3,263 | -$744 / -$320 / $4,175 |
| 5 | `streams.B.within_budget_share` | 0.44 to 0.84 share | -$757 / -$408 / $3,263 | -$737 / -$323 / $4,596 |
| 6 | `views.sigma_log` | 1.3 to 1.7 log units | -$764 / -$428 / $3,339 | -$717 / -$258 / $4,470 |
| 7 | `views.starting_share` | 0.31 to 0.78 share | -$757 / -$411 / $3,258 | -$732 / -$295 / $4,386 |
| 8 | `streams.B.payout_delay_days` | 17 to 36 days | -$749 / -$355 / $4,115 | -$752 / -$368 / $3,402 |
<!-- /table -->

Campaigns, with time charged:

<!-- table:tornado-b-time -->
| Rank | Assumption | p10 to p90 of the input | Net after time at its low end | Net after time at its high end |
|---|---|---|---|---|
| 1 | `costs.human_minutes_per_clip` | 8.7 to 20 minutes | -$10,467 / -$6,852 / -$3,081 | -$23,443 / -$15,654 / -$10,504 |
| 2 | `costs.human_micros_per_hour` | $19.95 to $40.10 | -$12,025 / -$7,885 / -$3,329 | -$23,766 / -$15,845 / -$8,826 |
| 3 | `views.median_per_clip` | 80 to 16,000 views per post | -$19,142 / -$11,796 / -$7,073 | -$14,831 / -$6,447 / $4,195 |
| 4 | `streams.B.cap_per_month_micros` | $300.00 to $15,000.00 a month | -$18,791 / -$11,281 / -$6,585 | -$17,681 / -$10,258 / $1,866 |
<!-- /table -->

Service, cash only:

<!-- table:tornado-d -->
| Rank | Assumption | p10 to p90 of the input | Net cash at its low end | Net cash at its high end |
|---|---|---|---|---|
| 1 | `streams.D.service.new_clients_per_month` | 0.2 to 1.5 clients a month | -$615 / -$205 / $1,511 | $1,068 / $3,226 / $6,509 |
| 2 | `streams.D.service.minutes_per_clip` | 8 to 60 minutes | -$507 / $1,253 / $5,729 | -$507 / $787 / $2,229 |
| 3 | `streams.D.amount_micros` | $361.24 to $527.54 per client a month | -$512 / $765 / $3,339 | -$511 / $1,371 / $5,106 |
| 4 | `streams.D.payout_delay_days` | 5.5 to 22 days | -$492 / $1,256 / $4,505 | -$522 / $852 / $3,316 |
| 5 | `streams.D.monetisation_delay_days` | 19 to 36 days | -$507 / $1,265 / $4,505 | -$516 / $946 / $3,578 |
<!-- /table -->

Rate per 1,000 views, model choice, electricity and GPU speed barely register. Views per post, minutes per clip and signed clients decide the result.

## Opportunity cost: the original-content factory

The comparison is an existing original-content operation (F). Its Shorts have drawn about 1,000 views each. **That is a weak anecdote**, not a measured trend.

- At one Short a day and 1,000 views each, 90 days bring 90,000 views, 0.5% of the 20M needed to join. Ad income is $0, as the table shows.
- So neither choice earns meaningful cash in 180 days. The difference is what is left afterwards: F keeps owned videos and an audience. In campaigns where the brand supplies the footage, the brand can own the clip.
- F also has a route clipping lacks. Original long-form reaches the partner programme through 8,000 watch hours and then earns about $3 per 1,000 views, some 17 times the Shorts rate.
- An hour moved from F to B costs little cash and buys about 40 cents in the middle case. An hour moved to D buys about $8, if it sells.
- We have no long-form view figures for F, so its future is not simulated.

## Checked against the evidence

<!-- table:checks -->
| Check | Evidence | Model, p10 / p50 / p90 |
|---|---|---|
| Views in month one, one post a day on one platform | p50 21,800 and p90 564,000 (CLIPPING_INDUSTRY S36) | 2,946 / 23K / 557K |
| Bank per 1,000 posted views, new account, 1,385 views a post | $0.20 (worked example) | $0.20 / $0.28 / $0.35 |
| Bank per 1,000 posted views, established, 8,600 views a post | $0.57 (worked example) | $0.53 / $0.63 / $0.69 |
| Paid per submission, $1.00 campaign with no minimum and money left | $1.37 (WWE on promote.fun, PAYOUT_MECHANICS S1) | $1.02 / $1.21 / $1.32 |
| Campaign spend per approved clip at 9,750 views | $5.41 (Content Rewards, CLIPPING_INDUSTRY S32) | $3.44 / $5.79 / $8.88 |
<!-- /table -->

- **Month-one views** match by design. The spread between clips (1.5) and between accounts combines to about 3.0. A separate dataset, where 1% of posts take 77% of views, implies 3.1.
- **New-account rate: the model says $0.28, `PAYOUT_MECHANICS.md` says $0.20.** That page keeps 55% of the money after minimums. Our spread keeps about 74% at a 1,600-view minimum. $0.20 is right for campaigns with higher minimums. The rest of the arithmetic agrees.
- **Established rate: $0.63 against $0.57.** Same reason: 97% kept against 90%, less a small withdrawal fee.
- **$5.41 per approved clip** sits inside the range, just under our middle.
- **WWE's $1.37 per submission** sits above our $1.21 because we remove 14% for rejections and the page's average does not show such a loss.
- **The median path above earns far less than $0.20 per 1,000 posted views.** Two causes: 22 posts a day dilute reach to a few hundred views each, under most minimums, and money from the last month has not arrived yet.
- **A possible double count.** The share paid inside budgets (median 69%) may already include clips under the minimum. Removing it would raise campaign income by at most about 1.5 times. $170 would become about $260, which changes nothing.

## Who is missing from the data

- Payout figures come mostly from the marketplace that sells the opportunity, and from campaigns that finished. 28% of live ones had spent nothing.
- The new-account medians cover accounts that kept posting 20 or more videos. Those that quit or were banned are not there, so our median is too kind.
- Named earners are winners. N3on's 303 clippers averaged $4,620 in five weeks; the average person who ever submitted to Content Rewards made about $30.
- Retainer prices are asking prices. We found no proof of how often they sell.
- The data predates full enforcement of YouTube's October 2026 reach change.

## Where the model is weakest

1. Clients signed per month (D): one seller's 60 proposals.
2. Human minutes per clip: never measured.
3. How reach falls with volume and grows with time: our assumption.
4. The budget one operator can reach in a month: our arithmetic.
5. The bottom tenth of accounts: no data at all.

A clip's views count in the period it is posted. Bans, legal costs and the time to build the software are left out, and all of them would make the picture worse.

## Sources

Other references name their own document. All opened 2026-12-23.

| S# | Title | URL | Publisher type | Published | Verified | Used for |
|---|---|---|---|---|---|---|
| S1 | EIA Electric Power Monthly, tables 5.6.A and 5.6.B | https://www.eia.gov/electricity/monthly/epm_table_grapher.php?+t=epmt_5_6_b | official | 2026-12-22, data to October 2026 (preliminary) | 2026-12-23 | residential price: US 18.22 and New Jersey 24.09 cents for January to October; Rhode Island 34.22 cents in October |
| S2 | IRS: Self-employment tax | https://www.irs.gov/businesses/small-businesses-self-employed/self-employment-tax-social-security-and-medicare-taxes | official | reviewed 2026-11-27 | 2026-12-23 | 15.3% rate |
| S3 | IRS Form 1040-ES, 2026 | https://irs.gov/pub/irs-pdf/f1040es.pdf | official | tax year 2026 | 2026-12-23 | federal brackets |
| S4 | NATP 2025 Fee Study highlights | https://dam.natptax.com/m/5f112786acbd1130/original/2025_NATP_Fee_Study_MediaHighlights.pdf | trade association | 2025 | 2026-12-23 | $182 average hourly rate among the 7% who charge hourly |
| S5 | IRS Topic 554 | https://www.irs.gov/taxtopics/tc554 | official | reviewed 2026-11-09 | 2026-12-23 | 92.35% of net earnings is taxed |
