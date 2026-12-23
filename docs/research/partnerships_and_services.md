# Creator partnerships and alternative business models (C, D, E, G against A, B, F)

Research date 2026-12-23. Price rows: `data/service_pricing.json` (50 rows). Protocol: `docs/research/PROTOCOL.md`.

**How the pages were read.** The fetch tool returns a model-extracted answer about each page, not raw HTML, so re-check any figure or quotation on the live page before relying on it in a contract or pitch. All sources were read on 2026-12-23 through a fetch tool that sometimes serves a stored copy; where that copy is known to be older than a week, the Sources table says so. The fetch budget ran out near the end, so a few pages found by search were not opened. They are listed under Gaps and are not cited for any fact.

Tags: FACT, REPORTED, ANECDOTE, ESTIMATE (ours), UNKNOWN. Confidence: high / medium / low. A vendor's price is a FACT about its offer, not proof anyone pays it.

## 1. Conclusions

1. **D (clipping as a service) is the best first test, but only as a small flat-fee service that also covers selection, review and delivery.** Selling "clips" alone means competing with $1-6 human clips and sub-$1 software clips.
2. **A new, unknown solo provider should plan on $10-20 per finished clip and $300-600 a month for 20-30 clips.** The $1,000 a month tier exists (Vidpros, beCreatives) but belongs to vendors with teams. ESTIMATE, medium.
3. **C (streamers) is two markets.** Large streamers pay staff or view-based networks; small ones offer $1-6 a clip. Little evidence of a middle was found. Treat C as D sold to streamers: flat fee, written licence.
4. **E (revenue share) should be an upside clause, never the only pay.** Shorts revenue per view is too small, and YouTube's reused-content rule applies even with the creator's permission.
5. **G (software) has real revenue at the top and a brutal floor.** Submagic reported $8M ARR and about 15% monthly churn. Two free self-hostable projects already hold thousands of GitHub stars. A paid self-hosted niche is unproven.
6. **What AI did to prices:** software set a floor near $0.10-1 per clip, and platforms now bundle clipping free. We found no price series showing that human rates fell. That claim stays UNKNOWN.

## 2. What finished clips sell for

### 2.1 Buyer offers (what people say they will pay)

| Buyer | Pay | Work | Implied per clip | Src |
|---|---|---|---|---|
| Roblox streamer, May 2026 | $1 per clip | Clipper finds moments, captions, zooms | $1 | [S1] |
| Kick streamer (US) | $2 raw, $3 edited, approved only | 5-clip trial for $15; no timestamps | $2-3 | [S2] |
| Reaction shorts | $4, maybe $6 later, possible revenue share | Stitch, SFX, pacing | $4-6 | [S3] |
| IRL/Twitch (Greece) | $300-400 a week | 10 clips a day | $4-6 at 7 days | [S4] |
| Interview show | $600-1,000 a month | 4 multicam episodes and ~30 clips | Under $20-33, episodes included | [S5] |
| US podcast company | $20-22 an hour | 1 episode a week plus clips | n/a | [S6] |
| Nightly gaming streams | $30-50 an hour | 2-5 story-driven Shorts a week | n/a | [S7] |

