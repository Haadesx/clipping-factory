from datetime import datetime

import orch_fakes as fk
import pytest

from clipfactory.orchestrator import resources as rs
from clipfactory.orchestrator.resources import Gpu, Policy, Verdict


def policy(tmp_path, busy=5, ram=8000, running=(), now="2026-12-23 23:00", tick=None, **res):
    cfg = fk.config(tmp_path, resources=res)
    return Policy(cfg, local_now=lambda: datetime.fromisoformat(now), monotonic=tick or (lambda: 0.0), busy=lambda: busy, ram=lambda: ram, running=lambda: set(running))


@pytest.mark.parametrize(("windows", "at", "ok"), [
    ([], "12:00", True), (["22:00-07:00"], "23:30", True), (["22:00-07:00"], "06:59", True), (["22:00-07:00"], "07:00", False), (["09:00-12:00"], "12:00", False),
    (["09:00-12:00", "20:00-21:00"], "20:15", True)])
def test_windows(windows, at, ok):
    assert rs.in_window(windows, datetime.fromisoformat(f"2026-12-23 {at}")) is ok


def test_policy_reasons(tmp_path):
    assert policy(tmp_path).heavy().ok
    assert "01:00-02:00" in policy(tmp_path, windows=["01:00-02:00"]).heavy().why
    assert "blender" in policy(tmp_path, running={"blender", "bash"}, yield_to_programs=["blender"]).heavy().why
    assert "memory" in policy(tmp_path, ram=500, ram_free_mb=2000).heavy().why
    assert policy(tmp_path, running={"bash"}, yield_to_programs=["blender"]).heavy().ok


def test_a_busy_cpu_delays_but_does_not_stop_us_for_ever(tmp_path):
    now = [0.0]
    p = policy(tmp_path, busy=99, cpu_max_busy=80, patience_s=600, tick=lambda: now[0])
    first = p.heavy()
    assert not first.ok and not first.firm
    now[0] = 599
    assert not p.heavy().ok
    now[0] = 601
    assert p.heavy() == Verdict()
    now[0] = 602                                         # the next job waits anew
    assert not p.heavy().ok


def test_disk(tmp_path):
    cfg = fk.config(tmp_path, artifacts={"min_free_gb": 10_000_000})
    v = rs.disk_room(cfg)
    assert not v.ok and "GB free" in v.why and v.fix


def test_encoder_choice():
    from functools import partial
    pick = partial(rs.pick_encoder, mac=False)
    r = fk.config(fk.Path("/tmp/x")).resources
    on = r.model_copy(update={"gpu": "encode", "vram_free_mb": 1500, "gpu_max_busy": 80})
    free = lambda: [Gpu("RTX", 4000, 10)]  # noqa: E731
    assert pick(on, look=free, works=lambda n: True)[0] == "h264_nvenc"
    assert pick(on, look=free, works=lambda n: False) == ("libx264", "the NVENC test encode failed")
    tried = []
    for seen in ([], [Gpu("RTX", 900, 0)], [Gpu("RTX", 9000, 95)]):
        name, why = pick(on, look=lambda s=seen: s, works=lambda n: tried.append(n) or True)
        assert name == "libx264" and why
    assert tried == []                                   # a full card is not even tested
    assert pick(r, look=free, works=lambda n: True)[0] == "libx264"


def test_a_mac_encodes_with_its_own_hardware_by_the_same_rules():
    r = fk.config(fk.Path("/tmp/x")).resources
    on, tried = r.model_copy(update={"gpu": "encode"}), []
    assert rs.pick_encoder(on, mac=True, works=lambda n: tried.append(n) or True)[0] == "h264_videotoolbox" and tried == ["h264_videotoolbox"]
    assert rs.pick_encoder(on, mac=True, works=lambda n: False) == ("libx264", "the VideoToolbox test encode failed")
    assert rs.pick_encoder(r, mac=True, works=lambda n: True)[0] == "libx264"      # switched off


def test_nvidia_smi_is_read_only(monkeypatch, tmp_path):
    fake = tmp_path / "nvidia-smi"
    fake.write_text(f"#!/bin/sh\necho \"$@\" > {tmp_path}/args\necho 'NVIDIA GeForce RTX 5090, 812, 97'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert rs.gpus() == [Gpu("NVIDIA GeForce RTX 5090", 812, 97)]
    assert (tmp_path / "args").read_text().startswith("--query-gpu=")


def test_thread_cap(tmp_path):
    cfg = fk.config(tmp_path, resources={"threads": 1}, stages={"asr": {"threads": 64}, "render": {"threads": 0}})
    from clipfactory.orchestrator.tools import Tools
    assert Tools(cfg).settings()["asr"]["threads"] == 1 and Tools(cfg).settings()["render"]["threads"] == 1


def test_libraries_see_a_gpu_only_when_policy_allows(monkeypatch, tmp_path):
    from clipfactory.orchestrator import tools
    monkeypatch.setattr(tools, "_HIDDEN", None)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    with tools.gpu_visible(False):
        assert fk.os.environ["CUDA_VISIBLE_DEVICES"] == ""
        with tools.gpu_visible(True):
            assert "CUDA_VISIBLE_DEVICES" not in fk.os.environ
        assert fk.os.environ["CUDA_VISIBLE_DEVICES"] == ""
    assert "CUDA_VISIBLE_DEVICES" not in fk.os.environ
