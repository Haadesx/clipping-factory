# Do buyers pay, and do open campaigns pay small pages?

Read 2026-12-24. **This is a one-day snapshot, not the four-week log that E4 and E6 ask for.** Rows: `data/demand_log.json` (79) and `data/campaign_payouts.json` (29). Protocol: `docs/research/PROTOCOL.md`. Counts are ours, from those files.

## The answer

**A. Yes, buyers post at that price. Few are buying a service, and every post draws a crowd.**

| Test | Distinct buyers, last 90 days | Bar: 20 |
|---|---|---|
| E6 as written: $15 a clip or $300 a month | **37** | passes |
| The same without full-time and staff jobs | **20** | exactly met |
| $15 or more a clip | **14** | not met |
| $15 or more a clip, price per video stated, read with high confidence | **6** | not met |

**B. On paper yes, in practice not shown.** Campaigns that state no page screening paid a median of **$30.08 per submission**, six times the $5 bar. But those pages draw as many views per post as the screened ones, so they are not small pages. Where the clipper had to cut the clips, the median was **$11.89**, and the largest such campaign paid **$1.38**. Budgets were gone in a median of **3 days**, which fails E5 (7 days).

**What it means.** A small service is worth testing by hand at about $25 a clip, not $12 to $16. An automated campaign business still is not.

## A. Buyers

### What was read
- Posts from 72 buyers were opened; 64 are dated 25 September to 24 December 2026. Two posts by one buyer count once. [S1-S9] (2026-12-24, high)
- Sources of the 64: YT Jobs 19, OnlineJobs.ph 14, Freelancer.com 13, Upwork 11, Twine 3, Workana 2, others 2.
- Seven more Upwork posts are in the file from search titles only (`snippet_only`). They count nowhere.
- Upwork dates come from the number in the address. It matched the printed date on all six posts where a title showed one (ESTIMATE, high).

### Prices
| Group (64 buyers) | Buyers |
|---|---|
| Clears $15 a clip | 14 |
| Clears $300 a month, part-time or a set output | 6 |
| Clears $300 a month, but it is a job | 17 |
| Only the top of the range clears | 3 |
| Below, $1 to $6 a clip or revenue share only | 7 |
| Priced per bundle, or the unit is unclear | 11 |
| No price given | 6 |

