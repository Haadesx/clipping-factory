# Platform monetisation: YouTube Shorts, long-form YouTube, TikTok

Research date: 2026-12-23. All pages opened that day unless marked. Tags: FACT, REPORTED, ANECDOTE, ESTIMATE, UNKNOWN. Machine-readable: `data/platform_programmes.json`.

**How to read the evidence.** Pages were read through WebFetch, which often serves a stored copy (the copy date is in the Sources table) and returns text through an extraction model. Quotes below are as returned. Re-read any quote on the live page before using it in a contract, appeal or dispute.

**TikTok's own help and legal pages refused automated reading** (robots rules): the Creator Rewards support page, the US programme terms and Creator Academy. They were not worked around. TikTok programme rules therefore rest on TikTok newsroom posts (dated 2024), TikTok's policy filing with the New York Attorney General (2026), TikTok developer and Shop pages, and secondary sites. Where only a secondary site supports a claim, confidence is `medium` or `low`.

## 1. Bottom line

1. **1,000,000 views on a new account pays $0 from both platforms.** Confidence high for YouTube, medium for TikTok.
2. **Ordinary streamer clips are ineligible for platform ad money even with the streamer's permission.** YouTube says so in terms: "This policy applies even if you have permission from the original creator." [S1] high.
3. **On 2027-02-01 YouTube Shorts ad income gets a floor of 10M qualified views per 90 days**, for every channel, existing members included [S2][S3][S4]. Below it, Shorts pay nothing from the pool. high.
4. **The money for a small clip channel is in campaign or direct pay**, not platform pay: about $225-$1,800 per 1M views before tax, if the clips are accepted and per-clip caps do not bind (section 7).
5. **Two API facts the project probably has wrong.** (a) YouTube lifted the private-only lock on unaudited API uploads on 2026-11-02, and an upload with no privacy value now defaults to *public* [S11]. (b) TikTok lists a tool that uploads to accounts "you or your team manages" as **not acceptable** for its posting API [S16].

## 2. Two YouTube rule sets, five weeks apart

| | Until 2027-01-31 | From 2027-02-01 |
|---|---|---|
| Entry to ad + Premium revenue | 1,000 subs, plus 4,000 qualified watch hours / 12 months **or** 10M qualified Shorts views / 90 days [S5] | 1,000 subs, plus **8,000** hours / 365 days **or** **20M** Shorts views / 90 days [S2][S3] |
| Shorts pool, month to month | No recurring view floor stated | **10M qualified Shorts views in the 90 days ending on the 15th of the month before the earning month** [S4] |
| Below the floor | n/a | "If you miss this threshold, you will **not** be removed from YPP" [S2]; long-form earnings continue; Shorts pool share stops until the channel is back above 10M [S3] |
| Fan funding / Shopping tier | 500 subs + 3 public uploads / 90 days + 3,000 hours or 3M Shorts views / 90 days [S6] | Unchanged [S2] |
| New terms | - | Must be accepted by 2027-01-31 to keep fully monetising [S2] |

All FACT, high. UNKNOWN: how YouTube treats an application submitted under the old thresholds but still in review on 1 February. Review is "typically in about 1 month" [S5], so an application made today probably lands on the boundary.

**What the floor means (ESTIMATE).** 10M / 90 = about 111,000 qualified views a day. At $0.18 RPM that floor is worth 10,000,000 / 3 / 1,000 x $0.18 = about **$600 a month**. That is the smallest Shorts ad income an eligible channel at that RPM can have; anything smaller is zero.

## 3. YouTube rules in detail

### 3.1 Eligibility, geography, age, identity
- FACT high: no active Community Guidelines strikes, 2-Step Verification, advanced features access, one linked AdSense for YouTube account, residence where YPP is available [S5]. The US is included [S6].
- FACT high: for ads, "Be at least 18 years old, or have a legal guardian older than 18" who handles AdSense payment; memberships, Super Chat and Super Thanks need 18 [S7].
- FACT high: a rejected channel may appeal within 21 days or re-apply after 30 days; 90 days after a later rejection [S5].
- FACT high: only public Shorts seen in the Shorts Feed count to the threshold [S5].

