# Independent critic's review

Written 2026-12-23 by the agent whose job is to argue against the project. Protocol: `docs/research/PROTOCOL.md`. Not legal advice. Tags: FACT, REPORTED, ESTIMATE (ours, arithmetic shown), JUDGEMENT, UNKNOWN.

## Verdict

1. **Do not run this as a clipping business.** The work the software automates is not what gets paid. The page's audience is.
2. **Freeze the software as a business system.** Keep the engine for owned footage and as an open-source tool, on a short time box.
3. **One commercial route deserves a test:** a small flat-fee service (model D). It should start by hand and does not need this codebase.
4. **Test cheaply first.** The experiments in section 8 need no money, account or post.

## 1. The finding that should decide it

promote.fun publishes submissions, denials, views and money paid. Two of its pages, read live on 2026-12-23, side by side:

| | WWE Main Event [C1] | Apple TV "12 12 12" [C2] |
|---|---|---|
| Who may join | No page screening stated | "Only movie niche pages will be accepted" |
| Who cuts the clips | The clipper, from full episodes | Nobody: "Post the provided clips" |
| Rate per 1,000 | $1.00 | $2.50 |
| Submitted / denied | about 2,600 / 298 | 374 / 120 |
| Views | 3.6M | 9.4M |
| Paid | $3,573.64 in ten weeks, more than half the budget unspent | $16,000, exhausted |
| **Paid per submission** | **about $1.37** | **$42.78** |

FACT for the counts, high. They are different brands, platforms and rates, so this is not a controlled test. The rate explains a factor of 2.5. The rest of the 31-fold gap is mainly views per post: about 1,400 against about 25,000.

**The campaign that paid 31 times more per post needed no clipping at all.** The buyer supplied finished clips and paid for access to screened pages. The campaign that wanted clipping paid coffee money.

It is not one odd case. Across the 16 finished campaigns in `CAMPAIGN_DATABASE.md`, $98,720 went to 2,330 submissions: **$42 each pooled, $43 at the median, range $16 to $120** (ESTIMATE from our table; of those 16 pages only C2 was re-read for this review). Our own documents never computed this number, and it is the most important one we have. It says the business is owning trusted niche pages. This project has built an editing engine.

## 2. First principles

A clip earns money when four things meet: rights, an account people see, a payer, and a clip worth watching. Ask which is scarce.

| Input | Scarce? | Does our software produce it? |
|---|---|---|
| Edited clips | No. $0.27 per publishable clip from a subscription (`COMPETITOR_ANALYSIS.md`) | Yes. **This is all it produces** |
| Compute | No | It uses it |
| Rights | Yes, and granted by people | No. It records them |
| Accounts with reach | **Yes. This is the asset** | No |
| Payers | Yes. They pay pages, or a person they trust | No |
| Judgement about a moment | Partly | Unproven |

More supply of the abundant input does not raise income. In a pool it lowers everyone's: Lacy's round ending 2026-12-21 had 29,249 approved clips from 3,584 creators and 439.4M views the day before it closed, sharing $25,000 [C3]. That is $0.057 per 1,000 views and **$0.85 per approved clip**, before the fee (ESTIMATE). The next $30,000 round showed 541 creators within a day of launch [C4].

**The product and the rules point in opposite directions.** Captions, reframing, punch-ins and templates are what a factory automates. They are also what YouTube ("minor technical edits, or template-based bulk changes") and Meta name as not enough. The more efficient the factory, the closer it sits to the definition of what is being suppressed.

## 3. What the unit economics turn on

Value per hour = net pay per submission x 60 / human minutes per submission. Software can only move the minutes.

| Case | Net per submission | 5 min | 10 min | 15 min | 30 min |
|---|---|---|---|---|---|
| Open campaign, small pages (WWE $1.37, less an assumed 10% fee) | $1.24 | $15/h | $7/h | $5/h | $2/h |
| Marketplace median clip ($7.90 [C5], less 13.6% denials and the fee) | $6.14 | $74/h | $37/h | $25/h | $12/h |
| Screened page ($42) | about $36 | not a clipping job: the time went into building the page | | | |

