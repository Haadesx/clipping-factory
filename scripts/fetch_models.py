#!/usr/bin/env python3
"""Fetch the pinned models in config/models.lock.json into ./models and verify every byte.

    python scripts/fetch_models.py                 # core models
    python scripts/fetch_models.py --group test    # also: extra, all
    python scripts/fetch_models.py --check         # verify only; exit 1 when anything is off
    python scripts/fetch_models.py --licences      # what each model's weights allow

Standard library only. Nothing is moved into place until its checksum matches.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "config" / "models.lock.json"


class FetchError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def problems(model: dict[str, Any], dest: Path) -> list[str]:
    """Missing or altered files; empty when the model is installed correctly."""
    out = []
    for name, digest in model["files"].items():
        p = dest / name
        if not p.is_file():
            out.append(f"missing {name}")
        elif sha256(p) != digest:
            out.append(f"checksum differs: {name}")
    return out


def download(url: str, out: Path) -> None:
    if not url.startswith("https://"):
        raise FetchError(f"refusing a URL that is not https: {url}")
    with urllib.request.urlopen(url, timeout=60) as r, out.open("wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def git_file(source: dict[str, str], out: Path, tmp: Path) -> None:
    repo = tmp / "repo"
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, timeout=300)  # noqa: E731
    subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
    run("fetch", "-q", "--depth", "1", "--filter=blob:none", source["repo"], source["commit"])
    run("config", "remote.origin.url", source["repo"])
    run("config", "remote.origin.promisor", "true")
    out.write_bytes(run("cat-file", "blob", f"{source['commit']}:{source['path']}").stdout)


def install(model: dict[str, Any], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    source = model["source"]
    with tempfile.TemporaryDirectory(dir=dest, prefix=".fetch-") as d:
        tmp = Path(d)
        got = tmp / "download"
        if source["type"] == "git":
            git_file(source, got, tmp)
        else:
            download(source["url"], got)
        if (digest := sha256(got)) != model["sha256"]:
            raise FetchError(f"{model['name']}: expected sha256 {model['sha256']}, got {digest}")
        staged = tmp / "staged"
        if source["type"] == "archive":
            with tarfile.open(got) as tar:                # only the files we pinned, never the whole archive
                for name in model["files"]:
                    tar.extract(tar.getmember(name), staged, filter="data")
        else:
            staged.mkdir()
            shutil.move(got, staged / next(iter(model["files"])))
        if bad := problems(model, staged):
            raise FetchError(f"{model['name']}: {'; '.join(bad)}")
        for name in model["files"]:
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            os.chmod(staged / name, 0o644)
            os.replace(staged / name, dest / name)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", type=Path, default=Path(os.environ.get("CLIPFACTORY_MODELS") or ROOT / "models"))
    ap.add_argument("--lock", type=Path, default=LOCK)
    ap.add_argument("--group", choices=["core", "extra", "test", "all"], default="core")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--licences", action="store_true")
    a = ap.parse_args(argv)
    models = [m for m in json.loads(a.lock.read_text())["models"] if a.group == "all" or m["group"] in ("core", a.group)]
    if a.licences:
        for m in models:
            lic = m["licence"]
            print(f"{m['name']}\n  {lic['id']}  commercial use: {'yes' if lic['commercial'] else 'NO'}  {lic['url']}")
            for k in ("evidence", "attribution", "note"):
                if lic.get(k):
                    print(f"  {k}: {lic[k]}")
        return 0
    failed = 0
    for m in models:
        bad = problems(m, a.dest)
        if not bad:
            print(f"ok       {m['name']}")
        elif a.check:
            failed += 1
            print(f"BAD      {m['name']}: {'; '.join(bad)}")
        else:
            print(f"fetching {m['name']} ({m['size'] / 1e6:.0f} MB)", flush=True)
            try:
                install(m, a.dest)
                print(f"ok       {m['name']}")
            except (FetchError, OSError, KeyError, tarfile.TarError, subprocess.SubprocessError) as e:
                failed += 1
                print(f"FAILED   {m['name']}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
