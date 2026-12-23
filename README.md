<p align="center">
  <img src="LineDrive Logo.jpg" alt="LineDrive" width="180">
</p>

<h1 align="center">LineDrive</h1>

<p align="center">A self-hosted DVR for HDHomeRun tuners: a real program guide, one-tap and series recording,<br>
plain-English questions ("when's the next basketball game?"), and recordings your media server understands.</p>

<p align="center">
  <a href="https://github.com/HansDandle/LineDrive/actions/workflows/tests.yml"><img src="https://github.com/HansDandle/LineDrive/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="https://github.com/HansDandle/LineDrive/pkgs/container/linedrive"><img src="https://img.shields.io/badge/docker-ghcr.io%2Fhansdandle%2Flinedrive-blue" alt="Docker image"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT"></a>
</p>

![Home page](docs/screenshots/home.png)

## What it does

- **Program guide.** A week of over-the-air listings for your US ZIP or Canadian postal code, laid out channel by time, with a now-line, search, and a details panel for each show. Works on phones and has a **TV mode for Fire TV / Silk** (D-pad navigation, rewind/fast-forward to page through time).
- **Record anything, three ways.** Tap a show in the guide, type a channel and length, or just ask.
- **Ask LineDrive.** Questions and commands in plain English, answered from the guide, offline, no AI service:
  - "when's the next basketball game?" · "what's on NBC at 9?" · "is Jeopardy on tomorrow?" · "movies this weekend"
  - "record the next Longhorns game" · "record SNL every Saturday" · "record Jeopardy, new episodes only"
  - "record Abbott Elementary when it comes back" (it watches the guide and starts recording when the new season shows up)
- **Series that don't waste tuners.** "New episodes only" follows each first-run episode wherever it airs (preemptions, sister stations), skips reruns, and skips episodes you already have.
- **Recordings your media server understands.** `TV/<Show>/Season 52/Show - S52E01 - Episode Title.mp4` (or air-date names), `Movies/<Title (Year)>/`, plus a `.nfo` with the plot and air date and a `.srt` of the broadcast's closed captions (either can be turned off in Settings). Jellyfin, Emby, Kodi and Plex pick them up with proper titles and subtitles.
- **IPTV too (optional).** Add an M3U playlist and its channels join the guide, recordings and live TV, with the playlist's XMLTV guide. Your provider's stream limit counts as its tuners.
- **Live TV in the guide.** Watch anything that's on now in a player beside the guide, with picture-in-picture and full screen, or hand the stream to VLC.
- **Ad breaks marked or cut (optional).** Comskip finds the commercials. LineDrive either adds them as chapters, so Jellyfin (with its Chapter Segments plugin) and Kodi can skip them, or cuts them out for Plex and everything else, keeping the uncut original for a week in case a cut was wrong.
- **Tuner-aware.** Warns when you schedule more recordings at once than you have tuners, and badges the one that won't get a tuner until you sort it out. When the same episode airs again with a tuner free (a late-night repeat, a sister station), it offers **Record that one instead**. Refuses to "record" when every tuner is busy (and tells you who has them), reports failed recordings, and has a **kill switch** for streams other apps leave open (hello, Jellyfin live TV).
- **Integrations (all optional):**
  - **Jellyfin:** new recordings appear seconds after they finish.
  - **Jellyseerr:** "download Dune" or "get season 2 of The Bear" sends a request to Radarr/Sonarr.
  - **Sonarr:** an episode LineDrive recorded is unmonitored in Sonarr, so it isn't downloaded too.
  - **Home Assistant:** a LineDrive device with status, next recording, tuners free and last failure sensors, plus Stop and Free tuner buttons, via MQTT auto-discovery.
  - **"Clip it"** (off unless you turn it on): save the last 30 seconds, or 1 to 100, of the antenna channel the TV is on.

| Guide | Fire TV mode | Ask LineDrive | Phone |
|---|---|---|---|
| ![Guide](docs/screenshots/guide.png) | ![Fire TV](docs/screenshots/guide-tv.png) | ![Ask](docs/screenshots/ask.png) | ![Phone](docs/screenshots/phone.png) |

## Compatibility

