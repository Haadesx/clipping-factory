# Troubleshooting

Start with `clipfactory doctor`: each bad line has one fix. Then `clipfactory status`: it names what is blocked and why. The rest is here.

## Nothing comes out
| You see | It means | Do |
|---|---|---|
| state `stopped`, "no worker is running" | nobody does the work | `systemctl --user start clipfactory-worker` |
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
| "a worker that systemd did not start is running" | stop the one in your terminal, run the installer again |
| `fetch_models.py` ends with code 1 | the network or a proxy; run the installer again, finished files are kept. Behind a proxy with its own certificate git needs `GIT_SSL_CAINFO` as well |
| "Put back: ... runs as before" | the new version did not start on your data. The old one is running; the lines above say why |
| no unit files were written | there is no systemd user session here (a container, `su`). Log in properly, or run `bin/clipfactory worker` by hand |
| the user service ends when you log out | `loginctl enable-linger` |

## The agent
| You see | Do |
|---|---|
| Hermes does not know the skill | `/reload skills`; check the folder under `skills.external_dirs`; the folder name and `name:` must both be `clipping-factory` |
| it asks for status again and again | it did not load the skill, or the model is too weak: run the operator exam |
| `sudo: a password is required` | the rule in `/etc/sudoers.d/clipfactory` names another account or path |
| "is not readable" when it adds a file | the file must be readable for the factory's account; use the shared folder |
| MCP over HTTP answers 401 | the token is missing or old; `clipfactory-api agent-token` makes a new one and ends the old |
| MCP over HTTP answers 421 | the address in the request is not 127.0.0.1 or localhost with port 8711; tunnel to the same port |

## Restore the database
`systemctl --user stop clipfactory-worker`, `clipfactory-maintain restore <data>/backups/FILE`, start again. The damaged one stays beside it for a look.
