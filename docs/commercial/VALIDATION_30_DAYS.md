# Thirty days of proof before any money

The tests E1 to E7 of `CRITIC_REVIEW.md` section 8, as a daily plan for one person with two helpers. **No money, account, sign-up, message, post or activation is part of it.** The bars and dates come from sections 8 and 11 there. They were fixed before the results and do not move, also when you start late.

Day 1 is Wednesday 2026-12-30. Day 30 is Thursday 2027-01-28.

## What it answers

| Test | Question | Passes | Stops something | Due |
|---|---|---|---|---|
| E1 | Are the clips good enough? | 73 of 100 good as they are | under 62: stop engine work for good, use a subscription. 62 to 72: one fix, one retest on new footage, then under 73 is a stop | 2027-01-22 |
| E2 | How many human minutes? | middle clip 10 or less, nine in ten 20 or less | middle over 15: stop engine work | 2027-01-22 |
| E3 | Does choosing beat chance? | top 5 hits at least twice the best baseline, and the gain is not chance | gain may be chance: drop every claim about picking moments | 2027-01-22 |
| E4 | Do open campaigns pay small pages? | middle campaign pays $5 or more per submission | under $5: paid campaigns closed for 2027 | 2027-01-29 |
| E5 | Is there time to get in? | half take 7 days or more to spend 80% | under 7: paid campaigns closed for 2027 | 2027-01-29 |
| E6 | Who pays $15 a clip or $300 a month? | 20 different buyers | fewer: the service is closed, nobody is contacted | 2027-01-29 |
| E7 | Did YouTube's rules move? | a new exception for licensed clips reopens plan A | no exception: the verdict stands | 2027-02-05 |

**Hours cap:** 40 more engineering hours in total from 2026-12-23. At 40, ship what exists or archive it. Write the hours down in `e2_minutes.csv` style anywhere you like, but write them down.

## Set up (day 1, about an hour)

```
python -m clipfactory.analytics.validation sheets var/validation
```

makes seven empty sheets. Open them in any spreadsheet program and save as CSV.

| Sheet | Columns |
|---|---|
| `e1_ratings.csv` | clip_no, rater, rating (`as_is`, `light_fix`, `no`), reason, date |
| `e2_minutes.csv` | clip_id, task (`watch`, `rights`, `context`, `disclosure`, `fix`, `other`), minutes, date |
| `e3_human_picks.csv` | video_id, start_s, end_s, person |
| `e3_selections.csv` | video_id, method (`engine`, `random`, `loudest`), rank, start_s, end_s |
| `e4_campaigns.csv` | logged_on, campaign_url, marketplace, screened (`yes`, `no`, `unknown`), launched_on, budget_usd, left_usd, clippers, submitted, approved, paid_usd |
| `e6_buyers.csv` | seen_on, url, buyer, vertical, price_usd, per (`clip`, `month`, `other`), human_selection (`yes`, `no`, `unknown`) |
| `e7_rules.csv` | checked_on, url, changed, exception_for_licensed_clips, exact_words |

Dates as 2026-12-30. Leave a cell empty when the page does not say. Never fill in a guess. `python -m clipfactory.analytics.validation result var/validation` reads the sheets at any time and names the row when something is wrong.

Find two people who did not build this. Ask for about three hours each between day 11 and day 16.

**Footage:** only owned, public-domain or CC BY recordings with a confirmed permission on record. At least 20 different recordings for E1, so that no single one decides it. Set 8 or more others aside for E3 now, and do not look at what the engine does with them.

## Day by day

