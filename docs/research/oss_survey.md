# Open-source survey: build or adopt

Verified 2026-12-23. Machine-readable list: `data/components.json` (88 entries). Protocol: `docs/research/PROTOCOL.md`.

**How this was checked.** Repository facts come from the GitHub search API plus each repo's README and LICENSE. Weight licences come from the Hugging Face model card or tag, or the README where the weights live in the repo. Nothing was installed or run, so every speed and quality figure is the author's own unless marked otherwise. "Last commit" is GitHub's last push date (for a model, the date its Hub page last changed). Maintainer counts were not readable from here; the contributor API was blocked. This is an engineering reading of licences, not legal advice.

## 1. Conclusions

1. **Build the clipper; do not adopt one.** No open clipper found combines a rights gate, evidence, payout accounting and calibrated ranking. The best ones are also AGPL, or MIT code that installs AGPL parts.
2. **The analysis stages can run on the CPU.** Parakeet v3 runs at 36x real time on a 9800X3D [S1], so an hour of audio takes about 1 min 40 s (ESTIMATE). That removes most contention with the LLM router and ComfyUI.
3. **Two ADR choices are out of date.** Nemotron 3 Diarization (Sept 2026) and Cohere Transcribe 2 (Dec 2026) are both permissively licensed and report better numbers than the planned parts.
4. **Active speaker detection should be on by default.** LR-ASD is small, MIT and cheap on a CPU.
5. **Moment selection is the unsolved part.** On 13K podcasts, zero-shot GPT-4o did about as well as a frequency baseline, and the best tuned model reached F1 0.197 [S2]. Spend our effort on evaluation, ranking and outcome data.
6. **Licence traps are real and common.** Section 3 lists nine. A CI check should enforce the list.

## 2. Build versus adopt, per component

| Stage | Decision | Component | Code licence | Weights licence | Main evidence | Integration cost |
|---|---|---|---|---|---|---|
| ASR, baseline | Adopt | faster-whisper, large-v3-turbo | MIT | MIT | 13 min of audio in 16 s, 4.5 GB, 3070 Ti, large-v2 int8 batch 8 [S3] | Low, already planned |
| ASR, GPU candidate | Adopt after bake-off | Cohere Transcribe 2 (2B) | Apache-2.0 | Apache-2.0 | 4.97% average WER against 8.24% for whisper-large-v3 [S4] | Medium: transformers 5.27+ |
| ASR, CPU path | Adopt | Parakeet TDT 0.6B v3 on onnx-asr | MIT | CC-BY-4.0 | 36x real time on CPU [S1]; 6.95% WER [S4] | Low |
| Voice activity | Adopt | Silero VAD | MIT | MIT | Under 1 ms per 30 ms chunk on one thread [S5] | Low |
| Diarisation | Adopt | Nemotron 3 Diarization (100M) | Apache-2.0 | OpenMDW-1.1 | DER 12.73% on DIHARD III full; 1340x real time on a workstation GPU [S6] | Medium |
| Diarisation, fallback | Adopt | sherpa-onnx: segmentation-3.0 + CAM++ | Apache-2.0 | MIT + Apache-2.0 | About 105 s per source hour, 4-core VM [S7] | Low, already planned |
| Laughter, applause | Adopt | CED-tiny via sherpa-onnx; Zencastr model for laughter | Apache-2.0; MIT | Apache-2.0; MIT | Zencastr: precision 0.88 at recall 0.70, onset error 1.6 s [S8] | Low |
| Scene cuts | Adopt | PySceneDetect first, TransNetV2 for gradual cuts | BSD-3; MIT | none; MIT | TransNetV2 F1: 77.9 ClipShots, 96.2 BBC [S9] | Low |
| Face detection | Adopt | YuNet; BlazeFace as swap-in | MIT; Apache-2.0 | MIT; Apache-2.0 | WIDER AP 0.834 / 0.824 / 0.708 [S10] | Low, already planned |
| Tracking | Build | IoU tracker; ByteTrack from roboflow/trackers if needed | Apache-2.0 | none | Clean-room implementations [S11] | Low |
| Active speaker | Adopt | LR-ASD exported to ONNX | MIT | MIT | AVA mAP 94.45 [S12]; about 1 CPU second per second of split footage [S13] | Medium |
| Person or object, no face | Adopt when needed | RF-DETR Nano to Large | Apache-2.0 | Apache-2.0 | Commercial self-hosting stated in the README [S14] | Low |
| Moment selection | Build | LLM + rules + signals + rerank | ours | n/a | [S2] and section 5 | High: the core of the product |
| Visual check | Adopt | Qwen4-35B-A3B through the router | Apache-2.0 | Apache-2.0 | Accepts image and video input over the same API [S15] | Low |
| Edit planning, reframing | Build | Our own planner | ours | n/a | Reelsaw's notes are the best public guide [S13] | Medium |
| Captions, rendering | Adopt | FFmpeg + libass | LGPL/GPL; ISC | none | Cutawan burns 12 styles this way [S16] | Low, already planned |
| HTML motion graphics | Later, if needed | HyperFrames | Apache-2.0 | none | No render fee or size threshold [S17] | Medium: Node 22, Chrome |
| Publishing (off) | Later, as a separate service | Postiz | AGPL-3.0 | none | Needs our own approved platform apps [S18] | Medium |
| Analytics, payouts | Build | Our importer and ledger | ours | n/a | No matching open project found | Medium |
| Agent skill | Build | Hermes skill that calls our CLI | ours | n/a | Section 6 | Low |