- Among the 14, the median low end is **$28** and the median midpoint **$60**. Four name a price "per project" and do not say clearly that it means one Short.
- Ten of the 14 come from one board, YT Jobs. Its own count agrees: 20 Shorts posts had a median of $63 per project, middle half $48 to $231. [S2] (vendor's own data of 2026-11-16, medium)
- One of the 14 looks like a price test: five near-identical briefs from one city at $12.50 to $120 a clip. [S4] (inference, medium)

### Who pays $15 or more
| Vertical | Of 14 |
|---|---|
| Business, finance, technology, education | 6 |
| Stories and entertainment | 5 |
| Podcast channel, premium brands, not stated | 1 each |

**Churches: none.** No sermon-clip post from the last 90 days could be read. `partnerships_and_services.md` called churches the clearest paying vertical, on vendor prices. Treat that as unproven. [S10] (medium)

### What they ask for that a tool does not do
- **Choose the moment.** 33 of 64 want the editor to find it, often "without timestamps". Of the 20 service-like buyers, 9 do.
- **Judge the story.** "I care much more about taste and storytelling ability" (October); "We care far more about your ability to recognize great content than flashy editing" (August, outside the count). [S2]
- **Match one style**, and leave effects out: "No flashy transitions, emoji captions or meme edits." [S1]
- **Be right.** Zero caption errors, local spelling, finance terms.
- **Turn around in 24 to 72 hours**, with one revision. Few ask for posting.

**AI:** 50 of 64 say nothing. Nine welcome or want it in the work, three of them for finding or cutting clips. None bans AI-assisted clipping. One food brand bans AI art, and one agency wants applications written without AI.

### Competition
- Freelancer.com: 17 to 148 bids, median **63** over 13 posts. Two clips for about $200 drew 114. [S4] (high)
- Upwork: "20 to 50" on 5 of 11 posts, "10 to 15" on 3. [S1] (high)
- ESTIMATE: this search found about 7 service-like posts a month. If one tailored proposal in 20 wins, that is one client in three months. The search missed posts, so the true number is higher.
- Nearly every post addresses one editor, not a service, and one refuses agencies outright. [S1]

### The offer that fits
**Buyer:** a business, finance, technology or education expert, or a company podcast, who records talks or interviews every week.

**Offer:** "Send one recording. In 48 hours get 8 vertical clips. A person picks each moment and checks names, numbers and captions. One revision round. **$200 for the first batch, then $25 a clip.**"

- $25 is the most common low end among the 14 (4 of 14). At 30 human minutes a clip it earns $50 an hour before selling time (ESTIMATE).
- Say plainly that AI drafts the cuts and a person decides. Nobody asked for "AI clips", and few objected.
- Do not compete on volume. The agency that wants up to 60 a month pays about $11 each. [S1]

## B. Campaigns

promote.fun publishes submissions, denials, views and payments. All 26 campaigns with submissions on its list were covered; 25 were re-read live. [S11] (high)

| Group | Campaigns | Median per submission | Range | Median views per post | Denied (pooled) |
|---|---|---|---|---|---|
| No page screening stated | 13 | **$30.08** | $1.38 to $73.68 | 30,137 | 13.2% |
| of these, footage or clips supplied | 10 | $38.81 | $18.00 to $73.68 | 33,696 | 13.5% |
| of these, clipper must make the clip | 3 | **$11.89** | $1.38 to $16.13 | 5,961 | 13.0% |
| Page screening stated | 13 | **$57.22** | $21.05 to $124.26 | 30,556 | 15.5% |

Screened means the public text names accepted niches, a suitable page type or a language. An older campaign whose text was not re-read is in neither group. Medians are ESTIMATES from the table.

### Why $30 does not answer the question
1. **"Unscreened" pages are not small.** Views per post match the screened group almost exactly. The same accounts show up in the submission lists of both groups.
2. **The full rules are hidden.** The Rules tab opens only after joining. The visible "10,000 followers" and "6 months old" lines behind the lock are placeholder text, not a rule of any campaign.
3. **A few pages take the money.** The top three earned 75%, 55%, 49% and 37% in the four campaigns whose leaderboard was read.
4. **Most submissions earned little.** WWE holds 2,600 of the 4,623 submissions in the unscreened group, at $1.38.
5. **Views after the money is gone pay nothing.** In one campaign a page with 246,100 views earned $10.50. The 9 December trailer, frozen on day 5, shows it.

| Leaderboard ranks 4 to 13 | Median per post |
|---|---|
| WWE (clipper cuts) | $2.57 |
| Movie Trailer, 9 Dec (TikTok) | $6.51 |
| Podcast with a TV/film guest | $7.75 |
| Movie Trailer, 18 Dec (Instagram) | $80.77 |

Lower ranks were not read, so typical earnings are below these.

### Other marketplaces
- **Content Rewards** shows no submission or denial counts. Its Lacy pool was open to anyone and self-cut: 29,249 approved clips shared $25,000, so **at most $0.85 each**. [S12] (vendor, medium)
- Its own median is $7.90 per approved clip and about $22 per clipper per campaign. Rejected clips are left out. [S13] (vendor, medium)
- No other marketplace with public submission counts was found.

### Speed
Sixteen fully spent campaigns with a readable end lasted 1 to 12 days, median **3**. The end is the earnings freeze or the newest submission, so 80% was spent sooner. The slow ones are the self-cut ones: WWE has 57% left after ten weeks, Jonny Stanback 68% after two.

## What this settles

| Test | Bar | Snapshot | Reading |
|---|---|---|---|
| E4 | $5 median, unscreened | $30.08 | Passes as written. The measure does not find small pages, so it does not clear plan B |
| E5 | 7 days to 80% spent | 3 days to 100% | **Fails.** The critic's rule closes plan B on this alone if the log agrees |
| E6 | 20 buyers | 37, or 20 without jobs | Passes as written, on the bar with no margin |

For the log: record views per post and who cuts the clips, and count jobs apart from service work.

## Strongest evidence against
- **A:** a job post is not a sale. 17 of the 37 are jobs. Nearly all want a person, not a supplier. Without the jobs the bar is met exactly, and one row read differently changes it.
- **B:** the only campaign with thousands of open, self-cut submissions pays $1.38.

## Confidence
Buyers exist at $15 or more: high. Twenty of them would buy a service: low. Campaign counts: high. That small pages earn like the median: low. Speed: medium, one marketplace in one December.

## Gaps
- **Refused, not worked around:** Reddit; most live Upwork posts; two Podnews posts; three Workable posts; Mediabistro; one Workana list. Reddit copies on other sites were skipped on purpose.
- **Not covered:** X, Discord, LinkedIn and referrals. Searches there returned people's profiles, not posts.
- Most job pages came as stored copies and through a page-reading model. Open a post before relying on its words. Relative dates are converted, some within a few days.
- Non-dollar prices use rough rates of ours: AUD 0.65, GBP 1.30, EUR 1.15, INR 0.0115.
- YT Jobs shows no applicant counts. No post shows whether anyone was hired at the price.
- The paid page-reading service ran out of credits; the remaining campaign pages were read in a normal browser, signed out.

## Sources

| S# | Title | URL | Publisher type | Published | Verified | Used for |
|---|---|---|---|---|---|---|
| S1 | Upwork job posts (12 read) | one address per row in `data/demand_log.json` | official (job posts) | Sep to Dec 2026 | 2026-12-24, stored copies | prices, asks, proposals |
| S2 | YT Jobs posts (22 read) and pay study | https://ytjobs.co/blog/how-much-does-a-youtube-video-editor-cost | official (job posts); vendor data | 2026-11-16 | 2026-12-24 | prices, asks |
| S3 | OnlineJobs.ph posts (15 read) | in the log | official (job posts) | Jul to Dec 2026 | 2026-12-24, stored copies | wages, asks |
| S4 | Freelancer.com projects | in the log; repeat posts: https://www.freelancer.com/projects/tiktok/Edit-one-viral-quality-vertical and https://www.freelancer.com/projects/video-editing/cut-vertical-captioned-podcast-clips | official (job posts) | Oct to Dec 2026 | 2026-12-24, stored copies | prices, bids |
| S5 | Twine projects | in the log | official (job posts) | Dec 2026 | 2026-12-24 | agency and podcast buyers |
| S6 | Workana projects | in the log | official (job posts) | Dec 2026 | 2026-12-24 | retainers |
| S7 | Pitchlo post | in the log | official (job post) | Dec 2026 | 2026-12-24 | sports shorts |
| S8 | Company careers pages (2) | in the log | official | one undated | 2026-12-24 | per-clip ladder, AI use |
| S9 | Podnews post | in the log | official (job post) | undated, expired | 2026-12-24 | not counted |
| S10 | Church jobs board | https://www.crtvchurchjobs.com/jobs | official (job board) | live | 2026-12-24 | churches hire staff, no clip buyer seen |
| S11 | promote.fun campaigns | https://www.promote.fun/campaigns | official campaign pages | live | 2026-12-24 | payouts, screening, leaderboards |
| S12 | Lacy clipping campaign | https://contentrewards.com/articles/lacy-clipping-campaign.md | vendor marketing | data 2026-12-20 | 2026-12-24 | open pool payout |
| S13 | Does clipping actually make money | https://contentrewards.com/articles/does-clipping-actually-make-money | vendor marketing | data 2026-12-14 | 2026-12-24 | median per approved clip |
