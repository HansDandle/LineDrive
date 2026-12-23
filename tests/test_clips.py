import io
import os
import shutil
import subprocess

import pytest

import clips

A, B = "192.168.1.50", "192.168.1.51"


class FakeProc:
    def __init__(self, cmd, **kw):
        self.cmd = cmd
        self.returncode = None
        self.stderr = io.BytesIO(b"")

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def buf(tmp_path):
    clock = Clock()
    b = clips.ClipBuffer(str(tmp_path / "buf"), str(tmp_path / "Clips"), popen=FakeProc, clock=clock)
    b.clock_ = clock
    return b


def tuner(log, fail=None):
    def tune(channel):
        log.append(channel)
        if fail:
            raise clips.ClipError(fail)
        return A, f"http://{A}:5004/auto/v{channel}", "ffmpeg"
    return tune


class Resp:
    def __init__(self, text):
        self.text = text


def roku(app, channel_xml=""):
    def get(url, timeout=None):
        if url.endswith("/query/active-app"):
            return Resp(f'<?xml version="1.0"?><active-app><app id="{app}" type="tvin">Antenna TV</app></active-app>')
        return Resp(channel_xml)
    return get


def test_roku_on_antenna_gives_the_channel():
    xml = "<tv-channel><channel><number>7.1</number><name>KVUE-HD</name><type>air-digital</type></channel></tv-channel>"
    assert clips.roku_channel("10.0.0.5", get=roku("tvinput.dtv", xml)) == "7.1"


def test_roku_newer_firmware_reports_live_tv_as_a_numbered_app():
    def get(url, timeout=None):
        if url.endswith("/query/active-app"):
            return Resp('<active-app><app id="779845" type="appl" ui-location="tvinput.dtv">Live TV</app></active-app>')
        return Resp("<tv-channel><channel><number>7.1</number></channel></tv-channel>")
    assert clips.roku_channel("10.0.0.5", get=get) == "7.1"


def test_roku_on_an_app_or_hdmi_gives_none():
    assert clips.roku_channel("10.0.0.5", get=roku("12")) is None
    assert clips.roku_channel("10.0.0.5", get=roku("tvinput.hdmi1")) is None


def test_roku_dash_channel_numbers_become_dots():
    xml = "<tv-channel><channel><number>24-1</number></channel></tv-channel>"
    assert clips.roku_channel("10.0.0.5", get=roku("tvinput.dtv", xml)) == "24.1"


def test_command_copies_without_converting(buf):
    cmd = clips.ClipBuffer.command("ffmpeg", f"http://{A}:5004/auto/v7.1", buf.root)
    assert cmd[cmd.index("-c") + 1] == "copy"
    assert cmd[cmd.index("-hls_list_size") + 1] == str(clips.KEEP_SEGMENTS)
    assert "delete_segments" in cmd and "libx264" not in cmd


def test_follows_the_tv_and_frees_the_tuner_when_it_leaves(buf):
    log = []
    buf.sync(tuner(log))
    assert log == [] and not buf.running()  # TV not on a channel: no tuner taken
    buf.follow("7.1")
    buf.sync(tuner(log))
    assert log == ["7.1"] and buf.holding() == {(A, "7.1")}
    buf.sync(tuner(log))
    assert log == ["7.1"]  # already there
    buf.follow("24.1")
    buf.sync(tuner(log))
    assert log == ["7.1", "24.1"] and buf.holding() == {(A, "24.1")}
    buf.follow(None)
    buf.sync(tuner(log))
    assert not buf.running() and buf.holding() == set()


def test_no_free_tuner_is_reported_not_forced(buf):
    buf.follow("7.1")
    buf.sync(tuner([], fail="Both tuners are in use"))
    assert not buf.running() and buf.status()["problem"] == "Both tuners are in use"


def test_gives_way_to_a_recording_then_comes_back(buf):
    log = []
    buf.follow("7.1")
    buf.sync(tuner(log))
    assert buf.give_way([B]) is False  # recording on another box
    assert buf.give_way([A]) is True and not buf.running()
    buf.sync(tuner(log))
    assert log == ["7.1"]  # waits so the recording gets the tuner
    buf.clock_.now += clips.YIELD_SECONDS + 1
    buf.sync(tuner(log))
    assert log == ["7.1", "7.1"] and buf.running()