## 3. Licence traps

| Item | Why it is a trap | Do instead |
|---|---|---|
| InsightFace SCRFD, RetinaFace, buffalo_l | Code MIT; README limits the models to non-commercial research, including automatic downloads [S19] | YuNet or BlazeFace |
| Ultralytics YOLO, BoxMOT | AGPL-3.0. Private use is allowed; offering the tool over a network or shipping it triggers source duties | RF-DETR, roboflow/trackers |
| RF-DETR `[plus]` sizes (Atto, Femto, Pico, XL, 2XL) | Commercial self-hosting needs a paid add-on [S14] | Nano to Large |
| DiariZen | Code MIT; weights CC-BY-NC-4.0 [S20] | Nemotron 3 |
| Sortformer 4spk **v1** | Weights CC-BY-NC-4.0 [S21] | Nemotron 3 |
| ctc-forced-aligner | Code BSD; default aligner model CC-BY-NC-4.0 [S22] | Native ASR word times, or wav2vec2-base-960h (Apache-2.0) |
| Moonshine legacy non-English models | Non-commercial community licence [S23] | Any ASR above |
| LoCoNet; UniTalk checkpoints | No licence stated in the repo | LR-ASD |
| SupoClip | Now a non-commercial licence. An individual may earn from own channels and authorised campaigns; client work, teams and resale need permission [S24] | Build |

**Residual risks to accept knowingly**

- **YuNet** weights are published as MIT but were trained on WIDER FACE, whose Hub card says CC-BY-NC-ND-4.0 [S25]. Whether a dataset licence reaches trained weights is unsettled. BlazeFace avoids the question if a client ever asks.
- **LR-ASD** ships AVA and TalkSet weights under MIT. TalkSet was built from VoxCeleb2 and LRS3 [S26], and we could not confirm LRS3's terms (its page returned 404). Use the AVA weights unless our own test shows a clear loss.
- **Attribution**: Parakeet, community-1 and the WeSpeaker model are CC-BY-4.0. Keep a NOTICE file.

## 4. Speech

Open ASR Leaderboard v1.18.0 (4 Dec 2026), English, nine sets, as reprinted on Cohere's card [S4]. A vendor printed this table, so check the live board before quoting it.

| Model | Avg WER % | Licence | Word times | Languages |
|---|---|---|---|---|
| Cohere Transcribe 2 (2B) | 4.97 | Apache-2.0 | Native, 10 ms | 14 |
| Cohere Transcribe 2 Nano (450M) | 5.77 | Apache-2.0 | Native, 10 ms | 14 |
| Qwen3-ASR 1.7B | 6.15 | Apache-2.0 | Separate 0.6B aligner | 52 incl. dialects |
| Parakeet TDT 0.6B v3 | 6.95 | CC-BY-4.0 | Native | 25 |
| whisper-large-v3 | 8.24 | Apache-2.0 | Approximate | 99 |