### 3.2 Duration
- FACT high: a Short is square or vertical and up to three minutes [S8]. Wider formats are long-form. No minimum length found (UNKNOWN).
- FACT high: a Short over one minute with an active copyright claim of any type is blocked worldwide and cannot be monetised [S8][S4].

### 3.3 Reused content (the main risk) and inauthentic content
Current page text [S1], FACT high:
- Definition: channels "that repurpose content that's already on YouTube or another online source" without significant original commentary, substantive change or added value.
- **Not allowed: "Clips of moments from your favorite show edited together with little or no narrative".**
- **Not allowed: "Short videos you compiled from other social media websites".**
- Not allowed: non-verbal reactions, unmodified downloads, promoting other people's content, content uploaded many times by others.
- **Minimal edits: "Taking someone else's content, making minimal changes, and calling it your own original work" violates the guideline.**
- Test: "If you borrow content from someone else, you need to change it significantly to make it your own."
- Allowed: "Reaction videos where you comment on the original video"; "Edited footage from other creators where you add a storyline and commentary"; critical reviews using clips.
- Scope: removal can apply to the **whole channel**, and to related channels, including "any new channels you create, and channels that you appear on regularly."
- Reviewers look at main theme, most viewed videos, newest videos, biggest share of watch time, metadata and the About section.

**What changed and when.**
- 2025-07-15: "repetitious content" was renamed "inauthentic content"; the reused-content rules did not change [S1][S22].
- July 2026: guidance rewritten around three labels: generic or repetitive content; "unsatisfying or off-putting" content; AI personas giving expert advice on sensitive topics. Tubefilter reports no material rule change [S21] REPORTED medium. Content must "Not be mass-produced, generic, repetitive, or manipulative." [S1]
- 2026-10-01: recommendation change. YouTube said it would "reduce the reach of content re-uploaded from other creators without adding anything of your own" [S20] REPORTED medium. Narration that only describes the screen, "minor technical edits, or template-based bulk changes" are not enough [S22] REPORTED medium. **This hits reach, so it also hurts campaign-paid clips, not just ad income.**

**Implication for this project (inference).** Captions, reframing, punch-ins, silence cuts and templates are what a clip factory automates, and they are what YouTube calls minor technical or template edits. They help retention. They do not create eligibility.

### 3.4 Copyright and Content ID
- FACT high: the claimant may block, monetise or track; claims apply per video and "usually don't impact your channel or account"; strikes come from valid removal requests, not claims [S9].
- FACT high: undisputed, "After 5 days from the claim date, any held revenue is released to the claimant." A dispute within 5 days holds all revenue; later disputes hold it only from the dispute date [S10].
- FACT high: monetised content needs "all the necessary rights to commercially use all visual and audio elements" [S12]. A streamer's permission does not cover music playing on stream, game publishers, guests or react content (inference). Game footage depends on publisher licences; otherwise use "must be minimal" or tied to step-by-step commentary [S13].

### 3.5 Revenue mechanics
- FACT high: long-form Watch Page ads 55% of net [S14]. Shorts: "Monetizing creators will keep 45% of their allocated revenue, regardless if music was used or not." [S4] Fan funding 70% [S14].
- FACT high, Shorts music split: no music, 100% of a Short's associated revenue goes to the Creator Pool; one track, half; two tracks, one third; the rest covers music licensing [S4]. (The no-music figure is implied by the page's example.)
- FACT high: YouTube's own worked example gives $405 for 1M engaged views. It is hypothetical, not a rate [S4].
- FACT high, view definitions: public views count from the first frame of playback; **earnings use eligible "engaged views"; YPP thresholds use "qualified views"** [S15][S11]. YouTube names both terms but the pages opened do not define them: UNKNOWN. Analytics may show far fewer qualified than public views.
- FACT high, views that never earn: non-original Shorts, "such as unedited clips from others' movies or TV shows", reuploads from YouTube or elsewhere, compilations with nothing original, bot views, advertiser-unfriendly content [S4].

