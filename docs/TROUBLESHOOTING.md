# Troubleshooting

Start with `clipfactory doctor`: each bad line has one fix. Then `clipfactory status`: it names what is blocked and why. The rest is here.

## Nothing comes out
| You see | It means | Do |
|---|---|---|
| state `stopped`, "no worker is running" | nobody does the work | `clipfactory-service start` |
| the worker stops right away, exit code 3 | another worker has this data folder | `pgrep -af "clipfactory worker"`; stop the one you do not want |
| exit code 2 | the config has an error; systemd does not try again | `clipfactory config check` |
| `waiting`: "others keep the CPU ... busy" | your own setting `cpu_max_busy` | wait (15 minutes at most), or raise it |
| `waiting`: memory, disk, a program, a file, a time window | a limit under `resources` or `artifacts` | the text names the setting |
| everything `blocked` | a person is needed | `blocked_by` says for what |
| clips `qa_failed` | the quality check holds them | `clipfactory review CLIP` gives the reasons |

## GPU
| You see | Do |
|---|---|
| `doctor`: "clips are encoded with libx264: the NVENC test encode failed" | `ffmpeg -f lavfi -i color=black:s=640x360:d=1 -c:v h264_nvenc -f null -` shows the driver's own message. In a container the `video` capability is missing |
| "only N MB of GPU memory is free" | the language model has it. That is allowed to stay so; x264 does the work |
| faster-whisper: `libcublas.so.12` or `libcudnn` not found | installed without `--gpu nvidia`, or started past `bin/clipfactory`, which sets the library path |
| the language model reloads all the time | Hermes and the factory ask for different model ids on a server that holds one. Use the same id |

## Installing
| You see | Do |
|---|---|
| "uv is not installed" | install it from its own page; the installer does not fetch programs for you |
| "a worker that systemd (launchd) did not start is running" | stop the one in your terminal, or `clipfactory-service stop`; run the installer again |
| "built without libass" | that ffmpeg cannot draw captions. Mac: `brew install ffmpeg-full`. Linux: your distribution's own `ffmpeg` |
| "is a network folder" | choose a disk of this machine with `--data`; finished clips can be copied to the network afterwards |
| `fetch_models.py` ends with code 1 | the network or a proxy; run the installer again, finished files are kept. Behind a proxy with its own certificate git needs `GIT_SSL_CAINFO` as well |
| "Put back: ... runs as before" | the new version did not start on your data. The old one is running; the lines above say why |
| no unit files were written | there is no systemd user session here (a container, `su`). Log in properly, or run `bin/clipfactory worker` by hand |
| the user service ends when you log out | `loginctl enable-linger` |

## On a Mac
From macOS's documentation and from how the parts work; nobody has seen these on a real Mac yet.

| You see | Do |
|---|---|
| `doctor`: "this ffmpeg was built without libass" | `brew install ffmpeg-full`, then `./deploy/install.sh` once more |
| `doctor`: "the VideoToolbox test encode failed" | normal in a virtual Mac; x264 does the work. On a real one: `ffmpeg -f lavfi -i color=black:s=640x360:d=1 -c:v h264_videotoolbox -q:v 65 -f null -` shows why |
| the model server answers in the terminal, but clips come out `degraded` | System Settings, Privacy & Security, Local Network: allow `python3.12`. Each program is asked for itself, and the worker is not your terminal |
| "Operation not permitted" for a video on an external disk or in Documents, Desktop, Downloads | System Settings, Privacy & Security, Files & Folders (or Removable Volumes): allow `python3.12`. Or put videos into another folder of your home |
| `Bootstrap failed: 5: Input/output error` | launchd still holds the old one: `clipfactory-service stop`, then `start` |
| the worker is gone after a restart of the Mac | right, unless you ran `clipfactory-service enable` |
| it stops when the lid closes | macOS sleeps then. It goes on when the lid opens; no step is lost but the running one |
| "the disk NAME is not connected" | plug it in; the worker tries again every 30 seconds |
| what the worker said | `~/.local/share/clipfactory/logs/worker.log`; one job: `<data>/run/logs` |

## The agent
| You see | Do |
|---|---|
| Hermes does not know the skill | `/reload skills`; check the folder under `skills.external_dirs`; the folder name and `name:` must both be `clipping-factory` |
| it asks for status again and again | it did not load the skill, or the model is too weak: run the operator exam |
| `sudo: a password is required` | the rule in `/etc/sudoers.d/clipfactory` names another account or path |
| its shell gives up during `install.sh` | give the command 20 minutes, or run it in the background; started again it goes on where it can |
| "is not readable" when it adds a file | the file must be readable for the factory's account; use the shared folder |
| MCP over HTTP answers 401 | the token is missing or old; `clipfactory-api agent-token` makes a new one and ends the old |
| MCP over HTTP answers 421 | the address in the request is not 127.0.0.1 or localhost with port 8711; tunnel to the same port |

## Restore the database
`clipfactory-service stop`, `clipfactory-maintain restore <data>/backups/FILE`, start again. The damaged one stays beside it for a look.
