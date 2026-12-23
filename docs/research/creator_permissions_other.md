# Permissions outside streamers: podcasts, educators, institutions, games

Agent 2b, 2026-12-23. All pages verified 2026-12-23 unless the Sources table says otherwise. Machine-readable: `data/creator_permissions.json` (54 creators, 54 grants, all `human_confirmed: false`). Not legal advice.

## Bottom line

1. **No well-known podcast we checked publishes a licence to monetise clips.** Huberman Lab expressly forbids it. The other six have either restrictive site terms or no policy we could find. (high for Huberman; medium for the "none found" results, since absence is hard to prove)
2. **What is usable for money today is mostly not talk content**: six public-domain federal sources, Prelinger films, and six CC BY catalogues (conference talks, space footage, open films, one 2022 AI podcast). (high)
3. **Nine game publishers allow ad-monetised video, but that clears only the game layer.** A gaming clip taken from a streamer still needs the streamer's grant. Most of these policies cover platform ad revenue only, not client work or brand-paid campaigns. (high)
4. Rockstar, Riot, Nintendo and SEGA are a problem for a clipping *business*: non-commercial only, or individuals only. (high)
5. So for podcasts and interviews the route is **direct written permission or a verified campaign**, not a published policy.

| Class | Count | Entries |
|---|---|---|
| commercial_authorized | 16 | Valve, Minecraft, EA, Capcom, Ubisoft, CD Projekt Red, Larian (not BG3), Xbox, Bethesda (all game layer only); Prelinger; Blender Studio, FOSDEM, media.ccc.de, ESA/Hubble, ESO, Deep Dive: AI |
| public_domain | 6 | NASA, DVIDS, White House, NOAA Ocean Exploration, Voice of America, US Senate recordings |
| campaign_conditional | 0 | None filed. One paused, exhausted guest campaign is noted under Modern Wisdom. Live campaigns belong to the campaign file |
| noncommercial_only | 5 | Huberman Lab, TWiT, MIT OpenCourseWare, Oxford Podcasts, Rockstar |
| direct_permission_required | 11 | All-In, Critical Role, 80,000 Hours, The Changelog, Tom Scott, James Hoffmann, C-SPAN, Riot, Nintendo, SEGA, FromSoftware |
| unclear (treat as blocked) | 14 | Joe Rogan, Diary of a CEO, Lex Fridman, Modern Wisdom, Theo Von, 3Blue1Brown, US House floor, Internet Archive (general), Wikimedia (per file), Epic, Blizzard, 2K, Bandai Namco America, Sony |
| prohibited | 2 | TED (clips), The B1M |

**For the rights engine:** a `game_*` grant must never satisfy a clip on its own. Each carries the restriction `GAME LAYER ONLY`. Require the video owner's grant AND the game grant.

## 1. Best usable commercial sources

| Source | Exact language | Conditions that bite | Conf. |
|---|---|---|---|
| Prelinger Archives | "Any derivative works that you produce using these films are yours to perform, publish, reproduce, sell, or distribute in any way you wish without any limitations." [S20] | Licence is per film page. No written licence or warranty; pre-1964 ephemera, music and people uncleared | high |
| Voice of America | "All text, audio and video material produced exclusively by the Voice of America is in the public domain." [S17] | Reject every AP, AFP or Reuters shot inside a VOA story. VOA name is a trademark | high |
| NASA | "generally are not subject to copyright in the United States"; "can be generally used editorially within published works that are not promotional in nature" [S14] | No insignia. Identifiable people need permission for commercial use. Current astronauts may not appear in ads or promos. Third-party material is marked | high |
| DVIDS (US military) | "Commercial Use Authorized. To the maximum extent practicable, all commercial uses are required to display the non-DoW endorsement disclaimer above." [S15] | Disclaimer on screen or in text. Insignia are trademarks. People keep publicity rights | high |
| NOAA Ocean Exploration portal | "All video on the portal is in the public domain and should be credited to NOAA Ocean Exploration." [S18] | Some items on the wider site are copyrighted | high |
| White House | "government-produced materials appearing on this site are not copyright protected"; third-party content CC BY 3.0 [S16] | Take it from the official site, not a network feed | high |
| ESA/Hubble | "released under the Creative Commons Attribution 4.0 International license" [S26] | **Credit must be on the video**: a credit only in the YouTube description is refused. **Music excluded** | high |
| Blender Studio films | "generally released under Creative Commons Attribution License (CC-BY)" [S23] | Check each asset's snippet | high |
| ESO (astronomy) | CC BY 4.0, same licence family as ESA/Hubble (paraphrase) [S27] | No identifiable people in commercial use | high |
| FOSDEM / media.ccc.de | "licensed under the Creative Commons Attribution 2.0 Belgium Licence" [S24]; "licensed under CC Attribution 4.0 International (CC BY 4.0)" [S25] | Best *talking-head* CC BY sources. Slides and performance may be excluded | medium |
| Deep Dive: AI (OSI) | "This work is licensed under a Creative Commons Attribution 4.0 International License." [S28] | Audio only, 2022. The only interview podcast found with a verified CC BY licence | medium |

