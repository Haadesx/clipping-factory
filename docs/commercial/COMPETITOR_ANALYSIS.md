# Competitor analysis: commercial clipping products

Verified 2026-12-23. Protocol: `docs/research/PROTOCOL.md`. Open-source clippers are in `docs/research/oss_survey.md`.

**How this was checked.** Vendor pricing pages were read where they loaded. The shared web-fetch budget ran out twice, so some pages were read through Firecrawl instead, as the protocol allows. No product was signed up for or tested by us. Tags: FACT (vendor's own page), REPORTED (someone else's test), ESTIMATE (our arithmetic), UNKNOWN.

**Bias warning.** We found no measured comparison from a neutral publisher. ScaleReach, BIGVU, Reap, Vugola and Cut.Pro all sell competing tools. Their numbers are used below because they state a method, not because they are neutral.

## 1. Conclusions

1. **Price is not a gap we can win on.** Clipping software costs $15-30 a month for a solo user, about $0.02-0.10 per source minute. FACT and ESTIMATE, high.
2. **About four in ten clips still need work.** In the best-documented paid test, 47 of 76 OpusClip clips (62%) were publishable as they came, 19 needed light edits and 10 were unusable [S3]. REPORTED, medium.
3. **The score does not tell you what to post.** In the same test the best clip had scored 64 and the worst 87. Clips above 75 did average 2.3x the views of clips below 50 [S3]. REPORTED, medium; 30 published clips.
4. **We found no rights, campaign or payout features** on the pages we read. That is where a rights-first tool differs. FACT about those pages only, medium.
5. **What we can beat is reliability, not spectacle:** complete sentences, correct framing, fair ranking, evidence for each choice, and cost per approved clip.

## 2. Prices and limits

USD. "Annual" is the monthly equivalent when paid yearly.

| Product | Entry plan | Next plan | Free tier | Main limits | API or MCP | Src |
|---|---|---|---|---|---|---|
| OpusClip | Starter $15/mo, 150 credits | Pro $29/mo, or $14.50 annual with 3,600 credits a year | 60 credits/mo, watermark, 3-day export | 1 credit = 1 source minute; 30 GB upload on Pro | Pro lists "MCP server and API access", but the same page's comparison table shows a dash | [S1] |
| Vizard | Creator $14.50 annual, 7,200 credits a year | Business $19.50 annual | 60 credits/mo, 720p, 3-day storage | 10 h or 30 GB per upload | Rate limits listed: 3/min Creator, 10/min Business | [S4][S5] |
| Klap | Basic $29/mo or $14.50 annual, 100 clips/mo | Pro $59 or $29.50, 300 clips; Pro+ $189 or $94.50, 1,000 clips | 1 video, preview only | Bills per clip; source up to 3 h | Self-serve API: $0.44 per input video, $0.32 per short, $0.48 per export | [S6] |
| Submagic | Starter $19/mo or $12 annual, 45 credits | Pro $39 or $23; Business $69 or $41 | Trial without a card | Magic Clips: 5 / 15 / 37 long videos a month, 3 h each | 10 min/mo, 100 on Business; packs $0.10-0.23/min | [S7] |
| quso (ex-Vidyo) | Lite $29/mo, 100 credits | Essential $39, 300; Growth $49, 600 | 75 credits, 720p, watermark | 1 credit is about 1 minute | MCP on every plan | [S8] |
| Riverside Magic Clips | Pro $35/mo or $24 annual | Grow $45 or $34; Webinar $99 or $79 | 14-day trial | Magic Clips need no credits | MCP from Grow; API on Business only | [S9] |
| Descript | Hobbyist $16 annual, 10 media hours, 400 AI credits | Creator $24, 30 h; Business $50, 40 h | 60 minutes, 100 one-time credits | Priced per person | Not shown on the pricing page | [S10] |
| Captions (Mirage) | Basic, 200 credits | Max, 500 credits, adds Clips; Frontier, 1,400 | 60-200 lifetime credits | Clips start at Max; plan prices not on the page read | Captions API $0.15/min; no clip-finding price listed | [S11][S12] |
| Kapwing | Pro $16 annual, 1,000 credits | Business $50, 4,000 | 10 credits, 720p, watermark | 2 h export | UNKNOWN | [S13] |
| Eklipse | Premium $24.99/mo, or $179.99 a year | Premium Pro, price UNKNOWN | Preview only, no download | Game-aware; Kick is Premium only | UNKNOWN | [S14][S15] |
| StreamLadder | Starter, no AI clipping | Creator adds ClipGPT | Yes, 720p | Prices seen only in Brazilian reais (R$78 / 141 / 203) | UNKNOWN | [S14] |
| Munch | Folded into Munch Studio, $38-60/mo annual | n/a | UNKNOWN | Discontinued as a separate product, per a competitor | UNKNOWN | [S16] |