ESTIMATE. To clear $20 an hour, a small page needs under four human minutes per submission **including** reading the brief, checking rights, disclosure, posting and submitting inside 30 minutes. The median clip needs under about 18.

**Read the $7.90 with care.** It is Content Rewards' own figure from 371 campaigns that already had 20 or more approved clips. It excludes rejected clips and unspent campaigns, and the page does not say whether it is a median of clips or of campaigns [C5].

**Free local compute saves about $80 a month** at 300 clips ($0.27 each). A subscription costs less than one hour of engineering. Any argument that begins with the GPU is over at that line.

## 4. Where our research is weak

### Bias in the sources
- **One vendor supplies the picture.** Content Rewards wrote 10 of the 56 sources in `CLIPPING_INDUSTRY.md`, 9 of 24 in `CAMPAIGN_DATABASE.md` and 11 of 28 in `PAYOUT_MECHANICS.md`, and its articles carry nearly all the central figures. It sells the marketplace.
- **Finished campaigns are survivors.** We measured payout on campaigns that spent their budgets. On 6 December 28% of live ones had spent nothing.
- **Named earners are survivors.** N3on's 303 were selected people working for one of the highest payers.
- **"New account" medians are survivors too.** The sample kept accounts that posted 20 or more videos. The ones that quit are absent.
- **Service prices lean low.** Public job posts show buyers who are strangers looking for the cheapest hand. Retainers won by referral never appear on Upwork. We did not talk to one buyer.
- **The rival benchmark (62% publishable) comes from a competitor**, on 76 clips. Its 95% interval is about 51% to 72%.
- **Quotes came through a page-reading model, often from stored copies.** The Instagram exception had been broadened in our notes (corrected today; section 10).

### Too pessimistic
- **"$30 per clipper" measures effort as much as pay.** The same marketplace says the typical clipper had about 3 approved clips in a campaign [C5]. Someone who submits 100 is not that person. Treat $30 as proof that most people quit, not as a wage.
- **The $0.20 planning rate is contradicted by our only open-campaign data.** WWE paid $0.99 per 1,000 counted views, five times the model. `PAYOUT_MECHANICS.md` says so and keeps the lower number. It also multiplies a minimum-payout loss by a budget loss taken from pay per counted view, which may already include clips under the minimum. Without that factor the new-account case is about $0.37 and the base case $0.62 (ESTIMATE). Plan on **$0.20 to $0.90**, and expect views, not leakage, to be the constraint.
- **One edit can be posted to three platforms** where the brief allows it, so pay per clip *made* can exceed pay per submission.

### Too optimistic
- **The base case uses 8,600 views per clip.** That is the marketplace's average approved clip, pulled up by outliers. A new page saw about 1,400.
- **The payout history predates full enforcement.** YouTube's reach change was announced on 1 October 2026 with no start date. Its effect on campaign views is unmeasured.
- **Model D's lead is noise.** It scores 2.86 against 2.71 for B, and our own file calls gaps under 0.2 noise. Its weakest score is finding customers, which is the step that decides whether it exists.
- **The $12 to $16 a clip offer has no buyer evidence.** YouTube Studio now does a version free.
- **24 "commercially authorised" grants sounds like a market. It is not.** Nine are game publishers, which never clear a streamer's video. Eight are Japanese or Korean talents and agencies, whose clips need fluent subtitling for audiences we do not know. Seven are archives, open films, astronomy and conference talks. Not one is a major Western streamer.
- **Permission to monetise is not monetisation.** Nanashi Ink and Re:AcT allow ad revenue only where the platform's own terms are respected, and YouTube's reused-content rule applies "even if you have permission from the original creator".

## 5. Legal and operational risks, by how likely they are to hurt