- **Why Cohere 2 matters here:** verbatim mode keeps "uh" and repeats, which filler removal needs. The card reports no output on non-speech clips (0.00% on HushBench), so fewer invented captions over music. Word times were evaluated only on English, French and Dutch.
- **Why not switch blindly:** the model is about two weeks old and most rows are Cohere's own runs.
- **VRAM:** the 2B weights need about 4.3 GB at 16-bit (ESTIMATE: 2.147B x 2 bytes), before audio buffers. That will not fit beside a loaded router, so it needs the GPU lease. Nano and Parakeet do not.
- **Bake-off:** 5 sources we are allowed to use (solo, interview, panel, noisy, stream), 10 minutes each hand-corrected. Measure WER, word-start error at the clip edges, and false text on silence. Pick by that, not by the table.

Diarisation: Nemotron reports 12.73% DER on DIHARD III full; pyannote community-1 reports 20.2% on its own page [S6][S27]. Different harnesses, so treat it as a strong hint. Nemotron is capped at 8 speakers. Its CPU speed is UNKNOWN; the ONNX build needs a test.

## 5. Finding moments

- **Evidence that models are weak at this:** Rhapsody's labels are YouTube "most replayed" peaks. Best precision 0.266, best F1 0.197. Audio features helped the tuned model [S2]. ShortsFlow measured its keyless picker at recall 0.23 and precision 0.45, against labels made by an AI model, not people. A 7B reranker made it worse because it scored nearly everything 7 to 9 [S28].
- **What to borrow (ideas, not code):**
  - Windows of about 3 minutes with overlap, to avoid favouring the start of a long transcript [S29].
  - Rank the top candidates head to head, and rotate the order: one project saw the last item in a batch score about 2 points lower [S29].
  - Never put example scores in the prompt; small judges copy them [S29].
  - Snap to sentence ends after the model proposes, never before [S29].
  - Laughter as evidence for a "funny" claim. Its onset error (1.6 s) is too large to cut on [S8].
  - Unique chatters, not message count, for stream chat spikes.
- **Moment-retrieval libraries (Lighthouse, QD-DETR): avoid.** They answer a text query from visual features. Our footage is led by speech.
- **Rhapsody data:** gated, no licence tag, and the authors describe academic use. Use the metrics, not the data, for a commercial ranker.
- **Multimodal model watching everything: no.** Send only the shortlist, as a contact sheet or short clip, to the same model id that did the selection, provided that model accepts images (Qwen4-35B-A3B does; confirm the build the router serves keeps vision). It catches missing visual context, on-screen text and dead framing.

## 6. Framing, rendering, publishing, skills

- **Active speaker.** A model trained on AVA fell to 77.5 mAP on UniTalk's real-world footage, and to 64.8 on its hard set [S30]. So a low-confidence span must fall back to a split or wide layout. Reelsaw found that YuNet boxes are tighter than the faces LR-ASD was trained on and widens them 1.35x [S13]. Copy that fact.
- **No-model fallback.** Clipify compares motion energy in each mouth region with plain ffmpeg [S31]. It matches our "none" principle.
- **Remotion.** Free for an individual or a company of up to 3. Otherwise automation costs $0.01 a render with a $100 monthly minimum [S32]. Version 5 counts contractors and founders and requires usage reporting [S33]. HyperFrames does the same job under Apache-2.0.
- **Postiz.** AGPL is workable if we run it unmodified in its own container and talk to its API. It does not remove platform review: self-hosters create their own apps, and approval "can take weeks" [S18]. Mixpost's free edition lacks TikTok, Instagram and YouTube [S34].
- **Skills.** OpusClip and VideoDB publish agent skills, but both drive a paid cloud. Local skills such as claude-shorts keep editing logic in prompts. Ours should call typed commands so cheap models cannot improvise.

## 7. Open clippers