Klap's price is a good reason to use vendor pages: two rivals still list Klap Pro at $79 [S16][S17], while Klap's page, updated 7 December, says $59 [S6].

### Cost per unit (ESTIMATE)

| Product and plan | Arithmetic | Cost |
|---|---|---|
| Vizard Creator, annual | $174 / 7,200 min | $0.024 per source minute |
| OpusClip Pro, annual | $174 / 3,600 min | $0.048 per source minute |
| quso Growth | $49 / 600 min | $0.082 per source minute |
| OpusClip Starter | $15 / 150 min | $0.10 per source minute |
| Klap Basic, annual | $174 / 1,200 clips | $0.145 per clip |
| Klap API, 1 video, 10 shorts, all exported | $0.44 + 10 x $0.32 + 10 x $0.48 | $8.44, or $0.84 per clip |

At the test's yield of 76 clips from 258 source minutes [S3], 47 usable clips cost about $12.47 on OpusClip Pro annual, or **$0.27 per publishable clip**. Our own machine cannot save meaningful money against that. Reviewer time is the real cost: at $20 an hour, five minutes of checking costs $1.67.

## 3. How they pick moments

| Product | What the vendor says | Evidence quality |
|---|---|---|
| OpusClip | Score 0-99 from Hook, Flow, Value and Trend, plus a check against your prompt in ClipAnything [S2] | Vendor statement. One reviewer saw four letter grades with a transcript and source times beside each clip [S18] |
| Klap | "Virality score, active-speaker reframing" on every plan [S6] | Vendor statement; no method given |
| Eklipse | Reads kill feeds and victory screens across 3,000+ games; new engine adds IRL and talk moments [S15] | Vendor statement |
| StreamLadder | ClipGPT scans whole VODs. A rival says about 10 clips per stream; another says up to 30 [S14][S15] | Rival statements that disagree |
| Descript, Riverside, Submagic, quso, Kapwing | Named features only on the pages read | UNKNOWN method |

No vendor page we read publishes accuracy, calibration or the sample behind its score. Our rule that "scores are ranks" (SPEC principle 6) is a real difference, and easy to explain to a client.

Academic work supports caution: on 13K podcasts, zero-shot GPT-4o did about as well as a frequency baseline at predicting replay peaks [S19].

## 4. Known weaknesses

| Weakness | Evidence | Tag |
|---|---|---|
| Clips cut mid-sentence, miss the punchline or misread the topic | 10 of 76 unusable for these reasons [S3] | REPORTED |
| Score is a weak guide | Best clip scored 64, worst 87, over 30 published clips and 14 days [S3]. A second reviewer found it useful for ordering, and tested no real views [S18] | REPORTED |
| Captions slip with several speakers | About 95% on clean solo audio, about 88% with overlap or accents; 12 clips checked [S3] | REPORTED |
| Wrong B-roll | 4 of 11 inserts out of context [S3] | REPORTED |
| Paying for rejected output | Credits are spent per source minute, kept or not [S1][S3] | FACT |
| Slow first result | About 25 minutes to first clip on a 90-minute podcast for OpusClip, 10 for Vizard, 15 for Klap. Publisher ranks itself first; April 2026 [S16] | REPORTED, low |
| Billing and access complaints | Recent one-star reviews cite unwanted renewals; others praise fast refunds. OpusClip 3.9 from 551 reviews [S20] | ANECDOTE |
| Lock-in | Free exports end after 3 days (OpusClip, Vizard); one test reports projects closing 3 days after cancelling [S1][S3][S4] | FACT / REPORTED |
| Eklipse's free plan no longer exports | Rival's article citing Eklipse's help centre [S14] | REPORTED |

**What they do well.** Reframing was reliable: only 4 of 76 clips needed a crop fix [S3]. Riverside bundles clipping at no extra credit cost for people who already record there [S9]. Vizard is cheap per minute and holds 4.9 from 522 Capterra reviews [S5]. Do not plan to win on crops, caption styles or price.

Trustpilot on the same day: Vizard 4.7, Submagic 4.5, Captions 4.5, Klap 4.1, OpusClip 3.9, Descript 2.3 [S20]. These mostly measure billing and support.

## 5. What we should build to beat them