### 3.6 Can a new account earn at once; retroactive pay
- FACT high, Shorts: "Shorts views accrued prior to accepting the Shorts Monetization Module are not eligible for Shorts ad revenue sharing." [S4] **Never retroactive.** Revenue on those Shorts is kept by YouTube or used for music licensing [S4].
- Long-form: the page says a channel below the tier is "not yet eligible to receive a share of the revenue" [S5]; no retroactive payment is described. medium.

### 3.7 Payout and tax
- FACT high: threshold $100; method selection and address check at $10; identity check from $0 [S17]. PIN arrives by post in 2-3 weeks [S18].
- FACT high: prior-month earnings post on the 7th-12th and are paid on the 21st-26th [S14][S19]. Methods: EFT, wire, cheque, Western Union, by country [S19].
- FACT high: US creators with valid tax information have nothing withheld; an individual account without it can lose 24% of worldwide earnings. Non-US payees: 0-30% on US-viewer earnings [S23]. Forms include W-9 or W-8, then 1099-MISC, 1099-K or 1042-S.

### 3.8 AI labels, sponsorship, spam, limits
- FACT high: "We require creators to disclose AI-generated or altered content that seems realistic." Captions, scripts and cosmetic edits are exempt; cloning **your own** voice is exempt. Repeated failure can mean removal or YPP suspension. The label alone does not reduce earnings eligibility [S24].
- FACT high: paid placements, sponsorships and endorsements need the paid-promotion box; viewers see a 10-second label; "We'll still run ads against these videos." [S25] Branded content is anything influenced by a partner "in exchange for something of value" [S26]. The policy does not mention clipping campaigns. A per-view clip payment plainly fits the wording (inference), so tick the box.
- FACT high: branded-content restrictions cover gambling and financial services, among others [S26]. This matters where a casino or trading brand funds a clip campaign.
- FACT high, spam: automation or AI used to "churn out high volumes of similar content with minimal changes" is barred, as is re-posting from other platforms without original value, and "coordinated networks of channels". Three strikes in 90 days can end the channel [S27].
- FACT high: a daily upload limit exists across desktop, mobile and API, and varies "by country/region or channel history"; the number is not published [S28].
- Multiple channels are not banned as such in the pages opened, but penalties follow the owner across channels [S1].

### 3.9 YouTube Data API: the brief's premise is out of date
- FACT high: on 2026-11-02 uploads from unverified projects became "no longer restricted to private viewing mode", reversing the 2020 rule, and "the uploaded video's privacy status defaults to public" when none is given, though "certain uploads might default to private based on creator account settings" [S11]. The compliance page confirms "you don't need an audit to upload public or unlisted videos within your default quota." [S29]
- FACT high: default quota is 100 `videos.insert` calls a day in its own bucket, 100 `search.list` calls, and 10,000 units for everything else [S30]. The old "1,600 units per upload, about 6 a day" is dead. More quota needs an audit [S29].
- **Action: always send `privacyStatus` explicitly and fail closed if it is missing.** An uploader that relied on the old lock as a safety net will now publish.

## 4. TikTok rules in detail

### 4.1 Creator Rewards Program
| Item | Value | Tag, confidence |
|---|---|---|
| Age | 18+ [S31] | FACT high (2024 post, older than 12 months; matches 2026 secondary [S32]) |
| Followers / views | 10,000 followers and 100,000 views in the last 30 days [S31][S32] | FACT high |
| Account | Personal account in good standing; not business, government or political [S31][S32] | FACT / REPORTED medium |
| Countries | US, UK, Germany, Japan, South Korea, France, Mexico, Brazil [S32] | REPORTED medium |
| Video length | Over one minute [S31]. US terms reportedly say "at least 1 minute" [S32], so use 61 s or more | FACT high |
| Excluded formats | Duet, Stitch, Photo Mode, ads, paid promotion and **sponsored content** [S32] | REPORTED medium |
| Qualified view | Unique view of 5 s or more; from the eight countries; not paid, fraudulent or "not interested"; search views need 30 s [S32][S33] | REPORTED medium |
| Per-video minimum | 1,000 For You views (EEA terms: 1,000 qualified views) [S32] | REPORTED medium |
| Payout | $50 minimum, paid on the 15th of the next month to TikTok balance [S32]; PayPal or bank [S34] | REPORTED medium |
| Identity and tax | Payment account in your own name plus tax documents [S32] | REPORTED medium |
| Loss | 5 violations in 30 days blocks eligibility; 5 in total is permanent; outstanding rewards are forfeited [S32] | REPORTED medium |
| Retroactive pay | No source says pre-enrolment views are paid. Treat as no | UNKNOWN, assumed no, medium |