| Risk | Why it is real here | Mitigation that works |
|---|---|---|
| **Contract shifts the risk to the clipper** | You warrant music and third-party rights, are "solely responsible" for FTC compliance, and a brand that supplied the footage owns the approved clip. Approval is not promised | Only brand-supplied footage; never build a library on it |
| **Correlated ban** | One creator account per person; related accounts judged together; a fraud flag freezes pay | Cap money outstanding per organiser at $100. Accept that the income can go to zero in a day |
| **Copyright** | $750 to $30,000 a work, up to $150,000 if wilful, if registered in time. One podcast episode can exceed years of clip income | No grant, no render. Keep this gate whatever else is dropped |
| **Automation terms** | Clipping.net removes automated posts, X excludes content "created or posted using automated means", and TikTok does not accept upload tools for your own accounts | Post by hand. The "autonomous" part of the plan has no lawful home on these platforms |
| **Disclosure against the brief** | Some briefs ban logos of any kind or dictate the caption. A burned-in "Ad" may cost approval, and leaving it out is the clipper's liability | Reject any brief that will not accept an on-screen disclosure in writing |
| **Defamation by selection** | Models pick conflict and accusation, because those score well | Hard block on accusations about private people; a human reads the full context |
| **Self-deception** | Tests and gates pass while nobody watches a clip. This has happened before (`LESSONS.md`) | Judge only on clips a stranger rates |

## 6. What a capable operator with free compute really has

**Worth something**
- **Low marginal cost for a measurement programme.** Few clippers can score thousands of candidate moments and check them against outcomes.
- **Ability to train a selector.** On 13,000 podcast episodes, prompted frontier models struggled and small models fine-tuned on in-domain data did much better [C6]. That is a real technical opening, and it needs skill and a GPU. It is a research result, not yet a business.
- **Private processing**, if a buyer with confidential footage exists. No such buyer was found.
- **Discipline on rights and records**, valuable only to a client who has been burned.

**Worth nothing here**
- Free compute; more clips; caption styles; virality scores; multi-model fallback; an autonomous agent; dashboards; payout ledgers for income that does not exist.
- Agent orchestration. A buyer cannot see it and a platform penalises it.

**The missing advantage is the one that pays:** an audience, or a relationship with a creator. Neither is a software problem.

## 7. Is the software worth finishing?

**As a clipping business: no.** About 20,000 lines, tests included, exist for a business whose first month our research puts at $0 to $30 per new account.

**For narrower uses: yes, if it is cut down.**

| Part | Decision |
|---|---|
| Ingest, transcribe, select, reframe, caption, render, QA on **owned or public-domain** footage | Finish to "a stranger would post this". Cap: 40 hours |
| Selection benchmark with human ratings | Finish. It is the only part that could be new |
| Rights registry and render gate | Keep as is |
| Campaign discovery, submission, publishing connectors, payout reconciliation, scenario engine, dashboard, agent operation | **Stop now.** Do not delete, do not extend |

Best use, in order: (1) cutting Shorts from the operator's own long-form originals, where rights, reuse and permission problems vanish; (2) an open-source local clipper with an honest public benchmark; (3) a private aid if model D is ever cleared and sold. If none is wanted, stop entirely: a $15 subscription covers occasional use.

## 8. Cheapest experiments

None of these needs money, an account, a post or a message.

| # | Question | Method | Settled when | By |
|---|---|---|---|---|
| E1 | Are our clips good enough? | 100 clips from owned, public-domain or CC BY footage. Two people who did not build the tool rate each "post as is / light fix / no", blind, mixed with random windows | 73 or more of 100 as is. At 100 clips that puts the lower 95% bound above the rival's 62% | 2027-01-22 |
| E2 | How many human minutes? | Time every minute in E1, including rights, context and disclosure checks | Median 10 or less, 90th percentile 20 or less | 2027-01-22 |
| E3 | Does selection beat chance? | Held-out videos; compare with uniform and loudest-window baselines, against human picks | Precision at 5 at least twice the best baseline, interval excluding zero gain | 2027-01-22 |
| E4 | Do open campaigns pay small pages? | Twice a week for four weeks, a person reads 30 public campaign pages and records budget left, clippers and, on promote.fun, submissions, approvals and paid. No sign-up, no crawler | Median paid per submission on **unscreened** campaigns of $5 or more | 2027-01-29 |
| E5 | Does early entry matter? | From the same log: days from launch to 80% spent | Median of 7 days or more. If shorter, only full-time watchers win | 2027-01-29 |
| E6 | Who buys clips at $15 or more? | Four weeks of public job posts, logged by price, vertical and whether human selection is asked for | 20 or more distinct buyers at $15 a clip or $300 a month | 2027-01-29 |
| E7 | Did the rules move? | Re-read YouTube's reused-content, Partner Program and Shorts pages after the change | Any new exception for licensed clips | 2027-02-05 |