| Our feature | Weakness it answers | How we will know |
|---|---|---|
| Sentence-complete starts and ends, checked in QA | Mid-sentence cuts | Under 3% of approved-queue clips start or end mid-sentence, by human check |
| Payoff check: the reviewer sees why the moment works, with source times | Missed punchlines, opaque scores | Reviewer agrees with the stated reason on 80% of clips |
| Rank with no view forecast until calibrated | Misleading scores | Rank correlation with real outcomes, shown with an interval |
| Low speaker confidence falls back to split or wide | Wrong face on screen | Under 2% of clips show the wrong speaker for more than 1 s |
| Rights grant and campaign rules attached to each clip | Not found in rivals | Every packaged clip has a grant id |
| Cost per approved clip, reviewer minutes included | Credits spent on rejects | Reported weekly |
| No credits, no expiry, footage stays local | Lock-in, privacy | By design |

These targets are house rules, not published standards. The first bar is concrete: **on the same source, beat 62% publishable as-is**, judged blind by a person who did not build the tool.

**Do not build now:** B-roll generation, avatars, dubbing, a public web editor, or hosted accounts.

## 6. If we ever sold this

- Hosted clipping is crowded, and the open-source field already offers free local tools with thousands of stars.
- What buyers cannot get from a $15 tool is judgement, rights paperwork and someone accountable. That points to a service that uses this engine, not to software sales.
- For our own work, OpusClip or Vizard at $15-29 for one month is a cheap benchmark. It needs the operator's approval, since it means an account and a payment.

## 7. Gaps

- No neutral measured test found. The strongest one is published by a competitor.
- UNKNOWN: prices for StreamLadder in USD, Eklipse Premium Pro and Captions plans; API terms for Kapwing, Eklipse and StreamLadder.
- Vizard's own page rendered $0 for paid plans. Its prices come from Capterra, and match Reap's report.
- Riverside's page carried a note that it may be a staging copy. Recheck before quoting.
- G2's OpusClip page redirected to a category list, so G2 is not cited.

## Sources

All verified 2026-12-23.

| S# | Title | URL | Type | Published | Used for |
|---|---|---|---|---|---|
| S1 | OpusClip pricing | https://www.opus.pro/pricing-page | official | undated | Plans, credits |
| S2 | OpusClip Virality Score help | https://help.opus.pro/docs/article/virality-score | official | undated | Score definition |
| S3 | ScaleReach review of OpusClip | https://www.scalereach.ai/blog/opus-clip-review/ | competitor, own paid test | 2026-05-01, updated 2026-10-26 | Yield, score, captions |
| S4 | Vizard pricing | https://vizard.ai/pricing | official | undated | Limits, rate limits |
| S5 | Vizard on Capterra | https://www.capterra.com/p/10009818/Vizard/pricing/ | review site | 2026 | Prices, rating |
| S6 | Klap pricing | https://klap.app/pricing | official | updated 2026-12-07 | Plans, API |
| S7 | Submagic pricing | https://www.submagic.co/pricing | official | undated | Plans, API |
| S8 | quso pricing | https://quso.ai/pricing | official | undated | Plans |
| S9 | Riverside pricing | https://riverside.com/pricing | official | undated | Plans |
| S10 | Descript pricing | https://www.descript.com/pricing | official | undated | Plans |
| S11 | Captions subscriptions | https://captions.ai/help/docs/subscriptions.md | official | undated | Plans |
| S12 | Mirage API pricing | https://captions.ai/help/docs/api/pricing.md | official | undated | API price |
| S13 | Kapwing pricing | https://www.kapwing.com/pricing | official | undated | Plans |
| S14 | Cut.Pro on Eklipse | https://cut.pro/en/blog/is-eklipse-worth-it-2026 | competitor | checked 2026-09-26 | Eklipse and StreamLadder terms |
| S15 | Eklipse vs StreamLadder | https://eklipse.gg/compare/eklipse-vs-streamladder/ | vendor marketing | updated 2026-11-30 | Detection claims |
| S16 | Reap category report | https://reap.video/reports/state-of-top-ai-video-clipping-tools-2026 | competitor | 2026-04-20, prices rechecked 2026-10-27 | Speed, Munch status |
| S17 | Vugola on Klap pricing | https://www.vugola.com/compare/klap-pricing | competitor | 2026-11-29 | Price conflict |
| S18 | Marc Andrews on the score | https://marcandrews.com/opusclip-virality-score-what-it-measures/ | reviewer with affiliate links | 2026-08-05, updated 2026-12 | Score breakdown |
| S19 | Rhapsody paper | https://arxiv.org/abs/2505.19429 | paper | 2025-05 | Limits of zero-shot selection |
| S20 | OpusClip on Trustpilot | https://fi.trustpilot.com/review/opus.pro | review site | live | Ratings, complaints |