**Reward formula.** FACT high: originality, play duration, search value, audience engagement [S31]. Originality is "quality content unique to the creator". No official RPM exists.

### 4.2 Original versus reused
- FACT medium (undated stored copy): "you should only post your own work"; ineligible for the For You feed: "unoriginal or reproduced content that does not have any new or creative changes." [S35] The 2026 New York filing also lists "Unoriginal Content" as For You-ineligible and bars "reposts of copyrighted or trademarked material without permission" [S36] FACT high.
- REPORTED medium: programme review flags content "copied from others, or with minimal original input or edits", and clips with someone else's watermark [S32].
- ANECDOTE low: in May 2026 creators complained of "unoriginal content" removals on videos they say they filmed themselves, with fast appeal denials [S37]. False positives look plausible, so a clip account should expect worse.
- Losing For You eligibility is worse than losing rewards: it removes the views too.

### 4.3 Labels, sponsorship, automation, accounts
- FACT high: "We require clear labeling when AI or editing is used to realistically depict people or scenes." "If you're promoting a product, brand, or business, you must use TikTok's content disclosure setting." [S36]
- FACT medium: accounts operated "in bulk" or "through unauthorized automation" are not allowed; several accounts are allowed, but not to "bypass our rules or their enforcement" [S35].
- FACT high, Content Posting API: "All content posted by unaudited clients will be restricted to private viewing mode." [S38] Unaudited clients: up to 5 users per 24 hours, `SELF_ONLY` only [S16]. After audit, "typically around 15 posts per day/ creator account" [S16]. Users must expressly consent before upload; no added brand watermark [S16].
- FACT high, **"Not acceptable: A utility tool to help upload contents to the account(s) you or your team manages."** [S16] A self-use uploader should expect to fail the audit. Plan on manual posting, or on an already-audited third-party scheduler (not verified here).

### 4.4 Other TikTok routes
| Route | Gate | Relevance to clips |
|---|---|---|
| Shop affiliate (US) | 18+, US-based, 1,000 followers; pilot restrictions under 5,000 followers (pilot video quota is inconsistent between pages); up to 30 shoppable videos a day after; ID and tax details to withdraw [S39][S40] FACT high | Pays commission on sales, not views. Commission rate UNKNOWN |
| Subscription | 18+, 10,000 followers and 100,000 views in the past month, or a separate LIVE route [S41] FACT medium (2024) | Needs fans of *you*. Revenue split UNKNOWN |
| LIVE gifts | 1,000 followers, 18+ [S42] REPORTED low (2021) | Not a clip product. Current split UNKNOWN |
| Tips / video gifts | 100,000 followers at 2021 launch [S42] REPORTED low | Current status UNKNOWN |

## 5. RPM ranges
| Surface | Low | Mid | High | Basis | Confidence |
|---|---|---|---|---|---|
| Shorts, per 1,000 views | $0.07 | $0.18 | $0.33 | AIR Media-Tech, 274 channels: most niches $0.07-$0.20, US audience $0.328, gaming about $0.17 [S43]. Four named creators $0.15-$0.30 [S44] | medium |
| Long-form, per 1,000 views | $1.25 | $3.00 | $5.50 | Gaming $1.25-$3.42 [S43]; named creators $3.33 and $5.50 [S44] | medium-low |
| TikTok, per 1,000 **qualified** views | $0.18 | $0.90 | $2.69 | Three dashboard anecdotes ($0.18, $0.24, $2.69) and a 35-creator median: $0.26 base, $0.90 with Additional Reward [S33] | low |

AIR sells creator services and the TikTok sample is small and self-selected. None of these samples is clip channels. YouTube's August 2026 change to counting views at first play [S11] may lower RPM per public view on newer data.

**Qualified share on TikTok.** No measured figure found. Vendor rule of thumb is 30-70%, midpoint 50% [S45] low. Used below as an assumption.

