# Go or no-go

Decided 2026-12-23 from the research in this folder, a simulation with sourced inputs, and an independent critic who re-read the load-bearing pages. Figures are for a new, unknown, solo operation and are estimates unless marked otherwise.

## Verdict

| Plan | Verdict |
|---|---|
| Clip popular streamers onto our own accounts and earn ad money | **NO-GO.** No major Western streamer we checked licenses it, and platforms pay $0 for it even with permission |
| Automated factory for paid campaigns | **NO-GO as a business.** Middle case about $170 received in 180 days at 10 clips a day. One capped pilot later, only if the free tests in `CRITIC_REVIEW.md` section 8 pass |
| Flat-fee clipping service for creators and businesses | **TEST NEXT.** The best paid route. A one-day read on 2026-12-24 found 14 buyers at $15 or more a clip, 20 when part-time monthly work is added. The open question is now whether a stranger wins against about 60 bids |
| Clip engine on owned, public-domain and openly licensed footage | **GO.** No rights problem, no reused-content problem, feeds the existing original channel |
| Selling the software | **NO-GO as a product, GO as open source** |

Spending, accounts, outreach and publishing each wait for the operator's yes. `operator.commercial_activation` in the config is that switch for anything with money attached.

## The ten questions

**1. Can we legally clip popular streamers and publish on our own accounts?** Not by default. A monetised highlight clip without a licence is presumptively infringing, and captions or cropping do not make it fair use. It is lawful with written permission, inside a live campaign for the footage that campaign names, or as genuine criticism of the clip itself. Confidence high. `docs/research/copyright_law.md`

**2. Which creators explicitly authorise it?** Of 97 rights holders checked, 24 publish terms that allow commercial use: eight Japanese or Korean talents and agencies (most limit it to YouTube or exclude companies), nine game publishers (game layer only, never a streamer's video) and seven archives and open catalogues. Six more are public-domain federal sources. None is a major Western streamer or a well-known podcast. Kai Cenat and xQc are unclear; Asmongold and CaseOh need direct permission; IShowSpeed and Jynxzi had campaigns that have ended. Confidence medium-high. `CREATOR_PERMISSIONS.md`

**3. Which platforms will pay us?** For ordinary clips of someone else's stream: none, with or without permission. For transformative commentary, YouTube, TikTok, X, Facebook and Snapchat can, after thresholds a new account does not meet. From 2027-02-01 YouTube's Shorts pool pays only channels with 10M qualified views in 90 days. Confidence high on YouTube. `PLATFORM_MONETIZATION.md`

**4. Who pays, and how does it arrive?** Sponsors and creators, through marketplaces such as Content Rewards: submit within 30 minutes of posting, the campaign owner approves or rejects, views accrue for up to 30 days, 10% fee, identity check, then a bank transfer. Or a client pays an invoice. Confidence high. `PAYOUT_MECHANICS.md`

**5. How much, realistically?** Money received, low / middle / high (10th, 50th, 90th percentile):

| | Day 30 | Day 90 | Day 180 | Per human hour |
|---|---|---|---|---|
| Campaigns, new accounts, 10 clips a day | $0 / $0 / $0 | $0 / $34 / $1,341 | $0 / $172 / $4,310 | $0.41 middle |
| Clipping service, if it sells | $0 / $0 / $0 | $0 / $115 / $866 | $0 / $1,544 / $4,642 | $7.82 middle |
| Ads on an own commentary channel | $0 | $0 | $0 / $0 / $128 | $0 |

One million views pays a new account $0 from every platform, and about $200 to $560 after losses if they are campaign views. `PROFITABILITY.md`

**6. Time to first payout?** About two weeks at the very best on a campaign; nothing in the first 30 days in the middle case. One to three months for a service. Confidence medium.

**7. Can campaign pay and ad revenue be combined?** On YouTube only, for a channel already in the Partner Program whose video also passes the originality test. Not on TikTok, by secondary sources. Assume no.

**8. Strongest risk-adjusted model?** The flat-fee service, narrowly: clean rights, a paying customer, no platform dependence, limited by human hours. Its lead rests on thin sales evidence: buyers advertise at the price, but 17 of the 37 found want an employee (`docs/research/demand_evidence.md`).

**9. More profitable than the existing original-content factory?** Neither earns in 180 days in the middle case. Campaigns have a small chance of earlier cash. Original content keeps an owned library and a long-form route at roughly $3 per 1,000 views. Moving hours from original content to campaigns costs little cash and builds nothing owned.

**10. Proceed, change or abandon?** Change. Abandon streamer clips for ad money. Do not run an automated campaign factory. Finish the engine for owned and licensed footage, keep rights and money tracking so a service or a pilot can start cleanly, and test demand for the service.

## The finding that decided it

Two campaigns on one marketplace, read the same day. One asked clippers to cut their own clips and paid about **$1.37 per post**. The other handed out finished clips, accepted only established niche pages, and paid **$42.78 per post**. Different brands and rates, so not a controlled test, but it matches the rest: the money goes to audience and trust. Editing is the abundant part.

**One-day snapshot, 2026-12-24, 26 campaigns, not the four-week log.** Campaigns that state no page screening paid a median of $30.08 per submission, screened ones $57.22. The first figure does not show that small pages earn it: views per post are the same in both groups, at about 30,000. The three campaigns where the clipper must make the clip paid $1.38, $11.89 and $16.13. Spent budgets lasted a median of 3 days. The verdict on campaigns stands. `docs/research/demand_evidence.md`

## What would change this verdict

The tests, dates and stop rules are in `CRITIC_REVIEW.md` sections 8 and 11. The first four need no money, accounts or posts.

## What is least certain

Rejection rates are published by one marketplace only. Most campaign briefs are hidden until sign-up. Public posts show buyers for a small service, but no post shows that a new solo seller was hired. Policy quotes were read through a page-reading tool, some from stored copies: re-read the live page before relying on one.