Commercial caution (inference): these catalogues are open to everyone, so they carry low exclusivity. Permission also does not answer a platform's originality or reused-content test, which is covered in the platform files.

## 2. Named podcasts

| Show | Class | What we found | Conf. |
|---|---|---|---|
| Huberman Lab | noncommercial_only | FACT: "Your use of our content must be completely non-commercial, meaning you cannot stand to profit". Max one minute per episode; no adapting or translating; a service that "does little or nothing more than share our content" is barred. Licences: licensing@scicommedia.com. Same owner: Perform, David Senra [S30] | high |
| All-In | direct_permission_required | FACT: site terms (27 Aug 2024): "You may not copy, modify, distribute, sell, or lease any part of our Site or content"; personal, non-commercial licence only [S33] | medium |
| Joe Rogan Experience | unclear | No official policy found. REPORTED: a YouTuber said in March 2025 that @joerogan claimed his video over a 30-second clip [S32] | low |
| Diary of a CEO | unclear | No podcast policy found. Steven Bartlett Ltd's terms for a separate product bar copying and do not mention the podcast [S34] | low |
| Lex Fridman | unclear | No reuse statement in the part of his clips page we could read [S31] | low |
| Modern Wisdom | unclear | No show policy. A *guest* (GaryVee) ran a paid campaign on his own episode: $1 per 1k views, $1,000 budget, $0 left, paused [S35]. That is not the show's consent | medium |
| Theo Von | unclear | No policy. REPORTED Sept 2025: he objected publicly when DHS reused a clip ("i didnt approve to be used in this") and it came down [S36] | medium |

Many clip channels run on these shows. That is tolerance, which can end at any time, and it is not evidence of a licence (see `copyright_law.md` section 6).

## 3. Other shows and educators

- **Critical Role** (direct_permission_required): the one mainstream show found that lets *individual fans* earn ads on excerpts: under 10 minutes per 2h+ episode, under 5 minutes for 1-2h shows, none for shows under 60 minutes. The project must be "transformative" and plain re-uploads are barred. Any project that "involves a business or legal entity" needs a written licence. Dated June 2022. [S37] (high)
- **80,000 Hours**: "all rights reserved. Please contact us if you wish to redistribute, translate, or adapt this work." A plausible outreach target. [S38] (medium)
- **Tom Scott**: "I am not interested in licensing 'on spec' based on revenue-sharing agreements." [S39] (high)
- **James Hoffmann**: written request with purpose, audience size, length and territory. [S40] (high)
- **The Changelog**: ask first [S41]. **3Blue1Brown**: licensing-request form; the FAQ answer did not load [S42].
- **The B1M**: re-uploading edited videos "is illegal and will result in legal action." [S43] (high)
- **Often mistaken for open**: TED (CC BY-NC-ND; bars "truncated versions or clips" and any "ad supported content") [S44]; MIT OCW (BY-NC-SA) [S45]; TWiT (BY-NC-ND) [S46]; Oxford Podcasts (non-commercial teaching) [S47].

## 4. Congress and C-SPAN