| Project | Stars | Licence | Last push | Worth borrowing | Why not adopt |
|---|---|---|---|---|---|
| AutoClip | 24.9K | MIT | 2026-12-23 | Task flow, MCP server | Desktop product; README shows no rights or payout layer |
| OpenShorts | 10.8K | MIT, `cloud/` separate | 2026-12-23 | Layout per scene, captions on the split seam | Installs Ultralytics |
| SupoClip | 4.6K | Non-commercial | 2026-12-23 | Nothing needed | Licence |
| Clips Kitty | 921 | Apache-2.0 | 2026-12-23 | Chat-spike signal | Installs Ultralytics |
| HotClip | 612 | AGPL-3.0 | 2026-12-21 | Reranking, source-range ledger, local A/B records | AGPL |
| Cutawan | 118 | MIT | 2026-12-09 | LR-ASD in ONNX, reaction detection | TypeScript desktop app |
| publikclip | 74 | AGPL-3.0 | 2026-12-22 | Table of weight licences | AGPL |
| ShortsFlow | 39 | MIT | 2026-12-22 | Honest benchmark page | Uses Remotion for animated captions |
| Reelsaw | 36 | AGPL-3.0 | 2026-12-23 | Selection, layout and evaluation notes | AGPL; two months old |

Stars show attention, not quality. FACT, high for licences and dates; quality claims are the projects' own.

## 8. Changes proposed to ADR 0001

| # | Current | Proposed | Why |
|---|---|---|---|
| 5a | faster-whisper on the rig | Keep as baseline. Add an onnx-asr adapter and make CPU transcription the default when the GPU is busy. Trial Cohere Transcribe 2 | Better accuracy and native times; no lease needed |
| 5b | Diarisation by sherpa-onnx | Nemotron 3 first, sherpa-onnx as fallback | Lower reported error, overlap handling, permissive and ungated |
| 6 | Heavier ASD optional | LR-ASD on by default. Diarisation x mouth motion becomes the fallback | Small, MIT, CPU |
| 4 | LLM proposes; features veto and re-rank | Keep. Add head-to-head ranking, laughter evidence and a visual check of the shortlist with the same model id | Section 5 |
| 7 | GPU lease | Keep, but take it only for LLM calls, NVENC and the optional 2B ASR | Section 1, point 2 |
| 2 | Remotion possible behind the interface | Name HyperFrames instead | Licence |
| new | Not stated | Scene cuts: PySceneDetect then TransNetV2 | Missing from the ADR |
| new | Not stated | Weights manifest (URL, SHA-256, licence) and a CI deny-list: `ultralytics`, `boxmot`, `insightface`, `rfdetr[plus]`, `ctc-forced-aligner` | Section 3 |

Unchanged and supported by the evidence: Python monolith, SQLite, FFmpeg + libass, an OpenAI-compatible client without an agent framework, YuNet.

## 9. Gaps

- No component was run. RTX 5090 and 9950X3D figures are all UNKNOWN; the nearest CPU figure is a 9800X3D.
- CPU speed of Nemotron 3 ONNX and Cohere Nano: not found.
- LRS3 terms, the NVIDIA Open Model License text and the Qwen3-Omni licence text were not read.
- pyannote community-1's card is gated. Its licence comes from the public Hub tag and the WhisperX README.
- NVENC session limits for the 5090 were seen only in search excerpts that disagreed. Check NVIDIA's matrix.
- Contributor counts were unavailable, so single-maintainer risk is only noted where obvious.

## Sources

All verified 2026-12-23. Type: official = the project's or model owner's own page.