## 6. Why permission and platform eligibility are separate tests

| Test | Question | Who decides | What passing gives you |
|---|---|---|---|
| Copyright | May you use this footage, commercially? | Each rights holder (streamer, music, game, guests); finally a court | Protection from claims, strikes and suits, within the licence |
| Platform eligibility | Did *you* add enough for us to pay you? | YouTube or TikTok reviewers, under contract | A share of ad money |

YouTube's words [S1]:
> "Reused content is separate from YouTube's Copyright enforcement"

> The policy is "not based on copyright, permission, or fair use."

> "This policy applies even if you have permission from the original creator."

So a channel with no claims can still be demonetised, and a licensed clip can still be reused content. The reverse also holds: strong commentary can pass the reused-content test and still be claimed, because it does not license the footage or the music. TikTok splits it the same way: reposts "without permission" break the IP rule, while content with no "new or creative changes" loses the For You feed whoever owns it [S35][S36].

A written licence is still worth having. It prevents takedowns, allows the streamer to allowlist the channel or release claims, and is what makes direct or campaign pay possible. It does not unlock ad revenue.

## 7. "New account, edited streamer clips, 1,000,000 genuine views: what do I receive?"

Assumptions: 1M views in total on one platform, one channel, US-resident adult with valid tax forms, before income tax. All dollar figures are ESTIMATE.

| Case | YouTube Shorts | Long-form YouTube | TikTok Creator Rewards | Confidence |
|---|---|---|---|---|
| 1. New, unqualified account | **$0** | **$0** | **$0** | high / high / medium |
| 2. Monetised, ordinary clips | **$0 expected.** $70-$330 if it slips past review, until 2027-01-31 | **$0 expected.** $1,250-$5,500 if it slips past | **$0 expected.** $54-$1,883 if over 1 min and it slips past | high on the rule, low on the slip-through figures |
| 3. Monetised, transformative commentary | **$70-$330, mid $180** until 2027-01-31; then **$0 unless the channel holds 10M qualified views / 90 days** | **$1,250-$5,500, mid $3,000** | **$54-$1,883, mid $450** | medium / medium-low / low |
| 4. Explicit commercial permission | **Same as case 2: $0 expected.** Permission adds $0 of ad money; add commentary and it becomes case 3 | same | same | high on the rule |
| 5. Authorised paid campaign | **$225-$1,800, mid $900** from the campaign across many clips; **about $270 if one clip gets all the views** under a typical $300 cap; **$0 if rejected or the budget is gone** | same per-view maths if the campaign takes long-form | same campaign money; sponsored posts are reportedly excluded from Creator Rewards, so no stacking | medium-low |
| 6. Direct pay from a creator | **$400-$500** at reported per-view rates; $0 without a written deal | negotiated, UNKNOWN | same $400-$500 | low-medium |

### Arithmetic
- **Case 1.** YouTube: 1M is 10% of the current 10M gate and 5% of the coming 20M gate, and pre-acceptance views never pay [S4]. TikTok: enrolment needs 10,000 followers first. A 1M-view clip could supply the 100,000 views and some followers, but those views are not documented as payable later.
- **Cases 2 and 3, Shorts.** 1,000 x $0.07 / $0.18 / $0.33 = $70 / $180 / $330. RPM is already after YouTube's cut. At the low end nothing is paid out until the balance passes $100.
- **Cases 2 and 3, long-form.** 1,000 x $1.25 / $3.00 / $5.50 = $1,250 / $3,000 / $5,500. 1M long-form views is a much harder result than 1M Shorts views; do not compare the rows as equal effort.
- **Cases 2 and 3, TikTok.** Low 300,000 qualified x $0.18 = $54. Mid 500,000 x $0.90 = $450. High 700,000 x $2.69 = $1,883. Using the base-only median, 500 x $0.26 = $130, so a cautious planning figure is $130-$450. Any clip under one minute = $0.
- **Case 5.** Content Rewards lists $0.25-$2.00 per 1,000, $1.00 in the middle, 10% creator fee, typical $300 cap per clip, range $100-$750 [S46] (vendor page: evidence of offers, not of earnings). Uncapped: 1,000 x $0.25 / $1.00 / $2.00 x 0.9 = $225 / $900 / $1,800. One viral clip at $1.00: min($1,000, $300) x 0.9 = $270 (assumes the fee applies after the cap). **Caps mean 20 clips at 50,000 views beat one clip at 1M.**
- **Case 6.** N3on reportedly pays $40-$50 per 100,000 views, MrBeast $50 per 100,000 [S47] REPORTED medium. 10 x $40 / $50 = $400 / $500. Whether those deals are flat, capped or invite-only is not established here. Retainers and per-clip fees: UNKNOWN.
- **Stacking.** In cases 5 and 6 YouTube still runs ads on sponsored videos [S25], but the reused-content rule still applies, so add $0 unless case 3 is also met.