def test_a_dead_buffer_waits_before_retrying(buf):
    log = []
    buf.follow("7.1")
    buf.sync(tuner(log))
    buf.proc.returncode = 1
    buf.sync(tuner(log))
    assert log == ["7.1"] and not buf.running() and "stopped" in buf.status()["problem"]
    buf.clock_.now += clips.RETRY_SECONDS + 1
    buf.sync(tuner(log))
    assert log == ["7.1", "7.1"]


def test_newest_picks_enough_pieces():
    pieces = [(2.0, f"seg{i:06d}.ts") for i in range(22)]
    picked, total = clips.newest(pieces, 30)
    assert picked == [f"seg{i:06d}.ts" for i in range(7, 22)] and total == 30
    assert clips.newest(pieces[:3], 30) == (["seg000000.ts", "seg000001.ts", "seg000002.ts"], 6.0)


def test_clip_without_a_buffer_says_why(buf):
    with pytest.raises(clips.ClipError, match="antenna"):
        buf.clip("ffmpeg", [], 30)


def test_clip_name_is_safe():
    from datetime import datetime
    assert clips.clip_name(datetime(2026, 12, 21, 19, 4, 5), "7.1", "KVUE/HD") == \
        "Clip 2026-12-21 19-04-05 - 7.1 KVUEHD.mp4"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_real_buffer_and_clip(tmp_path):
    """A broadcast-like MPEG-2/AC-3 stream through the real buffer command, then a real clip"""
    source = tmp_path / "broadcast.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "20", "-c:v", "mpeg2video", "-g", "15",
                    "-c:a", "ac3", "-f", "mpegts", str(source)], check=True)
    b = clips.ClipBuffer(str(tmp_path / "buf"), str(tmp_path / "Clips"))
    subprocess.run(clips.ClipBuffer.command("ffmpeg", str(source), b.root), check=True)
    pieces = clips.segments(b.playlist)
    assert 9 <= len(pieces) <= 11 and abs(sum(l for l, _ in pieces) - 20) < 1
    b.proc = FakeProc([])  # pretend it's still airing
    b.channel = "7.1"
    path = b.clip("ffmpeg", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"], 10, "KVUE", wait=True)
    assert b.last_clip and b.last_clip.get("path") == path, b.last_clip
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout
    assert 9.5 <= float(out) <= 12.5
    assert not [d for d in os.listdir(tmp_path) if d.startswith("clip-")]  # work folder cleaned up


# --- wired into LineDrive ---------------------------------------------------------------------

def test_clip_api_explains_when_nothing_is_buffered(dvr):
    client = dvr.app.test_client()
    r = client.post("/api/clips", json={})
    assert r.status_code == 409 and "antenna" in r.get_json()["speech"]
    assert client.post("/api/clips/follow", json={"channel": "7-1"}).get_json()["wanted"] == "7.1"
    assert client.post("/api/clips/follow", json={"channel": None}).get_json()["wanted"] is None


def test_buffer_only_takes_a_free_antenna_tuner(dvr, monkeypatch):
    monkeypatch.setitem(dvr.channels, "7.1", "KVUE")
    monkeypatch.setattr(dvr, "boxes_for", lambda ch: [A])
    monkeypatch.setattr(dvr, "no_tuner_message", lambda ch=None: "Both tuners are in use (24.1, 36.1). Stop one of those to record this.")
    with pytest.raises(clips.ClipError, match="waits"):
        dvr._clip_tune("7.1")
    with pytest.raises(clips.ClipError, match="lineup"):
        dvr._clip_tune("99.9")
    monkeypatch.setattr(dvr, "no_tuner_message", lambda ch=None: None)
    box, url, _ = dvr._clip_tune("7.1")
    assert box == A and url.endswith("v7.1")


def test_recording_takes_the_buffers_tuner_before_a_viewers(dvr, monkeypatch):
    gave = []
    monkeypatch.setattr(dvr.CLIPS, "give_way", lambda boxes=None: gave.append(boxes) or True)
    answers = iter(["Both tuners are in use", None])
    monkeypatch.setattr(dvr, "no_tuner_message", lambda ch=None: next(answers))
    monkeypatch.setattr(dvr.LIVE, "stop_for_recording", lambda *a: pytest.fail("stopped a viewer"))
    monkeypatch.setattr(dvr.t, "sleep", lambda s: None)
    assert dvr.make_room("7.1", "News") is None and len(gave) == 1


def test_home_assistant_sees_the_buffer(dvr, monkeypatch):
    monkeypatch.setattr(dvr, "tuner_details", lambda: None)
    state = dvr.mqtt_state()
    assert state["clip_buffer"] == "Off" and state["last_clip"] is None
