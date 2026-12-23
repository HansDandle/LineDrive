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
    assert "delete_segments" in cmd and "libx264" not in cmd


def test_buffer_is_sized_for_the_clip_length(tmp_path):
    for seconds in (1, 5, 30, 77, 100):
        b = clips.ClipBuffer(str(tmp_path / "buf"), str(tmp_path / "Clips"), popen=FakeProc, seconds=seconds)
        b.follow("7.1")
        b.sync(tuner([]))
        kept = int(b.proc.cmd[b.proc.cmd.index("-hls_list_size") + 1]) * clips.SEGMENT_SECONDS
        assert seconds + clips.SPARE_SECONDS <= kept < seconds + clips.SPARE_SECONDS + clips.SEGMENT_SECONDS


def test_clip_length_is_a_whole_number_from_1_to_100():
    assert [clips.clip_seconds(v) for v in (1, "45", 100, 0, -5, 101, "9999", 12.7)] == [1, 45, 100, 1, 1, 100, 100, 12]
    assert [clips.clip_seconds(v) for v in (None, "", "abc", [], float("inf"))] == [30] * 5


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


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_real_clips_come_out_at_the_length_asked_for(tmp_path):
    source = tmp_path / "broadcast.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "130", "-c:v", "mpeg2video", "-g", "15",
                    "-c:a", "ac3", "-f", "mpegts", str(source)], check=True)
    b = clips.ClipBuffer(str(tmp_path / "buf"), str(tmp_path / "Clips"), seconds=100)
    subprocess.run(clips.ClipBuffer.command("ffmpeg", str(source), b.root, 100), check=True)
    b.proc, b.channel = FakeProc([]), "7.1"
    for seconds in (1, 5, 100):
        path = b.clip("ffmpeg", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "35"], seconds, f"{seconds}s", wait=True)
        assert b.last_clip.get("path") == path and b.last_clip["seconds"] == seconds, b.last_clip
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True).stdout
        assert abs(float(out) - seconds) < 0.3, (seconds, out)


# --- wired into LineDrive ---------------------------------------------------------------------

@pytest.fixture
def settings(dvr, monkeypatch):
    """A config of its own, never written to disk. settings(...) sets its clips section."""
    saved = []
    monkeypatch.setattr(dvr.config, "config", {"hdhr": {"ip_address": A}})
    monkeypatch.setattr(dvr.config, "save_config", lambda: saved.append(True))
    monkeypatch.setattr(dvr, "MQTT_BRIDGE", None)

    def set_clips(**values):
        dvr.config.config["clips"] = values
    set_clips.saved = saved
    yield set_clips
    dvr.CLIPS.follow(None)


def test_off_until_turned_on(dvr, settings):
    import json
    template = json.load(open(os.path.join(os.path.dirname(clips.__file__), "config_template.json"), encoding="utf-8"))["clips"]
    settings(**template)
    assert not dvr.clips_enabled()  # a new install, or an update by someone who never set it up
    settings(**dict(template, roku="10.0.0.5"))
    assert dvr.clips_enabled()      # set up in 4.3.0, before there was a switch
    settings(enabled=False, roku="10.0.0.5")
    assert not dvr.clips_enabled()
    settings(enabled=True)
    assert dvr.clips_enabled()


def test_turned_off_it_neither_clips_nor_follows(dvr, settings):
    client = dvr.app.test_client()
    settings(enabled=False, roku="10.0.0.5")
    r = client.post("/api/clips", json={})
    assert r.status_code == 409 and "turned off" in r.get_json()["speech"]
    assert client.post("/api/clips/follow", json={"channel": "7.1"}).status_code == 409
    status = client.get("/api/clips/status").get_json()
    assert status["wanted"] is None and status["enabled"] is False and not settings.saved


def test_sending_channels_turns_it_on_if_never_chosen(dvr, settings):
    client = dvr.app.test_client()
    settings(enabled=None, roku="")
    client.post("/api/clips/follow", json={"channel": None})
    assert not dvr.clips_enabled() and not settings.saved
    assert client.post("/api/clips/follow", json={"channel": "7.1"}).get_json()["wanted"] == "7.1"
    assert dvr.clips_enabled() and settings.saved


def test_settings_page_saves_it(dvr, settings, monkeypatch):
    monkeypatch.setattr(dvr, "_restart_soon", lambda: None)
    client = dvr.app.test_client()
    page = client.get("/setup").get_data(as_text=True)
    box = page[page.index('id="clipsOn"'):]
    assert "checked" not in box[:box.index(">")]
    save = lambda **c: client.post("/api/setup/save", json={"hdhr_ip": A, "clips": c}).status_code
    assert save(enabled=True, roku=" http://192.168.1.20/ ", seconds="250") == 200
    assert dvr.config.config["clips"] == {"enabled": True, "roku": "192.168.1.20", "seconds": 100}
    page = client.get("/setup").get_data(as_text=True)
    box = page[page.index('id="clipsOn"'):]
    assert "checked" in box[:box.index(">")] and 'value="192.168.1.20"' in page
    assert save(enabled=False, roku="192.168.1.20", seconds="") == 200
    assert dvr.config.config["clips"] == {"enabled": False, "roku": "192.168.1.20", "seconds": 30}
    client.post("/api/setup/save", json={"hdhr_ip": A})  # an older page without the section
    assert dvr.config.config["clips"]["enabled"] is False


def test_settings_page_tests_the_roku(dvr, settings, monkeypatch):
    client = dvr.app.test_client()
    test = lambda roku: client.post("/api/setup/test", json={"kind": "clips", "roku": roku}).get_json()
    assert not test("")["ok"]
    monkeypatch.setattr(dvr.clip_tv, "roku_channel", lambda address: "7.1")
    assert test("10.0.0.5") == {"ok": True, "message": "Found the TV. It's on antenna channel 7.1."}

    def gone(address):
        raise dvr.requests.ConnectionError("no route")
    monkeypatch.setattr(dvr.clip_tv, "roku_channel", gone)
    assert not test("10.0.0.5")["ok"] and "No answer" in test("10.0.0.5")["message"]


def test_home_assistant_only_shows_it_when_on():
    pytest.importorskip("paho.mqtt.client")
    from mqtt_bridge import MqttBridge

    def announced(on):
        bridge, sent = MqttBridge({}, dict, print, clips=on), {}
        bridge.client.publish = lambda topic, payload, retain=False: sent.update({topic: payload})
        bridge._announce()
        return sent
    topics = [f"homeassistant/{t}/config" for t in
              ("sensor/linedrive/clip_buffer", "sensor/linedrive/last_clip", "button/linedrive/clip")]
    on, off = announced(True), announced(False)
    assert all(on[t] for t in topics)
    assert all(off[t] == "" for t in topics)  # an empty config removes what 4.3.0 added
    assert set(on) == set(off) and off["homeassistant/button/linedrive/stop_recording/config"]


def test_clip_api_explains_when_nothing_is_buffered(dvr, settings):
    settings(enabled=True)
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
