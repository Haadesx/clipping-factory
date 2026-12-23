# Legal and compliance

Research from public sources, compiled 2026-12-23 by a non-lawyer. Not legal advice.

Tags: FACT (documented), REPORTED, INFERENCE (our reading), UNKNOWN. `[S#]` = Sources table.

## Operator eligibility

Whether the operator may lawfully run and be paid by a business is a personal question that this public repository does not record. It is assessed privately. The software enforces the outcome: `operator.commercial_activation` is false by default, only the config file can turn it on, and the rule engine blocks publishing, campaign submission and monetisation while it is false. Automation does not turn active business income into passive income; treat every revenue stream here as active work.

## Copyright and licensing

Full treatment in `docs/research/copyright_law.md`. In short: an unlicensed, monetised highlight clip is presumptively infringing; cropping, captions and speed changes are not transformation; permission has to be written, name monetisation and cover the platform; game footage needs the game's permission as well as the video owner's; a creator's licence does not clear guests or music.

## Advertising disclosure (FTC)

**When a clip needs an "ad" disclosure.** A connection that might affect how much weight viewers give an endorsement, and that they would not expect, must be disclosed "clearly and conspicuously" (16 CFR 255.5). It expressly includes payment and even "the possibility of being paid" [S34]. "Product" covers any "service, brand, company" [S34].

| Clip | Disclose? | Basis | Conf. |
|---|---|---|---|
| Brand or app campaign paid per view | Yes, every clip | S34 S35 | high |
| Creator pays a third-party account to clip and promote them | Yes by default. The viewer sees an independent fan account | INFERENCE from S34 | medium-high |
| Posted, but payout depends on reaching a view threshold | Yes; possible payment counts | S34 | high |
| Clip has the creator's own sponsor read inside it | Yes; keep the original disclosure and do not cut it out | INFERENCE from S34 S35 | medium |
| Posted on the creator's own official account, promoting only that creator | Usually not, unless a sponsor appears | INFERENCE | medium |
| Unsponsored clip earning only platform ad revenue | Usually not. The rules reach endorsements made on behalf of a sponsoring advertiser [S35] | S35 | medium |

**How, for short vertical video. FACT, high** [S34][S35]
- In the video itself. If the claim is spoken and shown, disclose both ways.
- A TikTok text description is "very unlikely to be clear and conspicuous"; a YouTube description is "not enough on its own".
- "It's always best to add your own disclosure even if a platform offers its own disclosure tool."
- Each clip stands alone. A profile-page disclosure fails.
- Large, high contrast, on screen long enough to read, readable on a phone, in the clip's language.

**House rule for the renderer:** paid clips carry a readable "Ad" or "Paid by X" overlay from the first frames, the platform toggle is on, and #ad comes early in the caption. A clip whose campaign forbids disclosure is rejected.

**Who is liable.** Endorser, advertiser and intermediaries that hire or direct endorsers can all be liable [S34][S35]. If this project ever pays other clippers, it becomes such an intermediary and needs training and monitoring. The Guides are guidance under the FTC Act; penalties arise mainly from the Act, prior notices of penalty offences and trade rules [S35].

**Bought or botted views.** Buying or selling fake views, followers or similar indicators to misrepresent influence commercially violates a binding rule, 16 CFR 465.8 [S36]. Per-view payouts make this the main fraud risk. High.

**Platform rules that sit on top.** YouTube requires the paid-promotion declaration, including where the benefit arrives "later on", and says the uploader remains responsible for a clear disclosure [S37]. TikTok requires its commercial-content setting and can make undisclosed posts ineligible for the For You feed [S38]. Instagram: not opened, UNKNOWN.

## People in the footage: right of publicity

- **New Jersey** recognises a common-law right against commercial use of name or likeness; the Third Circuit weighs it against free expression [S39]. FACT, high.
- **New York** Civil Rights Law § 50: using a living person's name, picture, likeness or voice for advertising or trade without *written* consent is a misdemeanour [S40]; § 51 gives a civil claim (snippet only). High.
- **California** Civil Code § 3344: knowing use in advertising without consent, the greater of $750 or actual damages, plus profits and fees. News, public affairs and sports accounts are exempt, and commercial sponsorship alone does not decide it: the use must be "directly connected" to it [S41]. High.
- **Meaning for clips (INFERENCE, medium):** a copyright licence from the creator does not clear guests, callers or bystanders. Risk rises sharply when a clip sells something else, uses a face in a thumbnail for an unrelated product, or implies endorsement. Ask the creator to warrant guest releases, and block brand campaigns on footage with uncleared guests.

## AI editing of real footage

