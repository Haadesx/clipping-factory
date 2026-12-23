# Creator permissions

Verified 2026-12-23. Machine-readable: `data/creator_permissions.json` (97 creators and rights holders, 92 grants). Evidence notes, quotes and source tables: `docs/research/creator_permissions_streamers.md` and `docs/research/creator_permissions_other.md`. Law: `docs/research/copyright_law.md`.

## Answer

**No major Western streamer or well-known podcast we checked publishes an open licence to clip, repost and monetise.** For Kai Cenat, IShowSpeed, xQc, Asmongold, CaseOh and Jynxzi the answer today is: not without written permission or a live campaign. The explicit commercial authorisations are Japanese and Korean talent agencies (most exclude companies or require YouTube only), public-domain federal footage, a few CC BY catalogues, and game publishers (which clear the game layer only).

Three separate permissions, never interchangeable:

1. **Twitch's or Kick's Clip button** makes a native clip. Twitch lets other users use exported clips off-platform "solely as necessary to enable such functionality"; Kick's terms bar redistribution. Neither mentions earning money.
2. **The rights holder's permission** to edit, republish and monetise, on named platforms.
3. **The platform's own originality test**, which permission does not satisfy (see `PLATFORM_MONETIZATION.md`).

Every grant is stored with `human_confirmed: false`. The rule engine blocks rendering on it until an operator has read the evidence.

| Class | Entries |
|---|---|
| 1. Explicitly authorised for commercial clipping | 24 |
| 1b. Public domain | 6 |
| 2. Authorised under campaign conditions | 10 |
| 3. Non-commercial only | 9 |
| 4. Direct permission needed | 22 |
| 5. Unclear (treated as blocked) | 18 |
| 6. Prohibited | 3 |

Five more streamers (shroud, tarik, DDG, Jerma985, Dream/MCYT) have a creator record and no grant: nothing was found, so default copyright applies.

