# Publishing

Nothing here posts by itself. The default route is a folder that a person posts from. An upload adapter exists for one platform, is off, and has only ever talked to a fake server on the test machine.

`docs/adr/0002-after-critique.md` and the critic's review say: records stay, posting connectors are not a priority. Treat this as finished and frozen, not as something to extend.

## From clip to post

```python
from clipfactory.distribution import ManualExport, build_package, decide, publish, queue, record_post

store.put(build_package(clip, candidate, use, campaign, "youtube", cfg, llm, grant=grant, creator=creator, source=source, plan=plan, realistic_ai=False))
queue(store)                                                      # what waits for a person
decide(store, clip_id, "approve", actor=person, method="web_session", render_sha256=sha, seconds=40)
publish(store, engine, cfg, ManualExport("var/export"), clip_id, "youtube")      # makes the folder
record_post(store, clip_id, "youtube", "https://youtube.com/shorts/...", actor=person)   # after posting by hand
```

The folder: `clip.mp4`, `captions.srt`, `thumbnail.jpg`, `post.txt` to paste, `post.json` for programs, and `CHECKLIST.md`, which someone who has never seen this program can follow.

## Who writes the text

| Part | Written by | Rule |
|---|---|---|
| Title, body | a model, or the plain version | The plain version quotes the clip's first full sentence. A model's text is dropped if it holds a link, an account, a number or a quote that the clip does not contain, or calls itself official |
| Disclosure | code | First line of the text whenever money is involved. The picture needs it too: a caption alone is not enough (`docs/commercial/LEGAL_AND_COMPLIANCE.md`) |
| Credit | code | CC BY: creator, title, link, licence and its link, and "changed" ([section 3(a)](https://creativecommons.org/licenses/by/4.0/legalcode.en)). If something is missing the text is refused. Never shortened. BY-SA, BY-NC and BY-ND need a person |
| Paid and AI switches | code | Yes, no or unknown. Unknown is never sent as no |
| Who can see it | config file | `private` unless `stages.distribution.privacy` says otherwise. The environment cannot change it |
| Time | code | The next free slot. **House rule for spacing.** YouTube says publish time "is not known to impact a video's long-term performance" ([source](https://support.google.com/youtube/answer/141805?hl=en)). Studies of "best hours" we found compare different channels and prove nothing |

Limits per platform, each with its source or the words "house rule": `config/platforms/*.yaml`.

## What must be true before a clip leaves

`gate.check` reads everything fresh from the database and the disk. It lists all reasons at once.

| Check | Folder for a person | Upload |
|---|---|---|
| Rules engine: permission, campaign, platform | yes | yes |
| Quality check passed for these exact bytes | yes | yes |
| A person approved these exact bytes and these exact words | yes | yes |
| When money is involved: the ad label is in the picture, not only in the text | yes | yes |
| The file on disk is the approved one and is H.264/AAC mp4 | yes | yes |
| `operator.commercial_activation` | when money is involved | unless the footage is owned and no money is involved |
| `publishing.enabled`, adapter switched on, account, answers and keys given | no | yes |
| Room in the daily limit (ours: 5; YouTube: 100 uploads a project) | asked | yes |

A change to the video voids the approval, and text written for an earlier render is refused. A change to the words needs `approve_text`. Moving the time does not.

The factory does the by-hand route itself: `clipfactory decide CLIP approve` approves the clip with its text and writes `<data_dir>/export/<clip>/<platform>/`. After posting, `clipfactory posted CLIP PLATFORM LINK`. `clipfactory export CLIP` writes the folder again; `clipfactory approve-text CLIP PLATFORM` is for words that came later. No command uploads.

## Review

Answers: approve, reject, revise. The last two need a reason: `selection`, `framing`, `captions`, `context`, `audio`, `rights`, `taste`. A revision can carry a trim in seconds; it becomes new bounds and refuses to cut into the hook or the pay-off. `decide_many` takes a list in which every clip is named with its own hash. There is no "approve all". Agents cannot answer.

## Never twice

One clip, one platform, one post, whoever posted it. The record is written before the first byte leaves.
- A YouTube video exists only once all bytes arrive in one session. The session's address is stored first, so a retry asks that session what happened before it sends anything.
- If the session is gone and the last bytes may have arrived, the state is `uncertain`. Nothing is sent again until a person looks at the channel and calls `settle`.
- The same file under another clip id is refused.

## Platforms without an adapter, on purpose

| Platform | Why |
|---|---|
| TikTok | "A utility tool to help upload contents to the account(s) you or your team manages" is listed as not acceptable, and unaudited apps post privately only ([source](https://developers.tiktok.com/docs/en/content-sharing-guidelines)) |
| X | Rewards exclude content that "was created or posted using automated means" ([source](https://help.x.com/en/using-x/original-content-rewards)). Whether posting through the API counts is not stated, so we assume it does |
| Instagram, Facebook | An API exists. Not built: lightly edited footage of others loses reach there, and Facebook's works for Pages only |
| Snapchat | Approved partners only |

Do not build one with a browser script. X can suspend for it, and TikTok bars "unauthorized automation".

## YouTube, if the operator ever wants it

The program never signs in, never opens an account and never accepts terms. The operator does this once:

1. In Google Cloud, make a project, enable **YouTube Data API v3** and set up the consent screen.
2. Make an OAuth client. For [Google's OAuth Playground](https://developers.google.com/oauthplayground/) choose "Web application" and add `https://developers.google.com/oauthplayground` as redirect address.
3. In the Playground, open the settings (gear), tick "use your own OAuth credentials", enter the client, and authorise only `https://www.googleapis.com/auth/youtube.upload`. Exchange the code and keep the refresh token.
4. While the project's status is **Testing**, that token stops working after [seven days](https://support.google.com/cloud/answer/15549945?hl=en).
5. Put the three values in environment variables of the account that runs the worker, not of the agent's account. Never in a file of this repository.
6. In the config file:

```yaml
publishing: {enabled: true}
operator: {commercial_activation: true}     # only when money is attached, or the footage is not our own
stages:
  distribution:
    privacy: private                        # private | unlisted | public
    timezone: America/New_York
    youtube:
      enabled: true
      account: my-channel
      made_for_kids: false                  # a legal statement about your audience; only you can make it
      client_id_env: YT_CLIENT_ID
      client_secret_env: YT_CLIENT_SECRET
      refresh_token_env: YT_REFRESH_TOKEN
```

7. Run `publish(..., DryRun(), ...)` first. It shows the exact request and sends nothing.

Facts that shaped it, read 2026-12-23 in the [reference](https://developers.google.com/youtube/data/reference/rest/v3/videos), the [resumable upload guide](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol) and the [revision history](https://developers.google.com/youtube/data/revision_history):
- Since 2026-11-02 a missing privacy value means **public**. It is always sent, and the answer is compared with what was asked.
- Since 2026-11-16 a missing paid-promotion value no longer means no. It is always sent.
- `publishAt` makes a private video public at that time. It is sent only for posts that a person made public.
- `videos.insert` has its own limit of 100 a day per project.

Not done: thumbnails (`thumbnails.set` works for Shorts since 2026-11-03, after processing) and caption files (they need a wider permission).

## Where things are kept
| What | Where |
|---|---|
| One row per clip, platform and account | table `publications`; it is never deleted from |
| Reasons, seconds and the hash of the approved words | the approval row; one `review.decision` event for each answer, also for revisions |
| The render a text was written for, who wrote it, why that time | `PublishPackage.render_sha256`, `copy_source`, `schedule_basis`, `notes` |
| The credit a licence asks for | `RightsGrant.attribution` (creator, title, link, licence); without it the credit is read from the proof, and refused when unclear |
| Platform names | one list, `core/platforms.py`: `youtube_shorts` is `youtube` |

## Open questions
1. `Source` or `SourceUse`: does the footage itself hold realistic AI scenes or voices? Until then a person answers while posting.
2. `FILE_ONLY_SWITCHES`: add `stages.distribution`. Until then this module refuses such variables itself.
3. `RenderResult.thumbnail_t`: the renderer knows it and drops it.
4. `x` and `snapchat` have facts in `config/rules/platforms.yaml` now. What no official page states is null there, and the rules then ask a person.
