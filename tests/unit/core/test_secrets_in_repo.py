"""Fails when a key or a private address is about to be committed."""
import subprocess
from pathlib import Path

import pytest

from clipfactory.core.secretscan import redact, scan

REPO = Path(__file__).resolve().parents[3]
# Built from pieces so this file does not trip its own scan.
SAMPLES = {
    "sk- style API key": "sk-" + "proj-" + "a1B2" * 8,
    "GitHub token": "ghp_" + "a1B2" * 9,
    "AWS access key": "AKIA" + "ABCD1234" * 2,
    "Google API key": "AIza" + "a1B2" * 9,
    "Hugging Face token": "hf_" + "a1B2" * 8,
    "Slack token": "xoxb-" + "1234567890-abc",
    "Tailscale key": "tskey-" + "auth-" + "k123456CNTRL",
    "private key block": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
    "JSON web token": ".".join(["eyJ" + "a1B2" * 4] * 2 + ["a1B2" * 4]),
    "bearer token": "Authorization: Bearer " + "a1B2c3" * 5,
    "password in a URL": "https://" + "me:pw@" + "host.example/x",
    "value assigned to a secret name": "ROUTER_API_KEY=" + "0123abcd" * 4,
    "private network address": "http://" + "192.168." + "1.20:8080",
    "tailnet address": "http://" + "100.101." + "102.103:11500/v1",
    "tailnet host name": "box." + "tail0abc.ts.net",
}


@pytest.mark.parametrize("kind", SAMPLES)
def test_each_kind_is_found_and_never_echoed(kind):
    found = scan("ok\n" + SAMPLES[kind])
    assert kind in {f.kind for f in found} and all(f.line == 2 for f in found)
    assert SAMPLES[kind] not in repr(found)


@pytest.mark.parametrize("text", [
    "api_key_env: DEEPSEEK_API_KEY", "http://127.0.0.1:8080", "version 10.4.2", "0.0.0.0", "100.64.0.0/10", "192.168.0.0/16", "8.8.8.8",
    "sha256: " + "ab12" * 16, "max_tokens=8192", "tokens_estimated INTEGER NOT NULL", "https://user@example.com", "1.10.4.2.1",
    "token: ${{ secrets.GITHUB_TOKEN }}", "risk-free-rate-of-return-assumption-x",
])
def test_ordinary_text_is_left_alone(text):
    assert scan(text) == []


def test_redact():
    assert redact("use " + SAMPLES["GitHub token"]) == "use [redacted GitHub token]"


def test_no_secrets_or_private_addresses_in_the_repository():
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, check=True)
    problems, seen = [], 0
    for name in filter(None, listed.stdout.decode().split("\0")):
        path = REPO / name
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        seen += 1
        problems += [f"{name}:{f.line}: {f.kind} ({f.excerpt})" for f in scan(data.decode("utf-8", "replace"))]
    assert seen > 10, "the scan did not find the repository's files"
    assert not problems, "remove these, and replace any real key:\n" + "\n".join(problems)
