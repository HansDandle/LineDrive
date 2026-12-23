"""
"Clip it": save the last 30 seconds (or 1 to 100, clips.seconds) of the antenna channel the TV is
showing. Optional, and off until it's turned on in Settings (clips.enabled).

While the TV is on an antenna channel, LineDrive tunes the HDHomeRun to the same channel and keeps
a rolling buffer of it: the broadcast copied as it airs (nothing converted, almost no CPU) into
2-second pieces, of which ffmpeg keeps only the newest. The buffer stays the same size however long
it runs (about 50-100 MB for 30-second clips at a broadcast's 8-19 Mbps, up to 300 MB for 100). A
clip copies the newest pieces out at once, then joins, trims and shrinks them to a 720p MP4 (5-10 MB
for 30 seconds) in <recordings>/Clips.

What the TV is showing comes from a Roku TV (clips.roku: its address; LineDrive asks it every few
seconds), or from whatever calls follow() (POST /api/clips/follow from Home Assistant). The buffer
holds a tuner: it gives way to recordings, and starts again once a tuner is free.
"""
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime

import requests

SEGMENT_SECONDS = 2
DEFAULT_SECONDS = 30
MIN_SECONDS, MAX_SECONDS = 1, 100
SPARE_SECONDS = 14  # kept beyond the clip's length, so its first pieces aren't deleted while they're copied
ROKU_PORT = 8060
ANTENNA_APP = 'tvinput.dtv'  # a Roku TV's antenna input
NUMBER = re.compile(r'<number>\s*([^<\s]+)\s*</number>')
ACTIVE_APP = re.compile(r'<app\b[^>]*>')
# Newer Roku TV firmware reports Live TV as a numbered app (id="779845") with
# ui-location="tvinput.dtv"; older firmware uses id="tvinput.dtv".
APP_ATTR = re.compile(r'\b(id|ui-location)="([^"]*)"')
RETRY_SECONDS = 30  # after the buffer dies, wait this long before starting it again
YIELD_SECONDS = 60  # after giving the tuner to a recording, don't take one again this soon


class ClipError(Exception):
    pass