## 8. Rules most likely to kill a clip channel
1. YouTube reused content: whole-channel demonetisation, permission irrelevant, reaches related channels [S1].
2. The 10M / 90-day Shorts floor from 2027-02-01 [S4].
3. Reach cuts: YouTube's October 2026 re-upload change [S20], TikTok's For You ineligibility [S35][S36]. These cut campaign income too.
4. YouTube spam policy on automated volume with minimal changes: a termination risk, not just a money risk [S27].
5. Third-party claims (music, game, react content): any claim on a Short over 60 seconds blocks it worldwide [S8]. **This collides with TikTok's over-one-minute rule**, so one master for both platforms is riskier than two cuts.
6. TikTok's bar on self-use posting tools and bulk automation [S16][S35].

## 9. Gaps
- TikTok's current help, Creator Academy and US programme terms were refused; section 4.1 needs a person to read them in a browser. Priority: retroactive views, sponsored-content exclusion, originality wording for clips.
- YouTube does not define "qualified" or "engaged" view on the pages opened.
- Treatment of YPP applications pending on 2027-02-01.
- No RPM data specific to clip channels; no measured TikTok qualified share.
- YouTube's reused-content community FAQ returned no body text.
- LIVE gift and Subscription revenue splits, and Shop commission rates.
- The shared WebFetch budget ran out once during this work. Individual campaign pages were not opened; case 5 relies on the marketplace's own summary.

## Sources
Verified 2026-12-23 in every row; "copy" is the date of the stored copy WebFetch returned, where given.