E4 settles the most for the least. It asks whether WWE's $1.37 is typical of campaigns a stranger can enter. If it is, model B is dead without a single clip posted.

**First reading, 2026-12-24. A one-day snapshot, not the four-week log; the due dates stand.** Working and sources: `docs/research/demand_evidence.md`.

| # | Bar | Snapshot | Reading |
|---|---|---|---|
| E4 | Median $5 per submission, unscreened | $30.08 over 13 campaigns ($1.38 to $73.68) | Passes as written, but does not answer the question. Views per post match the screened group, so these are not small pages. Where the clipper makes the clip: $11.89 over 3, and WWE $1.38 |
| E5 | Median 7 days to 80% spent | 3 days to fully spent, 16 campaigns | Fails. If the log agrees, kill criterion 3 closes model B on this alone |
| E6 | 20 distinct buyers | 37; 20 without full-time and staff jobs; 14 at $15 a clip | Passes as written, with no margin once jobs are removed |

WWE is therefore not typical of campaigns without stated screening. It is the lowest of the three where the clipper does the clipping. From here the log should also record views per post, who cuts the clips, and whether a buyer wants an employee.

**What these cannot settle:** real reach on a new page, and whether a buyer pays. Both need a live pilot, which waits for the operator's yes.

## 9. Go or no-go

| Model | Verdict | Reason | What would change it |
|---|---|---|---|
| **A** Clip channels on ad revenue | **NO-GO** | Reused content is ineligible even with permission, and from 2027-02-01 Shorts pay nothing below 10M qualified views in 90 days | A channel that is commentary first, on public-domain footage. That is model F |
| **B** Paid campaigns | **NO-GO now** | A new page earns about $1 to $2 a submission; the $42 campaigns want established pages and supply the clips | E4 at $5 or more, and E2 at 10 minutes or less. Then one pilot: 60 submissions, no spend |
| **C** Working for streamers | **NO-GO** | Strangers are offered $1 to $6 a clip; the good roles go to trusted editors | A named streamer asks first and accepts model D terms |
| **D** Clipping service | **HOLD: the only conditional go** | Clean rights, a paying customer, no platform risk. Capped by hours and unproven demand | E1, E2 and E6. Start by hand with a cheap tool |
| **E** Revenue share | **NO-GO** | A 30-50% share of 1M monthly Shorts views is $21 to $165 | Only as an upside clause inside D |
| **F** Original content | **GO as an unmonetised internal use; HOLD on money** | Owned footage removes the three worst problems | The platform thresholds: 1,000 subscribers and 8,000 hours or 20M Shorts views |
| **G** Selling the software | **NO-GO as a product; GO as a time-boxed open-source release** | $15 rivals, free tools with thousands of stars, about 15% monthly churn at a leader | Three unprompted requests from organisations that must process footage privately |

## 10. The strongest case for proceeding

Stated as its best advocate would.

1. **Money is really moving.** 16 campaigns paid $98,720 for 2,330 posts, in public, at $42 each. That is ordinary editing-gig money per post, with no client calls.
2. **Most competitors barely try.** About three approved clips each. Persistence, clean submissions and fast rejection of bad campaigns may beat the median without any genius.
3. **The marketplace median works at our speed.** $7.90 a clip and ten human minutes is about $37 an hour before tax and withheld money. Few clippers have the reading, rights and QA work already automated.
4. **The pages are buildable.** The $42 campaigns reward a page with a real niche audience. A disciplined operator could grow one with owned or public-domain material plus genuine commentary, which also passes the originality tests.
5. **Little cash is at risk.** Compute is free and the code exists. The downside is time.
6. **Selection may be learnable**, and few clippers can train for it.

