import os
from datetime import datetime

import pytest

STARTED = datetime(2026, 9, 26, 22, 29)


def test_names_follow_media_server_conventions(dvr):
    snl = {"title": "Saturday Night Live", "episode_title": "Jalen Brunson; KATSEYE", "season_number": "52", "episode_number": "1"}
    assert dvr.recording_basename(snl, STARTED) == "Saturday Night Live - S52E01 - Jalen Brunson; KATSEYE"
    news = {"title": "KXAN News at 10PM Saturday"}
    assert dvr.recording_basename(news, STARTED) == "KXAN News at 10PM Saturday - 2026-09-26 - 10-29 PM"
    titled = {"title": "Nature", "episode_title": "Owls"}
    assert dvr.recording_basename(titled, STARTED) == "Nature - 2026-09-26 - Owls"
    daily = {"title": "The Price Is Right", "season_number": "1988", "episode_number": "6963"}
    assert dvr.recording_basename(daily, STARTED) == "The Price Is Right - S1988E6963"
    movie = {"title": "The Graduate", "genre": "Movie", "year": "1967"}
    assert dvr.recording_basename(movie, STARTED) == "The Graduate (1967)"
    unsafe = {"title": "CSI: Vegas?", "episode_title": 'Who/What "Now"...', "season_number": "3", "episode_number": "4"}
    assert dvr.recording_basename(unsafe, STARTED) == "CSI Vegas - S03E04 - Who-What Now"


def test_folders(dvr):
    root = dvr.SAVE_DIR
    assert dvr.recording_folder({"title": "Saturday Night Live", "season_number": "52"}) == \
        os.path.join(root, "TV", "Saturday Night Live", "Season 52")
    assert dvr.recording_folder({"title": "KXAN News"}) == os.path.join(root, "TV", "KXAN News")
    assert dvr.recording_folder({"title": "Heat", "genre": "Movie", "year": "1995"}) == os.path.join(root, "Movies", "Heat (1995)")
    assert dvr.recording_folder(None) == os.path.join(root, "Other")


def test_already_recorded_matches_number_or_title(dvr):
    season = os.path.join(dvr.SAVE_DIR, "TV", "Saturday Night Live", "Season 51")
    os.makedirs(season, exist_ok=True)
    open(os.path.join(season, "Saturday Night Live - S51E04 - Miles Teller.mp4"), "w").close()
    dvr._LIBRARY_CACHE["at"] = 0
    have = lambda **p: dvr.already_recorded(dict({"title": "Saturday Night Live"}, **p))
    assert have(season_number="51", episode_number="4")
    assert have(episode_title="Miles Teller")
    assert not have(season_number="52", episode_number="1", episode_title="Jalen Brunson; KATSEYE")
    assert not have(episode_title="Saturday Night Live")       # a bare show name isn't an episode
    assert not dvr.already_recorded({"title": "KXAN News"})     # no episode info: always record


def test_already_recorded_reads_year_seasons_from_the_file_name(dvr):
    season = os.path.join(dvr.SAVE_DIR, "TV", "The Price Is Right", "Season 1988")
    os.makedirs(season, exist_ok=True)
    open(os.path.join(season, "The Price Is Right - S1988E6963.mp4"), "w").close()
    dvr._LIBRARY_CACHE["at"] = 0
    assert dvr.already_recorded({"title": "The Price Is Right", "season_number": "1988", "episode_number": "6963"})
    assert not dvr.already_recorded({"title": "The Price Is Right", "season_number": "1988", "episode_number": "6964"})


def test_nfo_keeps_the_first_broadcast_apart_from_the_recording(dvr, tmp_path):
    def nfo(**prog):
        dvr.write_nfo(str(tmp_path / "x.mp4"), dict({"title": "The Price Is Right"}, **prog), STARTED)
        return (tmp_path / "x.nfo").read_text(encoding="utf-8")
    rerun = nfo(original_air_date="1988-03-14", season_number="1988", episode_number="6963")
    assert "<aired>1988-03-14</aired>" in rerun and "<dateadded>2026-09-26 22:29:00</dateadded>" in rerun
    assert "<season>1988</season>" in rerun and "<episode>6963</episode>" in rerun
    assert "<aired>2026-09-26</aired>" in nfo()


def test_unique_path_never_overwrites(dvr, tmp_path):
    open(tmp_path / "Show.mp4", "w").close()
    assert dvr._unique_path(str(tmp_path), "Show", ".mp4").endswith("Show (2).mp4")


@pytest.mark.parametrize("name, expected", [
    ("{outside}/proof", None),              # an absolute path
    ("../../proof", "..-..-proof"),
    ("..\\..\\proof", "..-..-proof"),
    ("C:\\Windows\\proof", "C-Windows-proof"),
    ("..", "Recording"),                    # nothing usable left
    ("KVUE HD", "KVUE HD"),
])
def test_channel_name_cannot_leave_the_recordings_folder(dvr, monkeypatch, tmp_path, name, expected):
    # An IPTV playlist names its channels, and with no guide listing that name becomes the file's
    root, outside = tmp_path / "a" / "b" / "recordings", tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setattr(dvr, "SAVE_DIR", str(root))
    monkeypatch.setitem(dvr.channels, "1001", name.format(outside=outside.as_posix()))
    monkeypatch.setattr(dvr, "program_on_air", lambda *a: None)
    monkeypatch.setattr(dvr, "boxes_for", lambda ch: ["iptv:Provider"])
    for quiet in ("_save_active", "mqtt_poke", "ledger_add", "notify_jellyfin", "queue_comskip"):
        monkeypatch.setattr(dvr, quiet, lambda *a: None)
    written = []

    def write(*args):
        written.append(args[6])
        with open(args[6], "wb") as f:
            f.write(b"media")

    monkeypatch.setattr(dvr, "_record_to_file", write)
    dvr.record_channel("1001", 1, started_at="2026-12-21T12:00:00")
    assert len(written) == 1
    assert os.path.realpath(os.path.dirname(written[0])) == os.path.realpath(root / "Other")
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == list((root / "Other").iterdir())
    if expected:
        assert os.path.basename(written[0]).startswith(expected + "_2026-12-21_12-00.")


def test_lavfi_escape(dvr):
    # Two escaping levels: ':' and "'" get \ at the option level, then \ ' and ; get \ at the graph level
    assert dvr._lavfi_escape("pipe:0") == "pipe\\\\:0"
    assert dvr._lavfi_escape("SNL - Brunson; KATSEYE's") == "SNL - Brunson\\; KATSEYE\\\\\\'s"


class _DoneProc:
    def wait(self, timeout=None):
        return 0


def test_captions_cleanup(dvr, tmp_path):
    cap = dvr.CaptionCapture.__new__(dvr.CaptionCapture)
    cap.proc = _DoneProc()
    cap.path = str(tmp_path / "show.en.srt")
    with open(cap.path, "w", encoding="utf-8") as f:
        f.write('1\n00:00:01,969 --> 00:00:05,105\n<font face="Monospace">{\\an7}\\hover and over</font>\n\n')
    assert cap.finish() == cap.path
    assert open(cap.path, encoding="utf-8").read() == "1\n00:00:01,969 --> 00:00:05,105\nover and over\n\n"
    # A channel with no captions leaves an empty file, which isn't worth keeping
    with open(cap.path, "w", encoding="utf-8") as f:
        f.write("")
    assert cap.finish() is None and not os.path.exists(cap.path)