| Day | Date | Do | Test |
|---|---|---|---|
| 1 | Wed 12-30 | Set up. First campaign and buyer round (below) | E4 E5 E6 |
| 2-3 | Thu, Fri | Collect 20 recordings, confirm permissions. Pick the E3 videos. One person marks the 5 best moments in each, without seeing the engine's | E3 |
| 4 | Sat 01-02 | Second round | E4 E5 E6 |
| 5-9 | Sun-Thu | Make 100 engine clips, and 30 clips from random windows through the same editing. Check rights, context and disclosure for each engine clip and write down the minutes as you go | E1 E2 |
| 7, 11 | Tue 01-05, Sat 01-09 | Third and fourth round | E4 E5 E6 |
| 10 | Fri 01-08 | List all clips in `clips.csv` (clip_id, path, method, source). Run `... validation pack clips.csv var/validation/e1`. Move `key.json` where the raters cannot see it. Give each rater a copy of `clips/` and `rating_sheet.csv` | E1 |
| 11-16 | Sat-Thu | Both rate alone: "Would you post this as it is, after a light fix, or not at all?" They do not talk about it. Meanwhile run the engine and two baselines on the E3 videos, top 5 each, into `e3_selections.csv` | E1 E3 |
| 14, 18 | Tue 01-12, Sat 01-16 | Fifth and sixth round | E4 E5 E6 |
| 17 | Fri 01-15 | Put both ratings into `e1_ratings.csv` and `key.json` back beside it. Run `result`. **First decision** | E1 E2 E3 |
| 18-23 | Sat-Thu | Only if E1 says one fix: the fix, then 100 clips of **new** footage, a new pack, the same raters. Otherwise nothing; do not use the time for features | E1 |
| 21, 25 | Tue 01-19, Sat 01-23 | Seventh and eighth round | E4 E5 E6 |
| 24 | Fri 01-22 | **E1, E2, E3 close.** What is not finished has not passed | |
| 28 | Tue 01-26 | Last round. Campaigns that ended are the most useful ones: open them again | E4 E5 E6 |
| 30 | Thu 01-28 | Run `result`. Write one page: what passed, what stops. **Second decision** (E4 to E6 close on 01-29) | |
| later | Tue 02-02 to Fri 02-05 | Re-read YouTube's reused-content, Partner Program and Shorts pages, live, by hand | E7 |

**A campaign and buyer round (45 minutes).** Open 30 public campaign pages by hand, the same ones each time plus new ones, including poor-looking ones. No sign-up and no crawler: a page that needs a login is left out. One line per page per visit. `screened` is `yes` when only certain pages may join. Then ten minutes of public job posts for clippers: one line per post. Two posts of one buyer count once.

## Reading the result
- `not enough` is not a pass and not a fail. After the due date it counts as not passed.
- E1 counts a clip only when **both** raters say `as_is`. That is our reading of the critic's bar and the stricter one.
- The random clips tell you whether the raters are kind. If a third of those are "as is" too, the choosing adds little, whatever E1 says.
- E4: campaigns still running have not paid for everything yet. Look at the mostly spent ones as well.
- E5: the day is the day you looked, up to four days late. A pass at exactly 7 is thin.
- Nothing here shows real reach on a new page or whether a buyer pays. Both need activation. Do not test them "just a little" before.

## What each outcome means
| Outcome | Then |
|---|---|
| E1 or E2 stops | No more engine work. Keep the rights records. Use a subscription for our own films |
| E3 stops, E1 passes | The engine stays an editing tool. Remove every sentence that says it finds the best moments |
| E4 or E5 stops | Paid campaigns are closed for 2027. Archive the campaign records |
| E6 stops | The clipping service is closed. Nobody is contacted |
| Everything passes | Still no activity. It allows the operator to look at the switch below, nothing more |

---

# The thirty-day paid pilot. LOCKED

Not part of the plan above. It may not start, be prepared with accounts or be announced while one of these is open:

1. `operator.commercial_activation` is true in the config file. Only the operator can set it, once they know in writing that they may earn from this. No later than 2027-06-30; after that everything commercial is archived.
2. E1, E2, E4 and E5 passed on time.
3. A person has read and accepted the campaign's terms on the campaign's own site.

`validation.pilot_locks(...)` lists what is still open. An empty list is needed. It does not start anything.

If it ever opens: brand-supplied footage only, no gambling, crypto, trading or political sponsors, "Ad" on the screen, one account, every post by hand from the export folder, at most 60 submissions, no spending.

| Day | Do |
|---|---|
| 1 | Choose two campaigns that accept an ad label and AI-assisted editing in writing. Record their terms |
| 2-28 | At most three posts a day. Each one: review, export, post, record the link, submit within the campaign's time limit, record the submission |
| every 7th | Import qualified views and payout statements. Run `cross_check`. Never let more than $100 stand open with one organiser |
| 30 | `pilot_verdict(...)`. The critic allowed 45 days; this stops at 30 days or 60 submissions |

**Stop the same day** on a strike, a ban, a rights claim or a balance unpaid for 30 days.
**Close it for good** when received money is under $5 per submission or under $20 per human hour. Expected money does not count. Payouts can take longer than the pilot, so read the verdict again when the last payout is due, with no new posts in between.
**Never:** bought views, a clip without a disclosure, a second account, or more spent than was already received.