def clip_seconds(value, default=DEFAULT_SECONDS):
    """A clip length as a whole number from 1 to 100; `default` when it isn't a number"""
    try:
        return max(MIN_SECONDS, min(MAX_SECONDS, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def keep_segments(seconds):
    """How many pieces the buffer keeps for clips of this length"""
    return -(-(seconds + SPARE_SECONDS) // SEGMENT_SECONDS)


def roku_channel(address, get=requests.get):
    """The antenna channel a Roku TV is showing ('7.1'), None when it's on anything else (an app,
    HDMI, off), or raises when the TV can't be reached."""
    base = f"http://{address}:{ROKU_PORT}" if ':' not in address else f"http://{address}"
    app = ACTIVE_APP.search(get(f"{base}/query/active-app", timeout=3).text or '')
    if not app or ANTENNA_APP not in (v for _, v in APP_ATTR.findall(app.group(0))):
        return None
    m = NUMBER.search(get(f"{base}/query/tv-active-channel", timeout=3).text or '')
    return m.group(1).replace('-', '.') if m else None


def segments(playlist):
    """The pieces an HLS playlist lists, oldest first: [(seconds, file name)]"""
    out, length = [], None
    try:
        with open(playlist, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    for line in lines:
        line = line.strip()
        if line.startswith('#EXTINF:'):
            try:
                length = float(line[8:].split(',')[0])
            except ValueError:
                length = SEGMENT_SECONDS
        elif line and not line.startswith('#'):
            out.append((length or SEGMENT_SECONDS, line))
            length = None
    return out


def newest(pieces, seconds):
    """The fewest newest pieces that add up to at least `seconds` (all of them if they don't)"""
    picked, total = [], 0.0
    for length, name in reversed(pieces):
        if total >= seconds:
            break
        picked.append(name)
        total += length
    return list(reversed(picked)), total


def clip_name(when, channel, name=''):
    label = re.sub(r'[\\/:*?"<>|]+', '', f"{channel} {name}".strip())
    return f"Clip {when.strftime('%Y-%m-%d %H-%M-%S')} - {label}.mp4"


class ClipBuffer:
    def __init__(self, root, clips_dir, popen=subprocess.Popen, clock=time.time, on_saved=None,
                 seconds=DEFAULT_SECONDS):
        """root: a folder for the rolling buffer, emptied now. clips_dir: where clips are saved.
        on_saved(last_clip): called when a clip is written, or fails. seconds: the longest clip the
        buffer has to hold."""
        self.root, self.clips_dir = root, clips_dir
        self.seconds = seconds
        self.popen, self.clock = popen, clock
        self.on_saved = on_saved or (lambda info: None)
        self.lock = threading.RLock()
        self.proc = None
        self.channel = self.box = None
        self.started = None
        self.wanted = None  # the channel the TV shows (None: nothing to buffer)
        self.yield_until = 0.0
        self.last_clip = None  # {'path', 'channel', 'at', 'seconds'} or {'error', 'at'}
        self.problem = None  # why the buffer isn't running although the TV is on a channel
        self.tail = []
        shutil.rmtree(root, ignore_errors=True)
        os.makedirs(root, exist_ok=True)

    @property
    def playlist(self):
        return os.path.join(self.root, 'index.m3u8')

    @staticmethod
    def command(ffmpeg, url, folder, seconds=DEFAULT_SECONDS):
        """Copy the broadcast as it airs (no conversion) into an HLS playlist of the newest pieces"""
        return [ffmpeg, '-hide_banner', '-loglevel', 'error', '-i', url,
                '-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy',
                '-f', 'hls', '-hls_time', str(SEGMENT_SECONDS), '-hls_list_size', str(keep_segments(seconds)),
                '-hls_flags', 'delete_segments', '-hls_delete_threshold', '2',
                '-hls_segment_filename', os.path.join(folder, 'seg%06d.ts'),
                os.path.join(folder, 'index.m3u8')]

    # --- buffering ------------------------------------------------------------

    def running(self):
        with self.lock:
            return self.proc is not None and self.proc.poll() is None

    def holding(self):
        """{(box, channel)} the buffer has tuned"""
        with self.lock:
            return {(self.box, self.channel)} if self.running() else set()

    def start(self, channel, box, url, ffmpeg):
        with self.lock:
            self.stop()
            shutil.rmtree(self.root, ignore_errors=True)
            os.makedirs(self.root, exist_ok=True)
            self.tail = []
            self.proc = self.popen(self.command(ffmpeg, url, self.root, self.seconds), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            threading.Thread(target=self._read_errors, args=(self.proc,), daemon=True).start()
            self.channel, self.box, self.started = str(channel), box, self.clock()
            self.problem = None

    def _read_errors(self, proc):
        for line in iter(proc.stderr.readline, b''):
            self.tail.append(line.decode(errors='ignore').strip())
            del self.tail[:-10]

    def stop(self):
        with self.lock:
            proc, self.proc = self.proc, None
            self.channel = self.box = self.started = None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def give_way(self, boxes=None):
        """Free the buffer's tuner for a recording. True if it was holding one there."""
        with self.lock:
            if not self.running() or (boxes and self.box not in boxes):
                return False
            self.yield_until = self.clock() + YIELD_SECONDS
            self.problem = 'Paused: a recording needed the tuner.'
        self.stop()
        return True

    def follow(self, channel):
        """What the TV is showing now: a channel number, or None for nothing to buffer"""
        with self.lock:
            self.wanted = str(channel) if channel else None

    def sync(self, tune):
        """Bring the buffer in line with what the TV shows. tune(channel) -> (box, url, ffmpeg) or
        raises ClipError (no free tuner, unknown channel)."""
        with self.lock:
            wanted = self.wanted
            if not wanted:
                self.problem = None
                if self.proc:
                    self.stop()
                return
            if self.running() and self.channel == wanted:
                return
            if self.proc and self.proc.poll() is not None and self.channel == wanted:
                # Died (signal gone, tuner taken by another app): stop for a bit, then try again
                self.problem = f"The buffer stopped: {self.tail[-1] if self.tail else 'ffmpeg exited'}"
                self.yield_until = self.clock() + RETRY_SECONDS
                self.stop()
            if self.clock() < self.yield_until:
                return
        if self.proc:
            self.stop()  # another channel, or it died: free its tuner before asking for one
        try:
            box, url, ffmpeg = tune(wanted)
        except ClipError as e:
            with self.lock:
                self.problem = str(e)
            return
        self.start(wanted, box, url, ffmpeg)

    # --- clips ----------------------------------------------------------------

    def clip(self, ffmpeg, video_args, seconds=DEFAULT_SECONDS, name='', wait=False):
        """Save the newest `seconds` of the buffer. The pieces are copied at once (ffmpeg deletes
        old ones as it goes); joining and shrinking them runs in the background unless wait.
        Returns the clip's path (written when done). Raises ClipError when there's nothing."""
        with self.lock:
            if not self.running():
                raise ClipError(self.problem or "Nothing to clip: the TV isn't on an antenna channel.")
            channel = self.channel
            pieces = segments(self.playlist)
            picked, _ = newest(pieces, seconds)
            if not picked:
                raise ClipError("The buffer is just starting; try again in a few seconds.")
            when = datetime.now()
            work = os.path.join(os.path.dirname(self.root), f"clip-{when.strftime('%Y%m%d%H%M%S%f')}")
            os.makedirs(work, exist_ok=True)
            copied = []
            for piece in picked:
                try:
                    shutil.copy2(os.path.join(self.root, piece), os.path.join(work, piece))
                    copied.append(piece)
                except OSError:
                    pass  # deleted just now: the clip starts a moment later
        if not copied:
            shutil.rmtree(work, ignore_errors=True)
            raise ClipError("Couldn't copy the buffer; try again.")
        total = sum(length for length, piece in pieces if piece in copied)
        os.makedirs(self.clips_dir, exist_ok=True)
        path = os.path.join(self.clips_dir, clip_name(when, channel, name))
        job = threading.Thread(target=self._make, daemon=True,
                               args=(ffmpeg, video_args, work, copied, path, channel, min(total, seconds), when,
                                     max(0.0, total - seconds)))
        job.start()
        if wait:
            job.join()
        return path

    def _make(self, ffmpeg, video_args, work, pieces, path, channel, seconds, when, skip=0.0):
        """skip: seconds to leave off the start, since whole pieces rarely add up to the clip's length"""
        # The pieces are one broadcast stream cut up, so they join byte for byte. ffmpeg's concat
        # would retime each piece and leave a few hundredths of a second between them.
        joined = os.path.join(work, 'joined.ts')
        cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y',
               '-i', joined, '-ss', f'{skip:.3f}', '-map', '0:v:0', '-map', '0:a:0?'] + list(video_args) + [
               '-c:a', 'aac', '-b:a', '128k', '-ac', '2', '-movflags', '+faststart', path]
        try:
            with open(joined, 'wb') as out:
                for piece in pieces:
                    with open(os.path.join(work, piece), 'rb') as f:
                        shutil.copyfileobj(f, out)
            done = self.popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            _, err = done.communicate(timeout=600)
            if done.returncode != 0:
                lines = (err or b'').decode(errors='ignore').strip().splitlines()
                raise ClipError(lines[-1] if lines else 'ffmpeg failed')
            self.last_clip = {'path': path, 'channel': channel, 'seconds': round(seconds), 'at': when.isoformat()}
            print(f"[Clips] Saved {os.path.basename(path)} ({round(seconds)} s)")
        except Exception as e:
            self.last_clip = {'error': str(e), 'at': when.isoformat()}
            print(f"[Clips] Clip failed: {e}")
            try:
                os.remove(path)
            except OSError:
                pass
        finally:
            shutil.rmtree(work, ignore_errors=True)
        try:
            self.on_saved(self.last_clip)
        except Exception as e:
            print(f"[Clips] {e}")

    def status(self):
        with self.lock:
            return {'wanted': self.wanted, 'buffering': self.channel if self.running() else None,
                    'box': self.box if self.running() else None,
                    'seconds': round(sum(l for l, _ in segments(self.playlist))) if self.running() else 0,
                    'problem': self.problem, 'last_clip': self.last_clip}

    def shutdown(self):
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