## 1. Explicitly authorised for commercial clipping

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| Araki | youtube | yes | unknown | YouTube only; other SNS only as a pointer; No AI training, voice cloning or voice models from the source |  | [source](https://araki-live.jp/kirinuki-guideline/) | 2026-12-23 | high |
| Bakumatsu Shishi | youtube | yes | unknown | YouTube only; other SNS only as a pointer to the YouTube clip; Content published on or after 2020-06-28 only |  | [source](https://bakuon.xsrv.jp/guideline_kirinuki.html) | 2026-12-23 | high |
| Bethesda (Fallout, The Elder Scrolls, DOOM) | youtube | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://bethesda.net/en-US/news/bethesda-video-policy) | 2026-12-23 | medium |
| Blender Studio open films (Sintel, Spring, Charge, Sprite ... | * | yes | unknown | Credit '© Blender Foundation', link licence, state that it was edited; Blender logo/trademark not licensed |  | [source](https://studio.blender.org/remixing/) | 2026-12-23 | high |
| Capcom (Street Fighter, Resident Evil, Monster Hunter) | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://www.capcom.com/video-policy) | 2026-12-23 | medium |
| CD PROJEKT RED (The Witcher, Cyberpunk 2077, GWENT) | youtube, twitch | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://cdprojektred.com/fan-content/) | 2026-12-23 | medium |
| Chaos Computer Club streams/recordings (media.ccc.de) | * | yes | unknown | Attribute speaker, talk, event, licence link; state edits; Check the per-talk licence |  | [source](https://streaming.media.ccc.de/cor/about) | 2026-12-23 | medium |
| Deep Dive: AI (Open Source Initiative podcast) | * | yes | unknown | Attribute OSI, episode, licence link; state edits; Audio only: needs own visuals |  | [source](https://opensource.org/feed/podcast/deep-dive-ai/) | 2026-12-23 | medium |
| DOROKUSA (Junichi Kato's agency, group channel) | * | yes | unknown | Only content on the YouTube channel 'DOROKUSA'; member streamers' own content is excluded; Register the clip channel's contact details with KADOKAWA before posting on ... |  | [source](https://www.youtube.com/post/UgkxD_vDxTCcPmpMBxSstXyOmTjqQyH1ldPF) | 2026-12-23 | high |
| Electronic Arts (Apex Legends, EA SPORTS FC, Battlefield, ... | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://help.ea.com/en/articles/security-and-rules/ea-content-policy/) | 2026-12-23 | high |
| ESA/Hubble videos (also check ESA/Webb) | * | yes | unknown | Burn in the full, unaltered credit; No logo; no endorsement |  | [source](https://esahubble.org/copyright/) | 2026-12-23 | high |
| European Southern Observatory videos | * | yes | unknown | Visible full credit; No ESO logo without written consent |  | [source](https://elt.eso.org/public/copyright/) | 2026-12-23 | medium |
| FOSDEM talk recordings | * | yes | unknown | Attribute speaker, talk title, FOSDEM, licence link; state edits; Do not imply the speaker endorses the channel or a product |  | [source](https://video.fosdem.org) | 2026-12-23 | medium |
| Larian Studios (Divinity series; NOT Baldur's Gate 3) | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; BG3 ... |  | [source](https://larian.com/fan-content-policy) | 2026-12-23 | high |
| Minecraft (Mojang / Microsoft) | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; Ad ... |  | [source](https://www.minecraft.net/en-us/usage-guidelines) | 2026-12-23 | high |
| Nanashi Ink (774inc.) talents | * | yes | unknown | Source URL and title at the top of the description; No posting before the source VOD is public |  | [source](https://www.774.ai/guideline) | 2026-12-23 | high |
| Noripro talents (except where a talent rule bans clips) | * | yes | unknown | Individuals and unincorporated groups only; companies need a separate contract; Source URL in the description |  | [source](https://noripro.jp/fanart/) | 2026-12-23 | high |
| Pictoria VTubers | youtube | yes | unknown | Revenue on YouTube only; posting elsewhere must be unmonetised; Only the listed affiliated streamers; former talents prohibited |  | [source](https://pictoria-share.wraptas.site/be6cf5bd13e54628ba97ff645e444a63) | 2026-12-23 | high |
| Prelinger Archives (on Internet Archive) | * | yes | unknown | Record the licence shown on each film's own page; Credit requested, not required |  | [source](https://help.archive.org/help/prelinger-archive/) | 2026-12-23 | high |
| Re:AcT talents | * | yes | unknown | Source URL and title at the top of the description; Wording covers video-sharing sites |  | [source](https://www.v-react.com/clip) | 2026-12-23 | medium |
| StelLive talents | * | yes | unknown | Individuals only unless agreed with StelLive; File the activity report before monetising |  | [source](https://stellive.me/guideline) | 2026-12-23 | high |
| Ubisoft (Rainbow Six Siege, Assassin's Creed, Far Cry) | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; No ... |  | [source](https://www.ubisoft.com/legal/documents/VideoPolicy/en-US) | 2026-12-23 | medium |
| Valve (Dota 2, Counter-Strike, TF2, Portal, Half-Life, ... | * | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; No ... |  | [source](https://store.steampowered.com/video_policy) | 2026-12-23 | high |
| Xbox Game Studios (Halo, Forza, Age of Empires; not ... | youtube, twitch | yes | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; Only ... |  | [source](https://www.xbox.com/en-US/developers/rules) | 2026-12-23 | medium |

## 1b. Public domain

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| DVIDS / US Department of War visual information | * | yes | unknown | Show: 'The appearance of U.S. Department of War (DoW) visual information does not imply or constitute DoW endorsement.'; No insignia/seals in commerce; obscure markings ... |  | [source](https://www.dvidshub.net/about/copyright) | 2026-12-23 | high |
| NASA (images, audio, video) | * | yes | unknown | Credit NASA; Editorial/factual use, no implied endorsement |  | [source](https://www.nasa.gov/nasa-brand-center/images-and-media/) | 2026-12-23 | high |
| NOAA Ocean Exploration Video Portal | * | yes | unknown | Credit NOAA Ocean Exploration; Check captions for 'copyright' |  | [source](https://oceanexplorer.noaa.gov/about/media-kit/) | 2026-12-23 | high |
| The White House (whitehouse.gov) | * | yes | unknown | Take footage from whitehouse.gov or official channels, not from a news network or C-SPAN; Attribute third-party items under CC BY 3.0 |  | [source](https://www.whitehouse.gov/copyright/) | 2026-12-23 | high |
| US Senate floor and hearing recordings (official ... | * | unknown | unknown | No political campaign use; NARA copies come with a signed agreement: an operator must sign, not the system |  | [source](https://www.archives.gov/files/legislative/research/getting-started/senate-video-agreement.pdf) | 2026-12-23 | medium |
| Voice of America | * | yes | unknown | Only segments produced exclusively by VOA: reject any shot credited to AP, AFP, Reuters or others; Credit VOA; no use of the VOA name/logo for commercial purposes |  | [source](https://www.voanews.com/p/5338.html) | 2026-12-23 | high |

## 2. Authorised under campaign conditions

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| Clavicular | tiktok, instagram | unknown | unknown | Dedicated branded pages with link in bio; No reposted content | 2026-11-20 | [source](https://contentrewards.com/c/campaigns/9a99d9cc-ae77-443a-8733-1ec8d3c0586c) | 2026-12-23 | high |
| CORE (Stable Ronaldo, Lacy, Marlon, Adapt, JasonTheWeen, ... | tiktok, instagram, youtube, x | unknown | unknown | At least two CORE members physically together in the same clip; 2,000,000 approved views minimum | 2027-01-10 | [source](https://reachclipping.com/CORE30k) | 2026-12-23 | high |
| Emiru | tiktok, instagram, youtube, x | unknown | unknown | Streams of 2026-11-29 only; Campaign ended: no current permission | 2026-12-21 | [source](https://contentrewards.com/c/campaigns/71fd4b6c-f7d6-457f-a18d-843e3f8cc620) | 2026-12-23 | high |
| Futon-chan | youtube | unknown | unknown | Submissions are published on his channel, not yours |  | [source](https://news.denfaminicogamer.jp/news/2312132c) | 2026-12-23 | medium |
| IShowSpeed | tiktok, instagram, youtube | unknown | unknown | Stream of 2026-11-06 from 2:46:29 only; Campaign paused: no current permission | 2026-12-15 | [source](https://contentrewards.com/c/campaigns/afeca1a0-f44c-46ad-8194-09d62b56589e) | 2026-12-23 | high |
| Jynxzi | tiktok, instagram, youtube, x | unknown | unknown | Stream of 2026-12-11 only; Campaign ended: no current permission | 2026-12-14 | [source](https://contentrewards.com/c/campaigns/1a79f7f8-161e-4c65-8d14-c49183c81ef6) | 2026-12-23 | high |
| Lacy | tiktok, instagram, youtube, x | unknown | unknown | Round ended 2026-12-21; the round opened about 2026-12-22 needs its own grant; Lacy must be the primary focus; 1,000,000 approved views minimum | 2026-12-21 | [source](https://reachclipping.com/Lacy) | 2026-12-23 | high |
| N3on | not stated | unknown | unknown | Private network: no public terms or sign-up; Marketplace campaigns paused |  | [source](https://www.tubefilter.com/2026/04/29/n3on-spending-millions-stream-clippers-tiktok-kick/) | 2026-12-23 | medium |
| PlaqueBoyMax | tiktok, instagram, youtube, x | unknown | unknown | Brief behind login: footage scope and creator authorisation not verified; One bounty concerns a music video |  | [source](https://clipping.net/c/plaqueboymax-x-clipping) | 2026-12-23 | medium |
| Stable Ronaldo | tiktok, instagram, youtube, x | unknown | unknown | Only inside the CORE pool, with another CORE member in frame; Solo streams not covered | 2027-01-10 | [source](https://www.clyper.io/clipping-programs/stable-ronaldo) | 2026-12-23 | medium |

## 3. Non-commercial only

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| hololive production talents (COVER) | * | yes | unknown | Monetisation wording covers video-sharing sites; Fan or hobby activity only; no business purpose; no corporate entity, even behind an individual's name |  | [source](https://hololivepro.com/en/terms/) | 2026-12-23 | high |
| Huberman Lab / Scicomm Media (also Perform, David Senra) | not stated | no | unknown | Max one minute per episode; Attribution naming Scicomm Media LLC as owner + link |  | [source](https://www.scicommedia.com/copyright-guidelines/) | 2026-12-23 | high |
| MIT OpenCourseWare | not stated | no | unknown | No monetised use; Share-alike on edits |  | [source](https://ocw.mit.edu/pages/privacy-and-terms-of-use/) | 2026-12-23 | high |
| NIJISANJI livers (ANYCOLOR) | * | no | unknown | Individuals and unincorporated groups only; Register the channel first and link the source |  | [source](https://www.anycolor.co.jp/guidelines/en/) | 2026-12-23 | high |
| Phase Connect talents | not stated | no | unknown | Hobby level only; No business or commercial use of official content |  | [source](https://phase-connect.com/?p=316) | 2026-12-23 | medium |
| Qvers talents | * | yes | unknown | Individuals only; business purpose prohibited; No unedited re-use |  | [source](https://www.qvers.co.kr/e69904b7-cf94-4d63-94a8-189fc5987668) | 2026-12-23 | high |
| Rockstar Games / Take-Two (GTA, Red Dead) | * | no | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; No ... |  | [source](https://support.rockstargames.com/articles/200153756/Policy-on-posting-copyrighted-Rockstar-Games-material) | 2026-12-23 | high |
| TWiT.tv network (This Week in Tech, Security Now, MacBreak ... | not stated | no | unknown | CC BY-NC-ND: no money and no edited clips; Club TWiT content fully reserved |  | [source](https://twit.tv/about/license) | 2026-12-23 | high |
| University of Oxford Podcasts | not stated | no | unknown | Contact the University for commercial use |  | [source](https://podcasts.ox.ac.uk/copyright) | 2026-12-23 | medium |

## 4. Direct permission needed

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| 80,000 Hours Podcast | not stated | unknown | unknown | Footer invites requests: a reasonable outreach target |  | [source](https://80000hours.org/podcast) | 2026-12-23 | medium |
| Adin Ross | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://reelshift.app/streamers/adin-ross) | 2026-12-23 | medium |
| All-In Podcast | not stated | no | unknown | Written permission needed; Whether the site terms reach YouTube copies is unsettled; copyright applies either way |  | [source](https://allin.com/terms) | 2026-12-23 | medium |
| Asmongold | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.sportskeeda.com/esports/news-i-m-fully-aware-asmongold-responds-channels-livestreaming-content-kick) | 2026-12-23 | medium |
| C-SPAN | not stated | no | unknown | Non-commercial posting with attribution is allowed; commercial use needs a licence; Listed web-posting licence: $100 per program per year, one URL, streaming only |  | [source](https://www.c-span.org/about/copyrightsAndLicensing/) | 2026-12-23 | high |
| CaseOh | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.youtube.com/@caseoh_/about) | 2026-12-23 | medium |
| Critical Role | * | unknown | unknown | Individual fans: ad-monetised, transformative projects under the minute caps are allowed; Business or legal entity: written licence required |  | [source](https://critrole.com/critical-role-content-policy/) | 2026-12-23 | high |
| FromSoftware (ELDEN RING, Armored Core) | youtube, twitch | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://www.fromsoftware.jp/jp/guidelines_video.html) | 2026-12-23 | medium |
| Hiroyuki (Nishimura) | not stated | unknown | unknown | Application needed; current terms not found |  | [source](https://realsound.jp/tech/2021/05/post-763732.html) | 2026-12-23 | low |
| James Hoffmann | not stated | unknown | unknown | Embedding allowed; anything else by request, stating video, purpose, audience size, length and territory |  | [source](https://www.jameshoffmann.co.uk/licensing-or-using-videos) | 2026-12-23 | high |
| Ludwig | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.youtube.com/@ludwig/about) | 2026-12-23 | medium |
| MoistCr1TiKaL (penguinz0) | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.youtube.com/@penguinz0/about) | 2026-12-23 | medium |
| Ninja | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.clyper.io/clipping-programs) | 2026-12-23 | low |
| Nintendo | youtube, twitch, facebook, instagram, x | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://www.nintendo.co.jp/networkservice_guideline/en/index.html) | 2026-12-23 | high |
| Northernlion | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.youtube.com/@Northernlion/about) | 2026-12-23 | medium |
| Pokimane | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://www.clyper.io/clipping-programs) | 2026-12-23 | low |
| Riot Games (League of Legends, VALORANT, TFT) | * | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://www.riotgames.com/en/legal) | 2026-12-23 | high |
| SEGA / ATLUS | youtube, twitch | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://support.sega.com/hc/articles/44194402112529) | 2026-12-23 | medium |
| The Changelog | not stated | unknown | unknown | Ask first |  | [source](https://changelog.com/terms) | 2026-12-23 | medium |
| Tom Scott | not stated | no | unknown | Paid licence through his agency only; no revenue-share offers |  | [source](https://tomscott.com/contact/licensing) | 2026-12-23 | high |
| Valkyrae | not stated | unknown | unknown | No published permission located: default copyright applies |  | [source](https://earlygame.com/news/influencers/no-valkyrae-will-not-retire-clipping-channels-and-their-misleading-strategies) | 2026-12-23 | low |
| VSPO! members | * | yes | unknown | Prior application and permission number (not needed on X); Non-profit fan activity only; companies excluded |  | [source](https://vspo.jp/guide/) | 2026-12-23 | high |

## 5. Unclear (treated as blocked)

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| 2K (NBA 2K, Borderlands, Civilization) | not stated | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well. |  | [source](https://support.2k.com/hc/en-us/articles/39677413315603-Content-Creator-and-Streamer-Guidelines) | 2026-12-23 | high |
| 3Blue1Brown | not stated | unknown | unknown | Use the licensing request route |  | [source](https://3blue1brown.com/faq) | 2026-12-23 | low |
| Bandai Namco Entertainment America (ELDEN RING publisher ... | not stated | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well. |  | [source](https://bandainamcoent.com/legal/community-events/content-creator-guidelines) | 2026-12-23 | medium |
| Blizzard Entertainment (WoW, Overwatch, Diablo, Hearthstone) | youtube | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://www.blizzard.com/en-us/legal/dd76b654-f2c4-4aaa-ba49-ca3122de2376/blizzard-video-policy) | 2026-12-23 | medium |
| Epic Games (Fortnite, Rocket League, Unreal) | * | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well.; ... |  | [source](https://legal.epicgames.com/epicgames/fan-art-policy) | 2026-12-23 | high |
| HasanAbi | not stated | unknown | unknown | Oral statements from 2022 to 2024, no written terms; Backlink requested when monetised |  | [source](https://www.thegamer.com/hasan-given-up-intellectual-property/) | 2026-12-23 | medium |
| Internet Archive (all other items) | not stated | unknown | unknown | Presence on archive.org is not permission: clear item by item from the rights holder or registration/renewal records |  | [source](https://help.archive.org/help/rights/) | 2026-12-23 | high |
| Kai Cenat | not stated | unknown | unknown | The November 2026 pool came from an unverified organiser and is closed |  | [source](https://contentrewards.com/articles/kai-cenat-clipping-campaign.md) | 2026-12-23 | high |
| Lex Fridman Podcast | not stated | unknown | unknown | No published policy found: treat as all rights reserved and ask |  | [source](https://lexfridman.com/podcast-clips/) | 2026-12-23 | low |
| Modern Wisdom (Chris Williamson) | not stated | unknown | unknown | No show-wide policy found: treat as all rights reserved and ask; A guest's campaign does not prove the show owner agreed: get the owner's consent on file |  | [source](https://contentrewards.com/c/campaigns/588bdd4f-6db9-4b68-88df-342fc7ed0bfe) | 2026-12-23 | medium |
| Sony Interactive Entertainment (first-party PlayStation ... | not stated | unknown | unknown | GAME LAYER ONLY: covers the publisher's rights in the game. It never authorises copying a streamer's or creator's video; that person's own grant is needed as well. |  | [source](https://playstation.com/cs-cz/legal/software-usage-terms) | 2026-12-23 | low |
| The Diary Of A CEO (Steven Bartlett / Flight Story) | not stated | unknown | unknown | No published policy found: treat as all rights reserved and ask |  | [source](https://www.thediary.com/pages/terms-conditions) | 2026-12-23 | low |
| The Joe Rogan Experience | not stated | unknown | unknown | No official clip policy found in our searches: treat as all rights reserved; At least one reported claim over a 30-second excerpt |  | [source](https://earlygame.com/news/entertainment/joe-rogan-allegedly-tried-to-copyright-strike-the-elon-musk-game-cheating-video) | 2026-12-23 | low |
| This Past Weekend w/ Theo Von | not stated | unknown | unknown | No published policy found: treat as all rights reserved and ask; Never use clips in political or endorsement contexts |  | [source](https://www.nbcnewyork.com/news/national-international/dhs-removes-clip-comedian-theo-von-after-he-balks/6395875/) | 2026-12-23 | medium |
| US House floor coverage (House Recording Studio) | not stated | unknown | unknown | Do not run sponsored or campaign-paid clips of House floor footage; Bona fide news/public-affairs framing only, after counsel's advice |  | [source](https://clerk.house.gov/legislative/house-rules.pdf) | 2026-12-23 | high |
| VShojo (closed) and former talents | not stated | unknown | unknown | Agency closed; old guidelines cannot be relied on |  | [source](https://streamscharts.com/news/vshojo-officially-shutdown) | 2026-12-23 | high |
| Wikimedia Commons | not stated | unknown | unknown | Create one grant per file, never one for the repository; BY-SA files: the clip must be released under the same licence |  | [source](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia) | 2026-12-23 | high |
| xQc | youtube | unknown | unknown | 24-hour wait; Do not upload anything already on his official channels |  | [source](https://www.youtube.com/@xQcOW/about) | 2026-12-23 | high |

## 6. Prohibited

| Who | Platforms | Monetise | Automate | Main restriction | Expires | Evidence | Verified | Confidence |
|---|---|---|---|---|---|---|---|---|
| Inuyama Tamaki (Noripro) | not stated | no | unknown | No clips except by named approved channels and collaborators' channels |  | [source](https://noripro.jp/fanart/) | 2026-12-23 | high |
| TED Talks | not stated | no | unknown | Clips expressly barred; paid licence via media-requests.ted.com |  | [source](https://www.ted.com/about/programs-initiatives/ted-talks/ted-talks-usage-policy) | 2026-12-23 | medium |
| The B1M | not stated | no | unknown | Do not clip |  | [source](https://www.theb1m.com/guidelines-for-sharing) | 2026-12-23 | high |