- **C-SPAN footage is not free for commercial use.** "C-SPAN does NOT permit unlicensed commercial use of any of its audio or video programming (including coverage of federal government events)", which includes "Any use that relies substantially on C-SPAN content to generate revenue." [S19] (high)
- C-SPAN itself calls House floor video public domain [S21]. **House Rule V cl. 2(c)** still says coverage "may not be used in any commercial advertisement" and "may not be broadcast with commercial sponsorship except as part of a bona fide news program or public affairs documentary program." [S11] The CRS reads this as barring commercial or political use [S12]. Whether it binds an ordinary re-user, or whether platform ads count as "commercial sponsorship", is UNKNOWN. Filed as `unclear`.
- **Senate** recordings: the stated limit is political-campaign use [S13]. Public-domain status is our inference from 17 USC 105. (medium)
- **17 USC 105** removes copyright only "under this title", so it is a US rule. Contractor work, transferred copyrights and some military-academy authors' works can still be protected [S10]. (high)

- **Internet Archive and Wikimedia Commons** are hosts, not licensors. The Archive does not clear rights for users [S61], and Commons licences are set file by file [S62]. Judge each item on its own page. (high)

## 5. Creative Commons BY: what the editor must do

From the CC BY 4.0 legal code [S22] (high):

1. Keep the creator's name, copyright notice, licence notice, disclaimer notice and a link, where supplied.
2. "indicate if You modified the Licensed Material". Cropping, cutting and captioning count: write "clipped, cropped and captioned".
3. Name CC BY 4.0 and link it. "Any reasonable manner" is allowed, but follow a stricter licensor instruction (ESA/Hubble wants it on the video).
4. No implied endorsement.
5. Publicity, privacy and trademark rights are **not** licensed.
6. The licence is as-is, with no warranty of title. It ends automatically on breach, and is restored if cured within 30 days of discovery.
7. NC licences block a monetised clip. ND licences block publishing any edited clip. BY-SA requires releasing the clip under the same licence.

**YouTube's CC BY tag.** An uploader may apply it only to content they can license that way: original work, public domain, or material already CC BY. It cannot be applied to a video with a Content ID claim [S29]. The tag is only the uploader's assertion. If they did not own the footage, we get nothing (inference from s.1(g), rights "the Licensor has authority to license"). Rule: verify the channel is the rights holder, screenshot the licence with the date, and reject compilations, movie clips and re-uploads. (high)

## 6. Game publishers: may gameplay video earn money?

| Publisher | Ads / partner programme | Business entity? | Someone else's footage? | Page date | Class |
|---|---|---|---|---|---|
| Valve [S1] | Yes: "free to monetize your videos via the YouTube partner program and similar programs" | Not restricted | Not addressed | undated | commercial_authorized |
| Minecraft [S2] | Ad revenue, if you add "enough of your own unique content" | Not restricted | Written for videos "of you playing" | undated | commercial_authorized |
| EA [S3] | Yes, partner programmes and passive ads | Written for fans | Licensed talent, brands and music excluded | (c) 2026 | commercial_authorized |
| Capcom [S4] | Yes | Not stated | Commentary expected | Mar 2021, old | commercial_authorized |
| Ubisoft [S5] | Yes, YPP and similar | Not stated | Own creative spin | Jan 2016, old | commercial_authorized |
| CD Projekt Red [S6] | YouTube and Twitch programmes | Not stated | Not addressed | Dec 2020, old | commercial_authorized |
| Larian, not BG3 [S7] | Ads, sponsorships, donations | Not stated for video | "yourself and/or others playing" | Jul 2025 | commercial_authorized |
| Xbox [S8] | YouTube or Twitch only | Not stated | Not addressed | Jan 2015, old | commercial_authorized |
| Bethesda [S9] | YouTube partner programme | Not stated | Not addressed | Feb 2017, old | commercial_authorized |
| Epic [S48] | "individual fans ... with advertisements" only | Outside the exception | Not addressed | undated | unclear |
| Blizzard [S49] | Named sites only (YouTube plus four old names) | Written permission to license | Not addressed | undated | unclear |
| Riot [S50] | Individual players, passive ads | **Written licence needed** | **"other players' vods" with light commentary barred** | Aug 2018, old | direct_permission_required |
| Nintendo [S51] | Listed programmes only; TikTok not listed | **Individuals only** | **Copies of others' videos barred** | Sep 2024, old | direct_permission_required |
| SEGA [S52] | Partner programmes only | Companies must ask | Not addressed | Mar 2026 | direct_permission_required |
| FromSoftware [S53][S54] | Partner programmes; individuals resident in Japan | Contact company | Not addressed | Mar 2022, old | direct_permission_required |
| Rockstar [S55] | **No**: "you don't make money through the game footage you post" | Not covered | Not covered | Jan 2025 | noncommercial_only |
| 2K [S56], Bandai Namco America [S57], Sony [S58] | No monetisation grant found | - | - | 2026 / 2025 / 2026 | unclear |