S# | title | URL | publisher type | published | verified | used for
---|---|---|---|---|---|---
S1 | YouTube channel monetization policies | https://support.google.com/youtube/answer/1311392?hl=en | official | latest dated note 2025-07-15 | 2026-12-23 | reused and inauthentic content
S2 | Changes to the YouTube Partner Program | https://support.google.com/youtube/answer/12843009?hl=en | official | undated | 2026-12-23 (copy 12-21) | 2027 changes
S3 | YPP updates 2027 (YouTube Blog) | https://blog.youtube/news-and-events/youtube-partner-program-updates-2027-new-opportunities-earn/ | official | 2026-08-10 | 2026-12-23 | 2027 thresholds
S4 | YouTube Shorts monetization policies | https://support.google.com/youtube/answer/12504220?hl=en | official | undated | 2026-12-23 (copy 12-21) | pool, 45%, music, ineligible views, 10M rule
S5 | YPP overview and eligibility | https://support.google.com/youtube/answer/72851?hl=en | official | undated | 2026-12-23 | current thresholds, review
S6 | Expanded YPP overview | https://support.google.com/youtube/answer/13429240?hl=en | official | undated | 2026-12-23 (copy 12-21) | 500-sub tier
S7 | How to earn money on YouTube | https://support.google.com/youtube/answer/72857?hl=en | official | undated | 2026-12-23 (copy 12-21) | age
S8 | Three-minute Shorts | https://support.google.com/youtube/answer/15424877?hl=en | official | undated | 2026-12-23 (copy 12-21) | duration, claimed Shorts blocked
S9 | Learn about copyright claims | https://support.google.com/youtube/answer/6013276?hl=en&co=GENIE.Platform%3DDesktop | official | undated | 2026-12-23 (copy 12-14) | Content ID effects
S10 | Monetization during claim disputes | https://support.google.com/youtube/answer/7000961?hl=en | official | undated | 2026-12-23 (copy 12-21) | revenue on claims
S11 | YouTube Data API revision history | https://developers.google.com/youtube/data/revision_history | official | entries to 2026-11-16 | 2026-12-23 (copy 12-22) | API private lock removed, view counting
S12 | What content can I monetize | https://support.google.com/youtube/answer/2490020?hl=en | official | undated | 2026-12-23 (copy 12-18) | commercial rights
S13 | Video game and software content | https://support.google.com/youtube/answer/138161?hl=en | official | undated | 2026-12-23 (copy 12-18) | game footage
S14 | YouTube partner earnings overview | https://support.google.com/youtube/answer/72902?hl=en | official | undated | 2026-12-23 (copy 12-19) | 55/45/70, pay dates
S15 | How engagement metrics are counted | https://support.google.com/youtube/answer/2991785?hl=en | official | undated | 2026-12-23 (copy 12-19) | views, engaged, qualified
S16 | TikTok Content Sharing Guidelines | https://developers.tiktok.com/docs/en/content-sharing-guidelines | official | undated | 2026-12-23 (copy 10-27) | API audit, self-use bar
S17 | AdSense payment thresholds | https://support.google.com/adsense/answer/1709871?hl=en | official | undated | 2026-12-23 (copy 12-21) | $100, $10, $0
S18 | Steps to getting paid | https://support.google.com/adsense/answer/1709858?hl=en | official | undated | 2026-12-23 (copy 12-20) | PIN, identity
S19 | Payment timelines for AdSense | https://support.google.com/youtube/answer/7164703?hl=en | official | undated | 2026-12-23 (copy 11-25) | dates, methods
S20 | YouTube cracks down on clipping channels (Dexerto) | https://www.dexerto.com/youtube/youtube-cracks-down-on-clipping-channels-in-shorts-update-prioritizing-original-content-3415700/ | reporting | 2026-10-05 | 2026-12-23 | reach change
S21 | Inauthentic content update (Tubefilter) | https://www.tubefilter.com/2026/07/13/youtube-inauthentic-content-monetization-policy-update/ | reporting | 2026-07-13 | 2026-12-23 | July 2026 rewrite
S22 | Original Shorts, reposted clips (Search Engine Journal) | https://searchenginejournal.com/youtube-original-shorts-reposted-clips-reach/591774/ | reporting | 2026-10 | 2026-12-23 | Creator Insider wording
S23 | US tax requirements for YouTube earnings | https://support.google.com/youtube/answer/10391362?hl=en | official | undated | 2026-12-23 (copy 12-21) | withholding
S24 | Disclosing use of GenAI content | https://support.google.com/youtube/answer/14328491?hl=en&co=GENIE.Platform%3DDesktop | official | undated | 2026-12-23 (copy 12-21) | AI label
S25 | Paid placements, sponsorships, endorsements | https://support.google.com/youtube/answer/154235?hl=en-QA | official | undated | 2026-12-23 (copy 11-30) | paid promotion
S26 | YouTube Branded Content Policies | https://support.google.com/youtube/answer/17596007?hl=en | official | undated | 2026-12-23 (copy 12-21) | branded content
S27 | YouTube spam policy | https://support.google.com/youtube/answer/2801973?hl=en | official | undated | 2026-12-23 | mass posting, networks
S28 | Upload YouTube videos | https://support.google.com/youtube/answer/57407?hl=en&co=GENIE.Platform%3DDesktop | official | undated | 2026-12-23 (copy 12-14) | upload limit
S29 | Quota and compliance audits | https://developers.google.com/youtube/data/guides/quota_and_compliance_audits | official | updated 2026-11-23 | 2026-12-23 | audit not needed for public
S30 | API quota calculator | https://developers.google.com/youtube/v3/determine_quota_cost?hl=en | official | updated 2026-12-03 | 2026-12-23 (copy 12-22) | 100 uploads a day
S31 | Introducing the new Creator Rewards Program | https://newsroom.tiktok.com/en-us/introducing-the-new-creator-rewards-program | official | 2024-03-18 (over 12 months old) | 2026-12-23 | eligibility, formula
S32 | Creator Rewards requirements (Tally Terms) | https://tallyterms.com/blog/tiktok-creator-rewards-program-requirements | secondary, vendor marketing; cites US terms of 2026-07-20 | 2026-09-28 | 2026-12-23 | programme detail
S33 | TikTok Creator Rewards RPM (Influencer Marketing Hub) | https://influencermarketinghub.com/tiktok-creator-rewards/ | secondary, vendor marketing | updated 2026-12-22 | 2026-12-23 | RPM, qualified view
S34 | How to join Creator Rewards (Toptal) | https://www.toptal.com/creator/post/how-to-join-the-tiktok-creator-rewards-program | vendor marketing | undated | 2026-12-23 | withdrawal methods
S35 | TikTok Community Guidelines, Integrity and Authenticity | https://www.tiktok.com/community-guidelines/en/integrity-authenticity | official | undated stored copy, may predate the 2026-09-24 version | 2026-12-23 | unoriginal content, automation, accounts
S36 | TikTok policy filing, Q1-Q2 2026 (NY Attorney General) | https://ag.ny.gov/sites/default/files/social-media-policy-report/2026-q1q2-tiktok-inc-policy-1.pdf | official filing; guidelines annex partly cut | terms 2026-07-15, guidelines 2026-09-24 | 2026-12-23 | IP, AI label, disclosure, feed ineligibility
S37 | Creator Rewards disqualification (Baller Alert) | https://balleralert.com/tiktok-creator-rewards-disqualification/ | reporting of creator complaints | 2026-05-06 | 2026-12-23 | false positives
S38 | TikTok Content Posting API, get started | https://developers.tiktok.com/docs/en/content-posting-api-get-started | official | undated | 2026-12-23 (copy 10-27) | private-only until audit
S39 | TikTok Shop Creator Eligibility Policy | https://seller-us.tiktok.com/university/essay?knowledge_id=6939143037667118 | official | 2026-09-25 | 2026-12-23 (copy 11-21) | Shop affiliate
S40 | Before becoming a TikTok Shop creator | https://seller-us.tiktok.com/university/essay?knowledge_id=7608640301074219&lang=en | official | "10/09/2026" | 2026-12-23 (copy 11-20) | commission withdrawal
S41 | Subscription expansion | https://newsroom.tiktok.com/en-us/empowering-creators-and-fostering-communities-with-the-expanded-subscription-feature | official | 2024-09-23 (over 12 months old) | 2026-12-23 | Subscription
S42 | TikTok tips and gifts (TechCrunch) | https://techcrunch.com/?p=2241456 | reporting | 2021-12-01 (old) | 2026-12-23 | LIVE gifts
S43 | Shorts RPM vs long-form, 274 channels (AIR Media-Tech) | https://air.io/en/air-data-findings/youtube-shorts-rpm-vs-long-form-how-much-do-shorts-earn-in-2026 | vendor marketing with stated sample | 2026-09-16 | 2026-12-23 | RPM
S44 | Shorts vs long-form revenue (Digiday) | https://digiday.com/media/how-youtube-shorts-revenue-compares-to-long-form-video-revenue-for-creators | reporting | 2025-02-25 (over 12 months old) | 2026-12-23 | named RPMs
S45 | TikTok pay per view (Soundstripe) | https://www.soundstripe.com/blogs/how-much-does-tiktok-pay-per-view | vendor marketing, no data shown | undated | 2026-12-23 (copy 10-27) | qualified share assumption
S46 | Get paid to clip streamers (Content Rewards) | https://contentrewards.com/articles/get-paid-clip-streamers.md | vendor marketing | rates as of 2026-12-10 | 2026-12-23 | campaign rates, caps, fee
S47 | N3on clipper spending (Tubefilter, citing Business Insider and Complex) | https://www.tubefilter.com/2026/04/29/n3on-spending-millions-stream-clippers-tiktok-kick/ | reporting | 2026-04-29 | 2026-12-23 | direct per-view rates

Refused, not used: `support.tiktok.com` Creator Rewards page; `tiktok.com/legal/.../creator-rewards-program-us/en`; `tiktok.com/creator-academy/article/creator-rewards-program`. Opened but empty: YouTube reused-content community FAQ.