FACT, high (each is the live post's own text; none states AI limits or who owns the clips). The pattern: volume clipping pays $1-6, while storytelling or full episode work pays $20-50 an hour. Competition is immediate: 10-15 proposals within a day on two posts [S2][S7], and 20-50 within two days on another [S6].

### 2.2 Vendor list prices

| Vendor | Price | Volume | Per clip (our arithmetic) | Src |
|---|---|---|---|---|
| Fiverr sellers | $10 / $15 / $40 | 1 clip | $10-40 list; one review reports 12 clips for $50 | [S8][S9][S10] |
| Clip Craft | $397/mo | 4 episodes x 10 clips, plus full edits | about $10 | [S11] |
| NexCut | $497/mo | "daily" clips | about $17 at 30 | [S12] |
| 99 Dollar Social | $99-629/mo | 4-30 | $21-25 | [S13] |
| Vidpros | $1,000 / $2,000 / $4,000 | 20-40 / 40-80 / 80-160 | $25-50 | [S14] |
| Sermon Shots | $195 / $397 | 1 / 3 a week | $45 / $31 | [S15] |
| beCreatives | $999-1,199/mo | up to 1 a business day | about $48-57 at 21 | [S16] |
| Fame Lite | $597/mo | 4 full episodes with 3 clips each | bundle | [S17] |
| REACHRIGHT | $797 / $997 | 1 / 2 clips a week plus graphics, posting | bundle | [S18] |
| Content Beta (B2B SaaS) | $3,000/mo | 50 credits of design and video | bundle | [S19] |

FACT for the list prices, high to medium. Upwork's own guide for "OpusClip editors" gives $50-200 for 5-10 clips, $300-800 for 15-25, and $800-2,500 for a monthly retainer [S20] (medium, undated). Buyers therefore already pay people to operate the cheap tool.

Two vendor claims to discount. REACHRIGHT says general freelancers cost $150-300 a clip, yet the same table says $600-1,500 a month for five a week, or about $28-69 [S21]. Vidpros reports a median order of $117 and premium orders near $498, but assumes one order equals one clip and says the figures are not a forecast [S14].

**What earns the higher prices:** episode editing, posting, graphics, a vertical (churches, SaaS), a delivery guarantee, and an account manager. Rarely the clip itself.

### 2.3 What the software floor costs

| Tool | Price | Unit cost | Src |
|---|---|---|---|
| OpusClip | Starter $15; Pro $29 monthly or $14.50 annual | 300 source minutes a month on Pro | [S22] |
| Klap | $29 for 100 clips; $189 for 1,000 (half that annually) | $0.09-0.29 a clip | [S23] |
| Klap API | $0.44 input, $0.32 per short, $0.48 per export | about $0.84 a clip for 10 exported from one video | [S24] |
| Submagic | $19-69 monthly, $12-41 annual | API $0.10-0.23 a minute | [S25] |
| Descript | $16-65 per editor | clips bundled | [S26] |
| Riverside Pro / Grow | $29 / $39 monthly | Magic Clips bundled (second-hand) | [S27] |

YouTube Studio now turns long videos into captioned vertical Shorts, with AI-suggested moments in ten countries including the US, announced for podcasters on 12 Nov 2026 [S28] (REPORTED, high). Twitch said in October 2025 that Auto Clips was in development [S29]; its current status is UNKNOWN. A podcaster's free default is now good enough to be our real competitor.

**Effect on human prices.** Upwork's 2025 data says AI video tools "have not decreased demand for video editing", while AI video generation and editing grew 329% [S30] (FACT about its own platform, medium; earnings-based, no rates given). We found no before-and-after rate series.

## 3. Human time, revisions, contract norms

- **Time per clip.** REACHRIGHT puts church do-it-yourself work at 0.8 hours of editing and 1.35 hours all-in per clip [S21] (vendor marketing, low). In 2022, a professional reported $100 for 4-5 hours on a longer streamer video, and that finding moments can take hours [S31] (ANECDOTE, old). No measured figure for AI-assisted clips was found: UNKNOWN. **Our own pipeline must measure this.**
- **Revisions.** Offers range from 1 round [S13] to 3 [S11] to unlimited [S8][S16]. Two rounds per deliverable is Vidpros's template [S32].
- **Money terms.** Deposits of 25-30% [S32][S33], net 14-15 days, 1.5% monthly late charge. The Vidpros template sets a kill fee of 25% of the balance before the first draft and 50% after, and calls these suggestions, not standards [S32]. Bonsai's template has no separate kill fee, only 14 days' notice and payment for work done [S33].
- **Ownership.** Both templates pass rights to the client on full payment [S32][S33]. 99 Dollar Social gives source files too [S13]; Vidpros's template keeps them [S32].
- **Commitment.** Month-to-month is normal for small productised plans [S13][S17][S19]. Church marketing can hold 12 months [S18].
- **Streamers.** Deals are often made in Discord messages with no contract, so work can end abruptly (2022) [S31]. Streams Charts reports payment disputes, hard-to-verify views and sudden account removals (2026) [S34].

Recommended terms (ours): paid trial; 50% up front, then monthly in advance; two rounds; 30-day notice; the client warrants it holds rights in footage, guests and music; a written licence naming platforms, editing, automation and monetisation (these map to `RightsGrant`); portfolio use by consent. A lawyer should review the template.

### Unit economics (ESTIMATE)

30 clips at $15 = $450 a month.

| Human minutes per clip, including review | Production | Revisions, calls, admin | Total | Effective gross |
|---|---|---|---|---|
| 12 | 6 h | 4 h | 10 h | $45/h |
| 30 | 15 h | 4 h | 19 h | $24/h |
| 81 (the 1.35 h figure) | 40.5 h | 4 h | 44.5 h | $10/h |

Before tax, tools and unpaid selling. **D works only if review plus fixes stays under roughly 15 minutes a clip.** That is a testable gate.

## 4. Demand, acquisition, retention

- **Acquisition.** Belkins measured 0.45% replies over 7.5M B2B cold emails in 2025, and 0.72% at firms of 0-10 people [S35]. Instantly quotes 5-10% as a general range [S36]. They count differently and both sell outreach: medium to low. One seller sent 60 Upwork proposals in three weeks: 7 conversations, 1 contract, signed on day 3 [S37] (ANECDOTE, one person, AI video rather than clipping).
- **Time to first customer (ESTIMATE, low).** At that single 1-in-60 rate, 10 proposals a day implies about a week; at half the rate and five a day, about 24 working days. Plan 2-6 weeks to a first paid trial and 1-3 months to a first retainer. Zero after 100 tailored proposals or free samples is a stop signal.
- **Sales cycle.** No source gave a clipping sales cycle by buyer type: UNKNOWN. Low-ticket plans sell by checkout [S11][S12]; REACHRIGHT and Lumina use calls or sign-off [S18][S38].
- **Retention.** Focus Digital reports monthly churn of 5.33% for content marketing (18.7-month life) and 7.57% for social (13.2 months), and 44.3% a year at agencies of 1-10 people [S39] (vendor, sample size not given, low). Vendasta found 30% of small-business clients on one product were still there after two years against 80% on four [S40] (2018, old), which implies about 4.9% monthly. **No clipping-specific churn was found.** Plan on 5-8% monthly, and worse at first.

### Who buys

| Segment | Evidence | View |
|---|---|---|
| Podcasters | Many posts and vendors [S5][S6][S11][S17] | Largest visible demand, most crowded, and YouTube now does part of it free |
| Churches | REACHRIGHT cites 800+ churches since 2016 [S18]; two priced services | **Clearest vertical willing to pay $195-997 a month.** Buyers cite volunteer burnout, 3+ clips a week and theologically sensitive editing [S21]. Specialists are established |
| B2B and agencies | Content Beta at $3,000 [S19]; Vidpros sells to agencies [S14]; FounderVideo's minimum is $5,000 [S41] | Higher prices, but for strategy and accounts. Subcontracting to one agency may be the easiest entry (inference) |
| Conferences | SlidesLive reports requests for same-day delivery [S42]; one event firm lists $1,525-6,090 packages with no clip price [S43] | Seasonal, not recurring. Clip prices UNKNOWN. Thin |
| Universities | UCSF runs an internal rate card, for example $741 a symposium talk with 2 hours of editing [S44] | In-house units and procurement are the competition. No external clip buyer found. Thin |

## 5. Model C: direct streamer programmes

| Programme | Terms | Src |
|---|---|---|
| N3on | $40-50 per 100K views; $1.4M to 303 clippers in five weeks; about 1,000 people in the network, about half reportedly paid by Kick | [S45] |
| MrBeast | $50 per 100K views to personal clippers | [S45] |
| Kick exclusive programme | Streamers apply through Discord; horizontal multistreaming disqualifies; no published rate | [S46] |
| Clavicular (Kick) | Says Kick spent roughly $700,000 in one month clipping him; unclear which programme | [S46] |
| Ludwig | Editors earn "hundreds of thousands" a year plus a share of each video | [S47] |
| Destiny (2023) | YouTube editor gets 40% or more, about $30,000 a month | [S48] |
| Content Rewards streamer campaigns | $0.50-2.00 per 1,000, clip caps $100-750, 10% fee | [S49] |

REPORTED, medium. The N3on mean is $4,620 per clipper over five weeks (ESTIMATE), but top earners took over $100,000 a month, so the typical clipper got far less.

**Pool campaigns pay far below headline rates.** From campaign snapshots [S49], our arithmetic:

| Campaign | Pool | Creators, views | Per creator | Per 1,000 views |
|---|---|---|---|---|
| Lacy 30 Day | $25,000 | 2,784; 284M | $8.98 | $0.09 |
| CORE | $20,000 | 1,185; 203M | $16.88 | $0.10 |
| Jynxzi (per view) | $15,000 | 14.5M views, gone in 3 days | n/a | $1.03 |

Means hide skew, and views may include unapproved clips. This is still the strongest warning found about model B: pool money is split thousands of ways, and good per-view budgets vanish in days.

**Reading for C.** The well-paid roles go to trusted long-term editors, not strangers. The entry route is a mid-size streamer with no editor, on a flat fee. How many of those would pay $300 a month is UNKNOWN; the small-streamer posts we found offered $1-6 a clip.

## 6. Model E: revenue share

- Median Shorts revenue is $0.07-0.20 per 1,000 views in most niches and about $0.33 for US-heavy audiences, from 274 channels [S50] (vendor data, medium).
- A 30-50% share of 1M monthly Shorts views is therefore about **$21-165** (ESTIMATE: 1,000 x $0.07 x 30% to 1,000 x $0.33 x 50%). One $450 retainer equals the whole Shorts revenue on 1.4M-6.4M views.
- YouTube's reused-content policy applies "even if you have permission from the original creator" and can cost the whole channel its monetisation [S51] (FACT, high). So the revenue must sit on the creator's own channel, or the clips need real added commentary.
- Jellysmack, the best-known scaled version, cut its Meta creator programme and staff, citing "the opacity of their new monetization model" [S52] (REPORTED, medium; the page is undated and the event predates 12 months).

Use: base fee plus a share above a baseline, paid from the creator's own analytics, with audit rights and an end date.

## 7. Model G: software

- **OpusClip:** Sacra estimates $20M 2025 revenue, up 150%; $50M raised; $215M valuation in March 2025 [S53] (medium).
- **Submagic:** $8M ARR, 13 staff, no funding, about 15% monthly logo churn, 85% net dollar retention, about 2,500 new paid customers a month, 30% lifetime affiliate commission, about $50,000 monthly ads [S54] (founder-reported, June 2025, medium). At 15% churn the mean life is about 6.7 months. That needs a constant acquisition machine we lack.
- **Consolidation:** Qlip was acquired by Livestorm and wound down (June 2026) and SuperCreator.ai was sunset (July 2026) [S55]. Reap lists Munch as discontinued [S56].
- **API niche:** already served by OpusClip, Vizard, Reap, Submagic and Klap [S57]. Reap includes API access from $9.99 a month [S56].
- **Self-hosted niche:** attention, not proven payment. OpenShorts has 10.3k stars and an MIT core [S58]; a hosted plan starts at $12 [S59]; its revenue is estimated by a third party at $7.8K a month [S60] (low). SupoClip has 4.4k stars, but its licence is noncommercial: agencies and companies need written permission [S61].

**Two consequences.** We must not use SupoClip in a service without that permission. OpenShorts's MIT core is a legal benchmark or component candidate; its `cloud/` directory is not. The unproven opening is regulated or confidential footage processed on private hardware (legal, medical, unreleased media). **No buyer evidence was found**, so it is a sales question to ask, not a product to build.

## 8. Why a buyer would pick us over OpusClip at $15-30

They are not choosing between two clip generators. They pay to stop doing the job. Supported reasons:

1. **Someone finds the right moment.** Buyers ask for editors who need no timestamps and understand the humour [S2]. OpusClip reviewers complain of missed context and poor picks [S62][S63] (ANECDOTE; small, negative-skewed samples).
2. **Someone else spends the time**, and delivery is reliable [S15][S21].
3. **Accuracy matters**: theology, medicine, finance, executives [S21 for churches; the rest is inference].
4. **Finished and posted**: brand templates, titles, files, scheduling.
5. **Private processing and a rights record.** Plausible, no buyer evidence.

Not reasons: "AI-powered", more clips, virality scores, or a lower price.

**Offer to test:** "Send one episode. Within 48 hours get 8 ready clips, each checked by a person for context, names and captions. $99, then $399 a month for 25." That is $12-16 a clip. Do not promise views.

## 9. Scores, A to G

5 is best for a new solo operator (so 5 on risk, cost, competition or human time means low). Scores are judgement; the evidence column says what each rests on.

| Criterion | A | B | C | D | E | F | G | Evidence |
|---|---|---|---|---|---|---|---|---|
| Revenue potential | 2 | 2 | 3 | 3 | 2 | 2 | 4 | A/E/F: [S50]. B: [S49]. C: [S45][S47] against [S1][S2]. D: 2.2. G: [S53][S54] |
| Time to first revenue | 1 | 4 | 3 | 3 | 1 | 1 | 1 | B pays in ~10-day rounds [S49]. C/D: [S37], thin. A/E/F need an audience first |
| Legal risk | 3 | 2 | 3 | 4 | 3 | 4 | 4 | D: the client supplies footage under contract [S32]. B: third-party rights, ad disclosure. F: own content. Mostly inference; see the legal agent |
| Platform risk | 1 | 1 | 2 | 4 | 1 | 2 | 3 | A/E: [S51]. B/C: [S34]. F: mass-produced content rule [S51]. G: [S28] |
| Ease of acquisition | 2 | 5 | 2 | 2 | 2 | 3 | 1 | B is open to join [S49]. D: [S35][S37]. G needs ads and affiliates [S54]. A/E need a creator's consent |
| Operating cost | 4 | 4 | 4 | 3 | 4 | 3 | 2 | Inference: local GPU owned; D adds sales and admin, G adds support and hosting |
| Human intervention | 3 | 3 | 2 | 2 | 3 | 3 | 2 | D: [S21] and revisions [S13]. Thin for the rest |
| Scalability | 4 | 3 | 3 | 2 | 3 | 4 | 5 | D is bound by reviewer hours. G: 13 staff at $8M [S54] |
| Recurring revenue | 2 | 1 | 3 | 4 | 2 | 2 | 3 | D: [S39][S40]. G: 15% monthly churn [S54]. B: budgets end in days [S49] |
| Competition | 2 | 1 | 2 | 2 | 3 | 1 | 1 | B: 2,784 in one pool [S49]. D: [S6]. G: [S56][S57]. F: thin here |
| Long-term value | 2 | 1 | 3 | 3 | 2 | 3 | 3 | D/C build relationships and approval data; F builds owned IP. Judgement |
| **Unweighted (max 55)** | 26 | 27 | 30 | **32** | 26 | 28 | 29 | |
| **Near-term cash weighting (max 5)** | 2.21 | 2.71 | 2.64 | **2.86** | 2.21 | 2.46 | 2.39 | time and acquisition x2; platform risk and human time x1.5 |
| **Long-horizon weighting (max 5)** | 2.43 | 2.36 | 2.79 | 2.86 | 2.36 | 2.64 | **2.93** | potential, scalability and long-term value x2 |

**Reading it.** No model scores above 3 out of 5: this is a hard business for a newcomer on every route. D is first or a near-tie on every weighting. B rises only when speed counts. G leads only if acquisition is somehow solved. Gaps under about 0.2 are noise.

**Ranking:** D, C (as D for streamers), B (as a capped learning experiment), F (already a separate project, so keep it separate), G (use internally; sell only if clients ask), then E and A about level. A and E share the same weakness: small Shorts revenue under a policy that ignores permission.

## 10. Test before building more

1. Make 8 sample clips from footage we are allowed to use. **Time every human minute.** Stop if the median exceeds 15 minutes after ten clips.
2. Choose one segment. Churches or one white-label agency look better than generic podcasters. Run 60-100 tailored proposals or samples (each send needs the operator's approval).
3. Charge for the first trial. A free pilot proves nothing about price.
4. Continue at two paying clients within 60 days with one renewal. Otherwise stop D.

## 11. Gaps

- No clipping-specific churn, sales-cycle or per-segment close-rate data.
- No time series of human clip prices, so AI's price effect is unproven.
- No measured human minutes per AI-assisted clip.
- No external price for university or conference clips; thin buyer evidence for both.
- Price willingness of mid-size streamers (roughly 100-1,000 concurrent viewers) is unknown.
- Listed prices are asks. Actual discounts and customer counts are mostly undisclosed.
- Found but **not opened** because the fetch budget ran out: two Forkoff clipping revenue case studies, Sermon Shots' Inc. 5000 post, REACHRIGHT's sermon software comparison, and several more Upwork posts. Eight Upwork posts and one Fiverr gig failed to load.
- Not assessed: tax, business registration, insurance, or the operator's own eligibility to do paid self-employed work. Settle that before invoicing anyone.

## Sources

Verified 2026-12-23 in every row. "Copy" is the stored copy's date where it was more than a week old; "copy undated" means the tool gave none.

| S# | Title | URL | Publisher type | Published | Verified | Used for |
|---|---|---|---|---|---|---|
| S1 | Twitch Clipper | https://www.onlinejobs.ph/jobseekers/job/1645289 | official (job post) | updated 2026-05-12 | 2026-12-23 | $1 a clip |
| S2 | Kick Livestream Clipper | https://www.upwork.com/freelance-jobs/apply/Kick-Livestream-Clipper-Short-Form-Video-Editor_~022134378245219811070/ | official (job post) | "yesterday" | 2026-12-23 (copy undated) | $2-3 a clip |
| S3 | Short Form Video Editor Wanted | https://www.upwork.com/freelance-jobs/apply/Short-Form-Video-Editor-Wanted-Consistent-Work_~022128210743639900818/ | official (job post) | "2 days ago" | 2026-12-23 (copy undated) | $4-6 a clip |
| S4 | Twitch / IRL Stream Clipping Editor | https://www.upwork.com/freelance-jobs/apply/Twitch-IRL-Stream-Clipping-Editor-Needed_~022095290499693429830/ | official (job post) | "last month" | 2026-12-23 (copy undated) | Weekly rate |
| S5 | Full Time Video Editor and Clipper | https://www.upwork.com/freelance-jobs/apply/Full-Time-Video-Editor-and-Clipper_~022101707405343003614/ | official (job post) | "yesterday" | 2026-12-23 (copy undated) | Monthly pay |
| S6 | Podcast Video Editor for Social Media | https://www.upwork.com/freelance-jobs/apply/Podcast-Video-Editor-for-Social-Media_~022129831360994701911/ | official (job post) | "2 days ago" | 2026-12-23 (copy undated) | Hourly rate, competition |
| S7 | Story-Driven Shorts Editor | https://www.upwork.com/freelance-jobs/apply/Story-Driven-Shorts-Editor-for-Nightly-Gaming-Streams-Extraction-Shooters-Ongoing_~022132200243876480284/ | official (job post) | "yesterday" | 2026-12-23 (copy undated) | Hourly rate |
| S8 | podcastswork gig | https://www.fiverr.com/podcastswork/edit-your-podcast-into-engaging-short-form-video-clips | vendor marketing | n/a | 2026-12-23 (copy 2026-10-23) | Price |
| S9 | asim9x_creation gig | https://www.fiverr.com/asim9x_creation/repurpose-and-edit-your-podcast-videos-into-short-form-clips-within-24-hours | vendor marketing | n/a | 2026-12-23 (copy 2026-10-23) | Price |
| S10 | david_kiki0 gig | https://www.fiverr.com/david_kiki0/do-video-clipper-twitch-clipper-stream-clipper-podcast-clipper-youtube-clipper | vendor marketing | n/a | 2026-12-23 | Price, review |
| S11 | Clip Craft podcast plan | https://whop.com/joined/clip-craft-agency-5290/products/podcast-repurposing-plan/ | vendor marketing | n/a | 2026-12-23 (copy 2026-11-09) | Retainer |
| S12 | NexCut monthly plan | https://whop.com/joined/nexcut-media/products/monthly-video-repurposing-plan/ | vendor marketing | n/a | 2026-12-23 | Retainer |
| S13 | 99 Dollar Social short-form | https://www.99dollarsocial.com/short-form-video | vendor marketing | n/a | 2026-12-23 | Retainers, terms |
| S14 | Podcast Clipping Agency Playbook | https://vidpros.com/clipping-agency/ | vendor marketing | 2026-11-28 | 2026-12-23 | Plans, order data |
| S15 | Sermon Clip Full Service | https://sermonshots.com/?p=2398 | vendor marketing | n/a | 2026-12-23 (copy undated) | Church prices |
| S16 | beCreatives pricing | https://becreatives.co/pricing/ | vendor marketing | n/a | 2026-12-23 | Retainers |
| S17 | Fame Lite | https://www.fame.so/lite | vendor marketing | n/a | 2026-12-23 | Podcast bundle |
| S18 | Sermon Sling | https://reachrightstudios.com/services/sermon-sling/ | vendor marketing | n/a | 2026-12-23 | Church prices, term |
| S19 | Content Beta pricing | https://www.contentbeta.com/pricing/ | vendor marketing | n/a | 2026-12-23 | B2B prices |
| S20 | Hire OpusClip Editors | https://www.upwork.com/hire/opusclip-editors/ | vendor marketing (marketplace) | n/a | 2026-12-23 (copy undated) | Published ranges |
| S21 | DIY vs Done-For-You Sermon Clips | https://www.reachrightstudios.com/blog/diy-vs-done-for-you-sermon-clips/ | vendor marketing | 2026-04-17, updated 2026-11-18 | 2026-12-23 | Time per clip, buying reasons |
| S22 | OpusClip pricing | https://www.opus.pro/pricing-page | official | n/a | 2026-12-23 | Price |
| S23 | Klap pricing | https://klap.app/pricing | official | n/a | 2026-12-23 | Price |
| S24 | Klap API pricing | https://docs.klap.app/pricing | official | n/a | 2026-12-23 | API price |
| S25 | Submagic pricing | https://www.submagic.co/pricing?currency=USD | official | n/a | 2026-12-23 | Price |
| S26 | Descript pricing | https://www.descript.com/pricing-new | official | n/a | 2026-12-23 | Price |
| S27 | Riverside Pricing (Castmagic) | https://www.castmagic.io/blog/riverside-pricing | vendor marketing (competitor) | prices as of 2026-08-20 | 2026-12-23 | Price, second-hand |
| S28 | YouTube Studio clips podcast episodes to Shorts | https://www.searchenginejournal.com/youtube-studio-clips-podcast-episodes-shorts/597408/0/ | reporting | Nov 2026 | 2026-12-23 | Free native clipping |
| S29 | TwitchCon San Diego announcements | https://blog.twitch.tv/2025/10/17/ten-years-of-twitchcon-here-s-what-we-announced-in-san-diego | official | 2025-10-17 (over 12 months) | 2026-12-23 | Auto Clips |
| S30 | In-Demand Skills 2026 | https://upwork.com/research/in-demand-skills-2026 | official (own platform data) | 2026-02-04 | 2026-12-23 (copy undated) | Demand |
| S31 | Underpaid editors behind Twitch streamers | https://pcgamer.com/the-underpaid-and-unrecognized-editors-behind-twitchs-biggest-streamers-want-and-deserve-more | reporting | 2022-07-16 (old) | 2026-12-23 | Norms, time |
| S32 | Freelance Editor Contract, Clause by Clause | https://vidpros.com/freelance-contract-template/ | vendor marketing (template) | 2026-11-21 | 2026-12-23 | Contract norms |
| S33 | Bonsai video editing contract | https://www.hellobonsai.com/a/video-editing-contract | vendor marketing (template) | n/a | 2026-12-23 | Contract norms |
| S34 | Manufactured virality | https://streamscharts.com/news/manufactured-virality-how-paid-clipping-networks-became-streamer-marketings-hidden-engine | reporting | 2026-05-21 | 2026-12-23 | Risk, disputes |
| S35 | Cold email response rates | https://belkins.io/blog/cold-email-response-rates.md | vendor marketing (own data) | 2025 data | 2026-12-23 (copy 2026-10-27) | Reply rate |
| S36 | Cold email reply benchmarks | https://instantly.ai/blog/cold-email-reply-rate-benchmarks | vendor marketing | 2026-01-19, updated 2026-07-01 | 2026-12-23 | Reply rate |
| S37 | First paid AI video client on Upwork | https://higgsfield.ai/@elaris/blogs/how-i-got-my-first-paid-ai-video-client-on-upwork-in-3-days-60-proposals-real-numbers | community | 2026-12-18 | 2026-12-23 | Proposal funnel |
| S38 | Lumina podcast clipping | https://luminaclippers.com/podcast-clipping-agency | vendor marketing | n/a | 2026-12-23 | $5,000 minimum |
| S39 | Average marketing agency churn | https://focus-digital.co/average-marketing-agency-churn/ | vendor marketing | 2026-11-11 | 2026-12-23 | Churn |
| S40 | Client churn study | https://www.vendasta.com/markdown/blog/vendasta-client-churn-study.md | vendor marketing (own data) | 2018-05-24 (old) | 2026-12-23 | Retention |
| S41 | FounderVideo on Clutch | https://clutch.co/profile/foundervideo | community (reviews) | n/a | 2026-12-23 | B2B minimum |
| S42 | More value from event recordings | https://hello.slideslive.com/blog/how-to-get-more-value-from-your-event-recordings | vendor marketing | n/a | 2026-12-23 | Conference demand |
| S43 | Conference packages | https://minnow-turkey-3enz.squarespace.com/conference-packages | vendor marketing | n/a | 2026-12-23 (copy 2026-11-18) | Event prices |
| S44 | UCSF video production fees | https://edtech.ucsf.edu/document/video-production-fees-by-project-type-nov-2025-v2-pdf | official | fees revised 2024-07-01 (over 12 months) | 2026-12-23 (copy undated) | University in-house cost |
| S45 | N3on spending millions on clippers | https://www.tubefilter.com/2026/04/29/n3on-spending-millions-stream-clippers-tiktok-kick/ | reporting | 2026-04-29 | 2026-12-23 | Programme terms |
| S46 | Kick clipping program | https://win.gg/kick-clipping-program/ | reporting | 2025-11-12, updated 2026-11-26 | 2026-12-23 | Kick programme |
| S47 | Ludwig on editor pay | https://www.dexerto.com/youtube/ludwig-explains-why-he-pays-his-youtube-editors-hundreds-of-thousands-3389582/ | reporting | 2026-07-21 | 2026-12-23 | Editor pay |
| S48 | Destiny on editor's share | https://sportskeeda.com/esports/news-there-s-got-lot-people-living-apartment-wondering-drugs-sells-destiny-reveals-youtube-editor-bags-40-revenue | reporting | July 2023 (old) | 2026-12-23 (copy undated) | Revenue share |
| S49 | Get Paid to Clip Streamers | https://contentrewards.com/articles/get-paid-clip-streamers.md | vendor marketing (campaign data) | snapshots Nov 10 to Dec 15, 2026 | 2026-12-23 | Campaign rates, pools |
| S50 | Shorts RPM vs long-form | https://air.io/en/air-data-findings/youtube-shorts-rpm-vs-long-form-how-much-do-shorts-earn-in-2026 | vendor marketing (own data) | 2026-09-16 | 2026-12-23 | Shorts revenue |
| S51 | YouTube channel monetization policies | https://support.google.com/youtube/answer/1311392?hl=en | official | last noted change 2025-07-15 (over 12 months) | 2026-12-23 | Reused, mass-produced content |
| S52 | Jellysmack scales back creator program | https://businessinsider.in/tech/news/jellysmack-is-laying-off-staff-as-it-scales-back-its-creator-program/articleshow/114434680.cms | reporting | undated, refers to 2024 | 2026-12-23 (copy undated) | Revenue-share precedent |
| S53 | OpusClip (Sacra) | https://sacra.com/c/opusclip/ | reporting (analyst estimate) | 2025 data | 2026-12-23 (copy 2026-10-27) | Revenue, funding |
| S54 | Submagic interview (Latka) | https://getlatka.com/interviews/submagic-david-zitoun-2025 | reporting (founder interview) | 2025-06-05 (over 12 months) | 2026-12-23 | ARR, churn |
| S55 | AI Graveyard 2026 | https://tooldirectory.ai/ai-graveyard/2026 | community | 2026 | 2026-12-23 | Closures |
| S56 | State of AI clipping tools | https://reap.video/reports/state-of-top-ai-video-clipping-tools-2026 | vendor marketing | 2026-04-29, updated 2026-10-30 | 2026-12-23 | Prices, Munch |
| S57 | Best video clipping APIs | https://www.opus.pro/blog/best-video-clipping-apis | vendor marketing | 2026-11-12 | 2026-12-23 | API field |
| S58 | OpenShorts repository | https://github.com/mutonby/openshorts | official | n/a | 2026-12-23 (copy 2026-12-05) | Stars, licence |
| S59 | OpenShorts site (linked mirror host) | https://openshorts.84-8-216-188.sslip.io/ | vendor marketing | checked 2026-07-27 | 2026-12-23 (copy 2026-10-25) | Hosted price |
| S60 | OpenShorts on Starter Story | https://www.starterstory.com/businesses/openshorts | reporting (automated estimate) | Dec 2026 | 2026-12-23 | Revenue estimate |
| S61 | SupoClip repository | https://github.com/FujiwaraChoki/supoclip | official | n/a | 2026-12-23 (copy 2026-12-02) | Stars, licence |
| S62 | Clip Opus on Trustpilot | https://ca.trustpilot.com/review/clip.opus.pro | community (19 reviews) | mostly 2023-2025 | 2026-12-23 (copy 2026-10-16) | Complaints |
| S63 | OpusClip reviews (eesel) | https://www.eesel.ai/blog/en/opusclip-reviews.md | vendor marketing | 2025-10-08, updated 2026-09-27 | 2026-12-23 | Complaints |

Rows used only in the JSON: Upwork's general editor cost guide, Resonate Recordings, AWISEE, TheWrap and OpusClip's agency list. Each was opened on 2026-12-23 and carries its URL there.