Reading notes:
- **Paid campaigns and client work are the weak spot.** Valve and Larian bar selling or licensing the video. Minecraft bars videos promoting unrelated products. EA bars using footage to promote someone else's brand. A retainer where the streamer pays us to edit *their* video is lower risk than selling a clip to a brand, but these policies do not address it: ask counsel.
- YouTube tells creators to rely on the publisher's licence and expects commentary with instructional or educational value for game content [S59].
- Widely monetised GTA clips show non-enforcement, not permission.

## 7. Gaps

- **Not found or not opened:** Activision/Call of Duty video policy, BG3 fan terms, 2K copyright policy, English PlayStation text, HoYoverse, Roblox, Supercell. Square Enix publishes separate rules per game (seen in search results only).
- **The podcast search is not exhaustive.** Mid-size shows with informal "clip us" posts on X, Discord or in episode audio are not indexed well. A human should ask, using `docs/commercial/templates/PERMISSION_REQUEST.md`.
- FX paying clippers through an agency with approved footage, and an HBO creator programme, are REPORTED [S60]. Terms UNKNOWN.
- Huberman's older FAQ page titled "Can I translate, clip, or republish Huberman Lab content?" now redirects to a contact page; the Copyright Guidelines page is the live rule.
- Entries marked "short quote via fetch tool" were read through a summarising tool that returns quotes of up to 125 characters. An operator should open the page before relying on one.
- The shared WebFetch budget ran out several times. We used Firecrawl as the protocol's fallback, and its daily credits are now low.

## Sources

Verified = 2026-12-23. "Copy" gives the date of the stored copy the tool served when it was not from 22-23 December.