**Why it does not win.** Points 1 and 4 are arguments for building an audience, not a factory; the editor matters least where the pay is best. Point 3 assumes a new page earns the median, and the one open campaign we can see paid under a fifth of that. Point 5 ignores that time is the scarce resource, and that one bad strike or claim outweighs a year of clip income. Points 2 and 6 are honest unknowns, and E1 to E4 test them for nothing.

## 11. Kill criteria

House rules. They are fixed today so that they cannot be moved later.

**Before a live pilot**
1. **2027-01-22:** fewer than 62 of 100 clips usable as is, or a median above 15 human minutes: stop engine work for good and use a subscription. From 62 to 72: one fix inside the hours cap below, one retest on **new** footage, then anything under 73 is a stop.
2. **2027-01-22:** selection does not beat the best baseline on held-out video: drop every claim about picking moments.
3. **2027-01-29:** median paid per submission on unscreened campaigns below $5, or median time to 80% spent under 7 days: model B closed for 2027.
4. **2027-01-29:** fewer than 20 buyers at $15 a clip: model D closed; no outreach.
5. **Hours:** 40 more engineering hours in total from today. At 40, ship what exists or archive it.
6. **2027-06-30:** no pilot started by then: archive the commercial documents and connectors, and start any later attempt from fresh data.

**During a live pilot**
7. **B:** stop at 60 submissions or 45 days, whichever is first, if cash *received* is under $5 per submission or under $20 per human hour. Stop at once on any strike, ban, rights claim or unpaid balance over 30 days.
8. **D:** stop at 100 tailored proposals or 60 days without two paying clients and one renewal, or if delivered work earns under $25 an hour for two months running.
9. **All models:** never spend more on accounts, tools or promotion than has already been received.

**Never waived:** no scraping or posting around a platform's terms, no bought views, no clip without a disclosure where money is possible.

## 12. Verification for this review

Opened 2026-12-23. "Live" is an uncached read; "copy" is the date of the stored copy the fetch tool returned.

| # | Claim | Verdict | Exact words on the page | Read |
|---|---|---|---|---|
| 1 | YouTube reused content applies even with permission | Confirmed | "This policy applies even if you have permission from the original creator." | copy 12-23 |
| 2 | Partner Program from 2027-02-01; 10M floor | Confirmed on three official pages | "8,000 qualified watch hours in the last 365 days, or 20M qualified Shorts views in the last 90 days"; "at least 10 million qualified Shorts views in the last 90 days" | copies 12-21, 12-21, 12-23 |
| 3 | API privacy default, 2026-11-02 | Confirmed, one exception added | "the uploaded video's privacy status defaults to `public`"; "Certain uploads might default to `private` based on creator account settings" | copy 12-22 |
| 4a | 10% fee | Confirmed for per-view and pool campaigns; per-post and retainer campaigns of $5,000 or more are free | "CR charges a 10% Creator fee on CPM and Pool Campaign payouts." | copy 12-23 |
| 4b | No automatic approval | Confirmed | "If a Submission stays Pending for more than 7 days, CR may also review it." "We do not guarantee that we will intervene" | copy 12-23 |
| 4c | 30-minute window | Confirmed | "You must submit a post within 30 minutes of publishing it." | copy 12-23 |
| 4d | Brand owns approved clips | Confirmed **only where the brand supplied the footage** | "the Brand owns the final edited Clip you create and post." | copy 12-23 |
| 4e | Clipper responsible for disclosure | Confirmed | "You are solely responsible for making sure your Clip complies with FTC endorsement rules." | copy 12-23 |
| 5 | Totals | Confirmed as company claims of 2026-11-10, not audited | "$18 million+ paid to creators"; "600,000+ creators have posted at least one submission" | copy 12-23 |
| 6 | X Revenue Sharing ended; automation excluded | Confirmed | "Creator Revenue Sharing sunset on September 7, 2026."; ineligible if it "Was created or posted using automated means" | copies 12-23 |
| 7 | Instagram repost rule | Rule confirmed, **our exception was wrong** | "repeatedly (10 or more times in the last 30 days)"; "will not impact a set of publishers we've identified who have licensing agreements and/or explicit permissions" | copy, date unknown |
| 8 | TikTok and self-use tools | Confirmed on an older copy; a live read was not possible | "A utility tool to help upload contents to the account(s) you or your team manages." listed as not acceptable | copy 10-27 |
| 9 | Campaigns, seeded random draw plus Modo Rips | 6 of 7 match. **Terror on Tubi was wrong.** Matches: Modo Rips, Gurudev, TimTheTatMan, Tommy & Paulina, Topps (pool size; no end date shown) and WWE. TimTheTatMan's budget had fallen from $7,513 to about $5,394 within the day | see campaign pages | live or same-day |
| 10 | Grants | 7 of 7 readable pages match: Nanashi Ink, Voice of America (public domain, not a licence), ESA/Hubble, Re:AcT, Capcom, CD PROJEKT RED, ESO | Nanashi Ink: "広告や投げ銭機能といったプラットフォーム上のシステムを利用して金銭的利益を得ること"; VOA: "produced exclusively by the Voice of America is in the public domain"; ESA/Hubble: "Creative Commons Attribution 4.0 International license" | copies 12-23 or undated |