- **Any number of tuners.** LineDrive reads the tuner count from the device: DUO, QUATRO, FLEX 4K, SCRIBE and so on. Each recording takes whichever tuner is free.
- **Several HDHomeRuns** are pooled: list each one's address (Settings finds them) and their tuners work as one set. Each recording goes to a box that has the channel and a free tuner, and moves to the next box if another app took the last one first.
- **ATSC 1.0 channels** are what it's tested on. On ATSC 3.0 (NextGen TV) tuners such as the FLEX 4K, DRM-protected 3.0 stations can't be recorded by any third-party app, and unencrypted 3.0 stations are untested (their AC-4 audio may not decode in FFmpeg). The ATSC 1.0 simulcasts of the same stations work normally.

## Quick start (Docker)

```yaml
# docker-compose.yml
services:
  linedrive:
    image: ghcr.io/hansdandle/linedrive:latest
    container_name: linedrive
    environment:
      - TZ=America/New_York        # your time zone
    volumes:
      - ./config:/config
      - ./recordings:/recordings
    ports:
      - "5050:5050"
    restart: unless-stopped
```

```sh
docker compose up -d
```

Open `http://<your-server>:5050`. The first visit takes you to **Settings**: pick your HDHomeRun (it's found automatically on most networks), enter your ZIP or postal code, and you're done.

Images are built for **amd64 and arm64** (Raspberry Pi 4/5, most NASes).

> **Auto-discovery in Docker:** on Linux, add `network_mode: host` (and drop `ports:`) so the setup page can broadcast for tuners. Otherwise just type the tuner's IP; it's in the HDHomeRun app or your router's device list.

## Quick start (without Docker)

Needs Python 3.10+ and [FFmpeg](https://ffmpeg.org/download.html) on your PATH. Works on Windows, macOS and Linux.

```sh
git clone https://github.com/HansDandle/LineDrive.git
cd LineDrive
pip install -r requirements.txt
python dvr_web.py
```

Then open `http://localhost:5050` and follow the setup page.

## How it works

**The guide** comes from two free sources. Gracenote's over-the-air listings for your US ZIP or Canadian postal code (the same data behind TV-listing sites) cover a week; near the border they include stations from both countries. If your antenna reaches a city your lineup doesn't include, enter that city's code as well (`L2E 6S4, 14201`); **Test** in Settings lists any of your channels that still have no listings. SiliconDust's own guide for your tuner, the one the HDHomeRun app uses, covers about a day ahead and adds series IDs, original air dates (better rerun detection), artwork, and channels Gracenote doesn't list. **Outside the US and Canada**, leave the ZIP code empty and the guide comes from SiliconDust alone, or give an **XMLTV guide** (a URL or a file, such as a UK Freeview guide from an XMLTV provider) for a full week: its channels are matched to yours by number or name, and **Test** shows which matched (map the rest with `epg.xmltv_channels`). Channels your antenna doesn't get aren't shown; if it picks up a neighboring city, mark those stations "out of market" in Settings and LineDrive prefers local ones. Channels you don't want (too weak, shopping, duplicates) can be hidden: tick **Hide** next to the station in **Settings → Stations**, or open the station (▸) to hide single subchannels like 7.2 while keeping 7.1 (or use **Hide channel** in any show's details). After **Check signal**, Settings offers to hide the weak ones.

**XMLTV.** The guide is also served as XMLTV at `http://<your-server>:5050/guide.xml`, so Jellyfin, Plex, Channels and other apps can use the same merged listings. Channel ids are the tuner's channel numbers (`4.1`).

**Recording** pulls the tuner's HTTP stream and encodes it to H.264 MP4 with FFmpeg (CPU encode). **Settings → Recording quality** trades size for quality: Best, Standard (about 2.5 GB an hour of full-HD TV), Smaller, 720p (about 0.9 GB an hour and much lighter on the CPU, a good pick for a Raspberry Pi or several recordings at once), or Original (the untouched broadcast as `.ts`). Each recording is named from the listing on air when it starts, and it's a fragmented MP4, so a recording cut off by a crash or power cut still plays up to that point.

**Restarts don't lose recordings.** If LineDrive restarts partway through a show (an update, a reboot, a settings change), it picks the recording back up and records the rest as `<name> (2).mp4`. It also starts anything it missed while it was off, if the show is still on.

**Signal strength.** LineDrive checks every channel's signal on a spare tuner (weekly, or from **Settings → Check signal**) and while you watch or record. The guide shows bars next to each channel and warns before you record a weak one.

**Series** come in two flavors:

| | Time-slot series | New episodes only |
|---|---|---|
| Records | every airing in that slot ("Saturdays 10:29 PM on 36.1") | each new episode, wherever and whenever it's listed |
| Reruns | recorded, unless you flip its **New only** switch | skipped |
| Episodes you already have | skipped | skipped |
| Good for | news, live shows, anything with a fixed slot | syndicated and network shows that move around |

"Already have it" is checked against your recordings folder by season/episode number or episode title, so a wrong "new" flag in the guide won't cost you a tuner.

**Keep or delete.** Each series in **Upcoming** has a menu for what to keep: everything (the default), the newest 1, 3, 5 or 10 episodes, delete after a week, two weeks or 30 days, or, with Jellyfin connected, delete once watched (right away, after 2 days or after a week). LineDrive only ever removes recordings it made for that series: it keeps a list of them, so downloads and your own files in the same folders are never touched. Removed recordings (with their `.srt` and `.nfo`) go to a `.deleted` folder in your recordings for 7 days before they're gone for good; move one back to restore it. Short on space? Change **Keep deleted recordings** in Settings (`recording.recycle_days`), or set it to 0 to delete them right away. An episode a rule removed still counts as one you have, so a rerun doesn't record it again. Cancelling a series keeps everything it recorded.

**Watch live.** Open anything that's on now in the guide and choose **Watch here**: a player docks in the corner and stays while you browse, with picture-in-picture and full screen. Browsers can't play the broadcast as it comes from the tuner, so LineDrive converts it to 720p as it airs (about one CPU core per viewer, or the graphics card chosen for recordings); it starts in about 10 seconds. Each viewer holds a tuner, so closing the player or the page frees it, a scheduled recording takes the tuner back when none is free (the player says so), and at most two people can watch at once (`live.max_viewers`). Or choose **Watch in VLC**: phones and tablets open it in the VLC app, and on a computer you get a small playlist file to open with VLC. That picture comes straight from the tuner, unconverted, and closing VLC frees the tuner.

**Reliability details:** a recording of a live game, or of anything after one on the same channel, gets 30 extra minutes, because games run long and push everything after them back (`recording.sports_overrun_minutes`); a recording starts even if LineDrive was briefly late (within 5 minutes), two copies of LineDrive can't both run the same schedule, clashing file names get ` (2)` instead of overwriting, and a recording that can't get a tuner shows up on the status card (and in Home Assistant) instead of failing silently.

## Settings

Everything is on the **Settings** page (gear icon). It writes `config.json` in the config folder; [`config_template.json`](config_template.json) documents every option.

| Setting | Notes |
|---|---|
| HDHomeRun | Found automatically, or type its IP. With several, click each one or list their addresses separated by commas. |
| ZIP or postal code | US ZIP or Canadian postal code: a week of Gracenote listings. Several, comma-separated, for an antenna that reaches another market. Leave empty elsewhere (SiliconDust's guide, about a day ahead). |
| Recording quality | Best / Standard / Smaller / 720p / Original. |
| Encode with | CPU (default), NVIDIA, Intel Quick Sync or VAAPI. See [Graphics card encoding](#graphics-card-encoding). |
| Time zone | Leave on "this computer's". In Docker, set `TZ`. |
| Recordings folder | `/recordings` in Docker. |
| Stations | Tick **Out of market** for another city's stations your antenna also receives, **Hide** to leave a station out of the guide. Saved as you tick. |
| Clip it | Off by default. Saves the last 1 to 100 seconds of live TV when you ask. See ["Clip it"](#clip-it). |
| Jellyfin | URL + API key (Dashboard → API Keys). Set *Recordings folder as Jellyfin sees it* to the path the recordings are mounted at inside Jellyfin. |
| Jellyseerr | URL + API key (Settings → General). |
| Sonarr | URL + API key (Settings → General). After an episode records, LineDrive unmonitors it in Sonarr. Only that episode's monitored flag changes; Sonarr doesn't need to see the recordings folder. Movies and sports are skipped. |
| Home Assistant | Your MQTT broker. The LineDrive device appears on its own. |

### IPTV

**Settings → Integrations → IPTV** takes one or more M3U playlists. Each playlist's channels join the guide, and record and play like antenna channels.

- **At once:** how many channels the provider lets you stream together. LineDrive treats each stream as a tuner, so clash warnings and "all tuners busy" work for IPTV channels too, and an IPTV stream is never counted as an antenna tuner (or the other way round).
- **Guide:** the playlist's own XMLTV link (`url-tvg`), or the address you give, matched to channels by `tvg-id`.
- **Channel numbers:** the playlist's `tvg-chno` where it has one that's free, otherwise 1001, 1002 and so on (2001… for a second playlist).
- **Big playlists:** to keep only some groups, add `"groups": ["News", "Sports"]` to that playlist in `config.json`, or hide channels in **Settings → Stations**.

### Graphics card encoding

Recordings are converted to H.264 on the CPU unless you pick a graphics card under **Settings → Recordings → Encode with**. A card takes that load off the CPU, which matters when several shows record at once on a small PC. Press **Test** to see which encoders work on your machine. If the one you picked doesn't, recordings use the CPU and the home page says why. If a card fails partway through a recording, LineDrive records the rest on the CPU (as a `(part 2)` file if some was already saved) and stops using the card until it passes **Test** again.

In Docker the card has to be passed into the container:

```yaml
services:
  linedrive:
    # Intel (Quick Sync or VAAPI) or AMD (VAAPI), Linux hosts:
    devices:
      - /dev/dri:/dev/dri
    # NVIDIA: install the NVIDIA Container Toolkit on the host, then:
    # deploy:
    #   resources:
    #     reservations:
    #       devices:
    #         - driver: nvidia
    #           count: 1
    #           capabilities: [gpu, video]
```

The image includes the Intel and AMD drivers (Intel's on x86 only). For a card other than the first, set `recording.vaapi_device` (e.g. `/dev/dri/renderD129`). Docker Desktop on Windows and macOS can't pass an Intel or AMD card through, so use the CPU there (NVIDIA works on Windows with WSL 2 GPU support). File sizes come out close to the quality setting's, not exactly.

Graphics-card encoding is new and has only been tried on one Intel machine so far, where Quick Sync passed **Test** but sometimes failed on a live broadcast (the CPU fallback above is the result). If you try it, please open an issue with your card, your OS and what **Test** said.

### Jellyfin / Plex

Point a **TV Shows** library at `<recordings>/TV` and a **Movies** library at `<recordings>/Movies`. Jellyfin, Emby and Kodi read the `.nfo` files; Plex matches by the file names.

Docker on Windows or macOS doesn't pass file-change events into containers, so Jellyfin won't notice new files on its own there. Give LineDrive a Jellyfin API key and it asks Jellyfin to rescan as each recording finishes.

### Home Assistant

With MQTT set up, LineDrive shows up as a device:

| Entity | |
|---|---|
| `sensor.linedrive_status` | Recording / Idle (attributes: current show, tuners, what's being watched for…) |
| `binary_sensor.linedrive_recording` | on while recording |
| `sensor.linedrive_now_recording`, `sensor.linedrive_next_recording`, `sensor.linedrive_next_recording_time` | |
| `sensor.linedrive_tuners_free` | |
| `sensor.linedrive_last_failure` | handy as a notification trigger |
| `button.linedrive_stop_recording`, `button.linedrive_free_tuner_N` | |
| `button.linedrive_clip`, `sensor.linedrive_clip_buffer`, `sensor.linedrive_last_clip` | only with "Clip it" turned on (below) |

### "Clip it"

**Optional, and off by default.** Until you turn it on, nothing is buffered or saved, no tuner is used, and Home Assistant doesn't show its button or sensors.

Turn it on under **Settings → Clip it**. Then say "clip it" (or press the button in Home Assistant), and the last 30 seconds of the antenna channel your TV is showing are saved as a 720p MP4 (5-10 MB) in `<recordings>/Clips`. **Clip length** can be any whole number of seconds from 1 to 100. Clips stay until you delete them.

While the TV is on an antenna channel, LineDrive tunes the HDHomeRun to the same channel and keeps a rolling buffer a little longer than your clips, copied as it airs (no conversion, almost no CPU). Its size on disk stays the same however long it runs: about 50-100 MB for 30-second clips, up to about 300 MB for 100. It is rewritten the whole time, though (4-9 GB an hour), which is worth knowing if the config folder is on an SD card. It holds one tuner while the TV is on antenna: a recording that needs it takes it back, and the buffer starts again once a tuner is free. The clip can be a second or two off from the TV's picture.

- **Roku TV:** enter the TV's IP address in Settings and press **Test**. LineDrive asks it for the channel every 5 seconds.
- **Other TVs:** leave the address empty and have Home Assistant tell LineDrive the channel: `POST /api/clips/follow` with `{"channel": "7.1"}`, or `{"channel": null}` when the TV is off or on something else.

A voice command in Home Assistant:

```yaml
- alias: Voice - clip it
  triggers:
    - trigger: conversation
      command: ["clip it", "clip that", "save that clip"]
  actions:
    - action: button.press
      target: {entity_id: button.linedrive_clip}
    - set_conversation_response: Clipped.
```

Without MQTT: `POST /api/clips` (optional body `{"seconds": 20}`, for one clip of another length, up to about 14 seconds over your setting); `GET /api/clips/status` shows what's buffered and the last clip.

## Troubleshooting

- **"All tuners are in use."** Another app (Jellyfin/Plex live TV, the HDHomeRun app, Channels) has them, or someone is watching live TV in LineDrive (a recording takes that tuner back on its own). The status card shows what's on each tuner; **Free up** releases one another app left open. In Jellyfin, setting the tuner's simultaneous-stream limit to 1 keeps a tuner free for LineDrive.
- **Guide is empty.** Check the ZIP or postal code with **Test** in Settings. Outside the US and Canada, leave it empty.
- **Times are off by an hour or more.** In Docker, set `TZ`. Otherwise leave Time zone on "this computer's".
- **Can't reach `http://<this PC's IP>:5050` from the same Windows PC** (other devices work): that's Docker Desktop with WSL "mirrored" networking. Use `http://localhost:5050` on that PC, or add `hostAddressLoopback=true` under `[experimental]` in `%UserProfile%\.wslconfig`.
- **Recordings have blocky glitches.** That's reception: the damage is in the broadcast LineDrive received. The guide's signal bars show which channels are weak; **Check now** in a show's details re-measures one.

## Support

LineDrive is free and always will be. If it saves you a DVR subscription and you'd like to say thanks, there's a tip jar at [ko-fi.com/hansdandle](https://ko-fi.com/hansdandle). Bug reports and feature ideas help just as much.

## Security

LineDrive has no login. Run it on your home network only. Don't port-forward it to the internet; use a VPN (Tailscale, WireGuard) if you want remote access.

## Development

```sh
pip install -r requirements.txt pytest
pytest
```

The tests use a fixed week of real listings (`tests/fixtures/guide_sample.json`) and don't need a tuner. See [CONTRIBUTING.md](CONTRIBUTING.md), and [ROADMAP.md](ROADMAP.md) for what's planned.

| File | What it is |
|---|---|
| `dvr_web.py` | web app, scheduler, recorder |
| `ask_engine.py` | offline question answering over the guide |
| `epg_zap2it.py` | guide download and parsing |
| `hdhomerun_control.py` | tuner discovery and the control protocol (kill switch) |
| `media_requests.py` | Jellyseerr requests |
| `sonarr.py` | Sonarr handoff (unmonitor recorded episodes) |
| `comskip.py`, `comskip.ini` | commercial marking (chapters + .edl) |
| `encoders.py` | CPU and graphics card video encoders, with tests and fallback |
| `tuners.py` | several HDHomeRun boxes as one pool of tuners |
| `live.py` | live TV for the guide's player (HLS) |
| `clips.py` | "clip it": rolling buffer of the TV's channel, and clips from it |
| `epg_xmltv.py` | XMLTV guide import |
| `iptv.py` | IPTV M3U playlists |
| `mqtt_bridge.py` | Home Assistant integration |

## Legal

LineDrive records free over-the-air broadcasts you're entitled to receive, for personal time-shifting. You're responsible for how you use it; see [LEGAL.md](LEGAL.md).

LineDrive is an independent project, not affiliated with or endorsed by SiliconDust. **HDHomeRun** is a trademark of SiliconDust USA Inc. Guide data is © Gracenote. See [TRADEMARK_NOTICE.md](TRADEMARK_NOTICE.md).

MIT licensed.