| S# | Title | URL | Type | Published | Used for |
|---|---|---|---|---|---|
| S1 | onnx-asr README | https://github.com/istupakov/onnx-asr | official | pushed 2026-12-21 | CPU speed |
| S2 | Rhapsody paper | https://arxiv.org/abs/2505.19429 | official (paper) | 2025-05 | Moment-selection limits |
| S3 | faster-whisper README | https://github.com/SYSTRAN/faster-whisper | official | pushed 2026-12-21 | Speed, VRAM |
| S4 | Cohere Transcribe 2 card | https://huggingface.co/CohereLabs/cohere-transcribe-2.0 | vendor | 2026-12 | WER table, features |
| S5 | Silero VAD README | https://github.com/snakers4/silero-vad | official | pushed 2026-11-26 | Speed, licence |
| S6 | Nemotron 3 Diarization card | https://huggingface.co/nvidia/Nemotron-3-Diarization | vendor | 2026-09-23 | DER, speed, licence |
| S7 | Cutawan speaker notes | https://github.com/JeremySNR/cutawan/blob/HEAD/docs/speaker-diarization.md | official | 2026-11-22 | CAM++ cost |
| S8 | Zencastr laughter-detection card | https://huggingface.co/zencastr/laughter-detection | vendor | 2026-09-28 | Precision, onset error |
| S9 | TransNetV2 README | https://github.com/soCzech/TransNetV2 | official | pushed 2023-12-04 | F1 |
| S10 | YuNet README | https://github.com/opencv/opencv_zoo/tree/HEAD/models/face_detection_yunet | official | pushed 2026-10-20 | AP, licence |
| S11 | roboflow/trackers README | https://github.com/roboflow/trackers | official | pushed 2026-12-22 | Tracker licence |
| S12 | LR-ASD README | https://github.com/Junhua-Liao/LR-ASD | official | pushed 2025-03-23 | mAP, F1, licence |
| S13 | Reelsaw layout notes | https://github.com/osbytes/reelsaw/blob/HEAD/docs/LAYOUTS.md | official | pushed 2026-12-23 | ASD practice |
| S14 | RF-DETR README | https://github.com/roboflow/rf-detr | official | pushed 2026-12-23 | Size-by-size licences |
| S15 | Qwen4-35B-A3B card | https://huggingface.co/Qwen/Qwen4-35B-A3B | vendor | 2026-12 | Video input, licence |
| S16 | Cutawan README | https://github.com/JeremySNR/cutawan | official | pushed 2026-12-09 | libass styles |
| S17 | HyperFrames README | https://github.com/heygen-com/hyperframes | official | pushed 2026-12-23 | Licence, needs |
| S18 | Postiz README | https://github.com/gitroomhq/postiz-app | official | pushed 2026-12-23 | Licence, platform apps |
| S19 | InsightFace README | https://github.com/deepinsight/insightface | official | pushed 2026-12-17 | Model terms |
| S20 | DiariZen README | https://github.com/BUTSpeechFIT/DiariZen | official | pushed 2026-08-04 | Weight terms |
| S21 | Sortformer v1 Hub entry | https://huggingface.co/nvidia/diar_sortformer_4spk-v1 | official | 2026-09-23 | Weight terms |
| S22 | MMS aligner Hub entry | https://huggingface.co/MahmoudAshraf/mms-300m-1130-forced-aligner | official | 2026-04-15 | Weight terms |
| S23 | Moonshine LICENSE | https://github.com/moonshine-ai/moonshine/blob/HEAD/LICENSE | official | pushed 2026-11-10 | Weight terms |
| S24 | SupoClip LICENSE v1.1 | https://github.com/FujiwaraChoki/supoclip/blob/HEAD/LICENSE | official | 2026-11-19 | Terms |
| S25 | WIDER FACE Hub entry | https://huggingface.co/datasets/CUHK-CSE/wider_face | official | 2024-01-18 (old) | Dataset licence |
| S26 | TalkNet README | https://github.com/TaoRuijie/TalkNet-ASD | official | pushed 2023-10-23 (old) | TalkSet origin |
| S27 | pyannote.audio README | https://github.com/pyannote/pyannote-audio | official | table 2025-09 | DER |
| S28 | ShortsFlow benchmarks | https://github.com/ghost1412/shortsflow/blob/HEAD/docs/BENCHMARKS.md | official | 2026-12-03 | Picker recall |
| S29 | Reelsaw selection notes | https://github.com/osbytes/reelsaw/blob/HEAD/docs/SELECTION.md | official | pushed 2026-12-23 | Selection practice |
| S30 | UniTalk paper | https://arxiv.org/abs/2505.21954 | official (paper) | 2025-05 | ASD generalisation |
| S31 | Clipify README | https://github.com/louisedesadeleer/clipify | official | pushed 2026-12-04 | Mouth-motion method |
| S32 | Remotion licence pricing | https://www.remotion.dev/docs/license/pricing | official | undated | Price |
| S33 | Remotion 5.0 licence changes | https://www.remotion.dev/docs/license/5-0-changes | official | undated | Terms |
| S34 | Mixpost README | https://github.com/inovector/mixpost | official | pushed 2026-12-18 | Edition limits |

Confidence: high for licences read from a LICENSE file or model tag; medium for authors' benchmarks; low for anything carried over to our hardware before we test it.