**Not verified.** DOROKUSA's guideline (the page returned only its opening). Higgsfield 20VC (only an October copy was served) and UFC Content (no campaign data returned). The Lacy pool's 21 January end date appears on neither campaign page we read. Capcom's and CD PROJEKT RED's policies date from 2021 and 2020.

**Corrected in our files today**
- Instagram's exception, in `platforms_meta_x_snap.md` (three places), `PLATFORM_MONETIZATION.md` and `platform_programmes.json`: it covers only publishers Instagram has itself identified. A licence alone does not protect the account.
- Terror on Tubi, in `CAMPAIGN_DATABASE.md` and `campaigns.json`: $1.50 on TikTok and Instagram, $0.50 on YouTube, not $1.00.
- Lacy pool, in the same two files plus `CREATOR_PERMISSIONS.md` and `creator_permissions.json`: newer payout figures; the recorded grant covers only the round that ended 2026-12-21.
- Nanashi Ink and Re:AcT, in `creator_permissions.json`: the condition that monetising must respect platform and third-party terms was missing.
- YouTube API default, in `platforms_youtube_tiktok.md` and `PLATFORM_MONETIZATION.md`: account settings can still make an upload private.

## Sources added by this review

| # | Title | URL | Type | Published | Verified |
|---|---|---|---|---|---|
| C1 | WWE - Content | https://www.promote.fun/campaigns/wwe-content | official campaign page | launched 2026-10-15 | 2026-12-23, live |
| C2 | TV Show (12 12 12) | https://www.promote.fun/campaigns/tv-show-2 | official campaign page | launched 2026-12-11 | 2026-12-23, live |
| C3 | Lacy clipping campaign | https://contentrewards.com/articles/lacy-clipping-campaign.md | vendor | data 2026-12-20 | 2026-12-23 |
| C4 | $30,000 Lacy Pool Campaign | https://contentrewards.com/c/campaigns/9994e5a7-0b76-4ff9-92ee-3d86a9640abf | official campaign page | launched about 2026-12-22 | 2026-12-23 |
| C5 | Does clipping actually make money | https://contentrewards.com/articles/does-clipping-actually-make-money | vendor | data 2026-12-14 | 2026-12-23 |
| C6 | Rhapsody: highlight detection in podcasts | https://arxiv.org/abs/2505.19429 | paper, abstract only | 2025-05 | 2026-12-23 (copy 10-05) |

Every other figure comes from the documents named beside it.