| S# | Title | URL | Type | Published / updated | Verified | Used for |
|---|---|---|---|---|---|---|
| S1 | Valve Video Policy | https://store.steampowered.com/video_policy | official | undated | 2026-12-23 | games |
| S2 | Minecraft Usage Guidelines | https://www.minecraft.net/en-us/usage-guidelines | official | undated | 2026-12-23 | games |
| S3 | EA content policy | https://help.ea.com/en/articles/security-and-rules/ea-content-policy/ | official | c. 2026 | 2026-12-23 | games |
| S4 | Capcom Video Policy | https://www.capcom.com/video-policy | official | 2021-03-15 | 2026-12-23 (copy date unknown) | games |
| S5 | Ubisoft Video Policy | https://www.ubisoft.com/legal/documents/VideoPolicy/en-US | official | 2016-01 | 2026-12-23 | games |
| S6 | CD PROJEKT RED Fan Content Guidelines | https://cdprojektred.com/fan-content/ | official | 2020-12-10 | 2026-12-23 | games |
| S7 | Larian Fan Content Policy | https://larian.com/fan-content-policy | official | 2025-07-31 | 2026-12-23 | games |
| S8 | Xbox Game Content Usage Rules | https://www.xbox.com/en-US/developers/rules | official | 2015-01 | 2026-12-23 | games |
| S9 | Bethesda Video Policy | https://bethesda.net/en-US/news/bethesda-video-policy | official | 2017-02-19 | 2026-12-23 | games |
| S10 | 17 USC ch. 1 (s.105) | https://www.copyright.gov/title17/92chap1.html | official | current | 2026-12-23 | federal works |
| S11 | House Rules, 119th Congress | https://clerk.house.gov/legislative/house-rules.pdf | official | 2025-01-06 | 2026-12-23 | House video |
| S12 | CRS R44665, Video Broadcasting of Congressional Proceedings | https://www.congress.gov/crs-product/R44665 | official | not noted | 2026-12-23 | House video |
| S13 | Agreement on Senate recordings (S.Res. 431) | https://www.archives.gov/files/legislative/research/getting-started/senate-video-agreement.pdf | official | 1988 rule | 2026-12-23 | Senate video |
| S14 | NASA Images and Media Guidelines | https://www.nasa.gov/nasa-brand-center/images-and-media/ | official | 2026-10-27 | 2026-12-23 | NASA |
| S15 | DVIDS Copyright Information | https://www.dvidshub.net/about/copyright | official | links updated 2025-09-15 | 2026-12-23 | military |
| S16 | White House Copyright Policy | https://www.whitehouse.gov/copyright/ | official | 2025-03-07 | 2026-12-23 | White House |
| S17 | VOA Terms of Use | https://www.voanews.com/p/5338.html | official | undated | 2026-12-23 | VOA |
| S18 | NOAA Ocean Exploration Media Kit | https://oceanexplorer.noaa.gov/about/media-kit/ | official | 2025-09-15 | 2026-12-23 | NOAA |
| S19 | C-SPAN Copyright & Licensing | https://www.c-span.org/about/copyrightsAndLicensing/ | official | undated | 2026-12-23 | C-SPAN |
| S20 | Prelinger Archive help page | https://help.archive.org/help/prelinger-archive/ | official | undated | 2026-12-23 | Prelinger |
| S21 | C-SPAN Classroom copyright | https://www.c-span.org/classroom/copyright/ | official | undated | 2026-12-23 (copy date unknown) | House floor |
| S22 | CC BY 4.0 legal code | https://creativecommons.org/licenses/by/4.0/legalcode.txt | official | 2013 | 2026-12-23 | CC BY |
| S23 | Blender Studio Remixing | https://studio.blender.org/remixing/ | official | undated | 2026-12-23 | CC BY |
| S24 | FOSDEM video | https://video.fosdem.org | official | undated | 2026-12-23 | CC BY |
| S25 | CCC streams, About | https://streaming.media.ccc.de/cor/about | official | undated | 2026-12-23 | CC BY |
| S26 | ESA/Hubble copyright | https://esahubble.org/copyright/ | official | undated | 2026-12-23 | CC BY |
| S27 | ESO copyright | https://elt.eso.org/public/copyright/ | official | undated | 2026-12-23 | CC BY (in JSON) |
| S28 | Deep Dive: AI feed | https://opensource.org/feed/podcast/deep-dive-ai/ | official | 2022 | 2026-12-23 | CC BY |
| S29 | YouTube licence types | https://support.google.com/youtube/answer/2797468?hl=en | official | undated | 2026-12-23 (copy 2026-12-16) | CC tag |
| S30 | Scicomm Media Copyright Guidelines | https://www.scicommedia.com/copyright-guidelines/ | official | undated | 2026-12-23 | Huberman |
| S31 | Lex Fridman podcast clips | https://lexfridman.com/podcast-clips/ | official | undated | 2026-12-23 (copy 2026-10-07) | Lex |
| S32 | EarlyGame on JRE claim | https://earlygame.com/news/entertainment/joe-rogan-allegedly-tried-to-copyright-strike-the-elon-musk-game-cheating-video | reporting | 2025-03-06 | 2026-12-23 | JRE |
| S33 | All-In Terms | https://allin.com/terms | official | 2024-08-27 | 2026-12-23 | All-In |
| S34 | The Diary terms | https://www.thediary.com/pages/terms-conditions | official | undated | 2026-12-23 | DOAC |
| S35 | GaryVee / Modern Wisdom campaign | https://contentrewards.com/c/campaigns/588bdd4f-6db9-4b68-88df-342fc7ed0bfe | contract | launched c. Feb 2026 | 2026-12-23 (copy 2026-10-27) | Modern Wisdom |
| S36 | NBC on Theo Von and DHS | https://www.nbcnewyork.com/news/national-international/dhs-removes-clip-comedian-theo-von-after-he-balks/6395875/ | reporting | 2025-09-24 | 2026-12-23 | Theo Von |
| S37 | Critical Role Content Policy | https://critrole.com/critical-role-content-policy/ | official | 2022-06-06 | 2026-12-23 | Critical Role |
| S38 | 80,000 Hours podcast | https://80000hours.org/podcast | official | (c) 2026 | 2026-12-23 | 80k |
| S39 | Tom Scott licensing | https://tomscott.com/contact/licensing | official | undated | 2026-12-23 (copy date unknown) | educators |
| S40 | James Hoffmann licensing | https://www.jameshoffmann.co.uk/licensing-or-using-videos | official | undated | 2026-12-23 | educators |
| S41 | Changelog terms | https://changelog.com/terms | official | undated | 2026-12-23 (copy date unknown) | podcast |
| S42 | 3Blue1Brown FAQ | https://3blue1brown.com/faq | official | undated | 2026-12-23 | educators |
| S43 | The B1M Guidelines for Sharing | https://www.theb1m.com/guidelines-for-sharing | official | undated | 2026-12-23 | educators |
| S44 | TED Talks Usage Policy | https://www.ted.com/about/programs-initiatives/ted-talks/ted-talks-usage-policy | official | undated | 2026-12-23 | TED |
| S45 | MIT OCW terms | https://ocw.mit.edu/pages/privacy-and-terms-of-use/ | official | 2026-08-11 | 2026-12-23 | lectures |
| S46 | TWiT licence | https://twit.tv/about/license | official | undated | 2026-12-23 | podcasts |
| S47 | Oxford Podcasts copyright | https://podcasts.ox.ac.uk/copyright | official | undated | 2026-12-23 (copy 2026-11-29) | lectures |
| S48 | Epic Fan Content Policy | https://legal.epicgames.com/epicgames/fan-art-policy | official | undated | 2026-12-23 | games |
| S49 | Blizzard Video Policy | https://www.blizzard.com/en-us/legal/dd76b654-f2c4-4aaa-ba49-ca3122de2376/blizzard-video-policy | official | undated | 2026-12-23 | games |
| S50 | Riot Legal Jibber Jabber | https://www.riotgames.com/en/legal | official | 2018-08 | 2026-12-23 | games |
| S51 | Nintendo Game Content Guidelines | https://www.nintendo.co.jp/networkservice_guideline/en/index.html | official | 2024-09-02 | 2026-12-23 | games |
| S52 | SEGA Streaming Guidelines | https://support.sega.com/hc/articles/44194402112529 | official | 2026-03-12 | 2026-12-23 | games |
| S53 | FromSoftware video guideline (JP) | https://www.fromsoftware.jp/jp/guidelines_video.html | official | 2022-03-15 | 2026-12-23 | games |
| S54 | Famitsu on the guideline | https://www.famitsu.com/news/202202/22252292.html | reporting | 2022-02-22 | 2026-12-23 | games |
| S55 | Rockstar copyrighted material policy | https://support.rockstargames.com/articles/200153756/Policy-on-posting-copyrighted-Rockstar-Games-material | official | 2025-01-10 | 2026-12-23 | games |
| S56 | 2K creator guidelines | https://support.2k.com/hc/en-us/articles/39677413315603-Content-Creator-and-Streamer-Guidelines | official | 2026-08-10 | 2026-12-23 | games |
| S57 | Bandai Namco America creator guidelines | https://bandainamcoent.com/legal/community-events/content-creator-guidelines | official | 2025-06-03 | 2026-12-23 | games |
| S58 | PlayStation Software Usage Terms (Czech) | https://playstation.com/cs-cz/legal/software-usage-terms | official | c. 2026-03 | 2026-12-23 | games |
| S59 | YouTube: video game content | https://support.google.com/youtube/answer/138161 | official | undated | 2026-12-23 (copy 2026-12-19) | games |
| S60 | Puck on fan edits | https://puck.news/hollywood/2026/12/how-fan-edits-are-saving-and-selling-tv-shows | reporting | 2026-12 | 2026-12-23 | studio campaigns |
| S61 | Internet Archive: Rights | https://help.archive.org/help/rights/ | official | undated | 2026-12-23 | Archive (class table) |
| S62 | Wikimedia Commons: reusing content | https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia | official | undated | 2026-12-23 | Wikimedia (class table) |