| Law | Applies to cuts, captions, reframing? | Applies to AI voice or altered speech? | Status | Src |
|---|---|---|---|---|
| New Jersey P.L. 2025 c.40 | No; it targets realistic depictions of speech or conduct that did not happen | Yes when made or shared to further a crime or offence (fraud, harassment and others). Third-degree crime, fine up to $30,000, civil claim | In force 2 Apr 2025 | S42 |
| New York GBL § 396-b | No | Ads with a "synthetic performer" *not* recognisable as a real person must say so; $1,000, then $5,000. Audio ads and pure translation exempt | In force (9 Jun 2026 per law firms) | S43 S44 |
| Pennsylvania Act 99 of 2026 | Not for routine edits | Ads with AI-generated or significantly modified content that gives a false impression of the goods; up to $3,000 per violation, no knowledge needed | In force **21 Dec 2026** | S44 |
| California SB 1050 | No | Ads prominently featuring synthetic performers, voices included | From **1 Jan 2027** | S44 |
| Federal NO FAKES Act (S.1367, H.R.8915) | n/a | Would create a digital-replica right | **Not law**; in committee | S45 |

Rows citing S44 rest on law-firm summaries, not the statutes: medium.

**Misleading edits.** Cutting real footage so that someone appears to say what they did not can raise defamation, false-light and FTC deception issues with no AI at all. INFERENCE, medium. House rule: never join non-adjacent words into a new sentence; show removed context; no cloned voices.

**YouTube** requires an AI-use label where realistic content makes a real person appear to say or do something, or alters footage of a real event or place; minor edits do not need one [S46].

## Music

Licensed source footage does not include the music in it. For commercial TikTok posts, use Commercial Music Library tracks; TikTok says these are for TikTok only and should not be reposted elsewhere [S47]. So one paid clip cannot carry the same platform track across platforms. Default: no added music, or tracks with a commercial, multi-platform licence on file. Medium-high. More in `docs/research/copyright_law.md`.

## Sources

| S# | Title | URL | Publisher type | Published / updated | Used for |
|---|---|---|---|---|---|
| S34 | 16 CFR Part 255 | https://www.ecfr.gov/current/title-16/chapter-I/subchapter-B/part-255 | official | eCFR, Dec 2026 | endorsements |
| S35 | FTC, What People Are Asking | https://www.ftc.gov/business-guidance/resources/ftcs-endorsement-guides-what-people-are-asking | official (staff) | 2023 revision (over 12 months) | video disclosure |
| S36 | 16 CFR 465.8 | https://www.ecfr.gov/current/title-16/chapter-I/subchapter-D/part-465/section-465.8 | official | eCFR, Dec 2026 | fake views |
| S37 | YouTube Branded Content Policies | https://support.google.com/youtube/answer/17596007?hl=en | official (platform) | undated | declaration |
| S38 | TikTok Commercial Content Disclosure | https://ads.tiktok.com/resources/help/article/about-the-content-disclosure-setting-for-creators | official (platform) | Apr 2026 | setting |
| S39 | Hart v. Electronic Arts, No. 11-3750 (3d Cir. 2013) | https://www.govinfo.gov/content/pkg/USCOURTS-ca3-11-03750/pdf/USCOURTS-ca3-11-03750-0.pdf | court opinion | 2013-05-21 | NJ publicity |
| S40 | NY Civil Rights Law § 50 | https://www.nysenate.gov/legislation/laws/CVR/50 | official | undated | NY publicity |
| S41 | Cal. Civ. Code § 3344 (Justia) | https://law.justia.com/codes/california/code-civ/division-4/part-1/title-2/chapter-2/article-3/section-3344/ | statute (reproduction) | amended eff. 2026-01-01 | CA publicity |
| S42 | N.J. P.L. 2025, c.40 | https://pub.njleg.gov/Bills/2024/PL25/40_.HTM | official | 2025-04-02 | deceptive media |
| S43 | NY GBL § 396-b | https://www.nysenate.gov/legislation/laws/GBS/396-B | official | revision 2026-06-12 | synthetic performers |
| S44 | Reed Smith on PA, NY and CA AI ad laws | https://www.reedsmith.com/our-insights/blogs/viewpoints/102o9i7/fake-content-false-impression-pennsylvanias-ai-ad-disclosure-law-takes-effect/ | law firm | 2026-11-12 | comparison; CA date cross-checked with Morgan Lewis, Dec 2026 |
| S45 | H.R.8915, NO FAKES Act of 2026 | https://www.congress.gov/bill/119th-congress/house-bill/8915 | official | last action 2026-05-20 | not enacted (S.1367: snippet only) |
| S46 | YouTube, Disclosing GenAI content | https://support.google.com/youtube/answer/14328491 | official (platform) | undated | AI label |
| S47 | TikTok, Music copyright for TikTok One | https://ads.tiktok.com/resources/help/article/about-music-copyright-for-tiktok-one-creator-collaborations?lang=en | official (platform) | Oct 2026 | music |
