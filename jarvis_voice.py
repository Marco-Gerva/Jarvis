import atexit
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REFERENCE = BASE_DIR / "jarvis_voice_ref.wav"
CACHE_DIR = BASE_DIR / "voice_cache"
WORKER_LOG = BASE_DIR / "voice_worker.log"
FALLBACK_VOICE = "Luca"
FALLBACK_RATE = "155"
LEAD_SILENCE = 0.35
TAIL_SILENCE = 0.25
LEAD_CHECK = 0.2
LEAD_THRESHOLD = 150
MAX_CHUNK = 200
MIN_CHUNK = 25
PROTOCOL_PREFIX = "@@"


def cache_name(text: str) -> str:
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:12] + ".wav"


def clean_text(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[`*_#>|~]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def chunk_text(text: str):
    text = clean_text(text)
    if not text:
        return []
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    pieces = []
    for sentence in sentences:
        while len(sentence) > MAX_CHUNK:
            cut = sentence.rfind(",", 0, MAX_CHUNK)
            if cut < MIN_CHUNK:
                cut = sentence.rfind(" ", 0, MAX_CHUNK)
            if cut < MIN_CHUNK:
                cut = MAX_CHUNK
            pieces.append(sentence[:cut + 1].strip())
            sentence = sentence[cut + 1:].strip()
        if sentence:
            pieces.append(sentence)
    chunks = []
    for piece in pieces:
        if chunks and len(chunks[-1]) < MIN_CHUNK:
            chunks[-1] = chunks[-1] + " " + piece
        else:
            chunks.append(piece)
    if len(chunks) > 1 and len(chunks[-1]) < MIN_CHUNK:
        chunks[-2] = chunks[-2] + " " + chunks[-1]
        chunks.pop()
    return chunks


def pad_wav(path) -> bool:
    path = Path(path)
    try:
        with wave.open(str(path), "rb") as r:
            params = r.getparams()
            if params.sampwidth != 2:
                return False
            frame_size = params.nchannels * 2
            head = r.readframes(int(params.framerate * LEAD_CHECK))
            samples = array("h")
            samples.frombytes(head[: len(head) - (len(head) % 2)])
            if sys.byteorder == "big":
                samples.byteswap()
            if samples and max(abs(x) for x in samples) < LEAD_THRESHOLD:
                return False
            r.rewind()
            frames = r.readframes(params.nframes)
        lead = b"\x00" * (int(params.framerate * LEAD_SILENCE) * frame_size)
        tail = b"\x00" * (int(params.framerate * TAIL_SILENCE) * frame_size)
        tmp = path.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as w:
            w.setparams(params)
            w.writeframes(lead + frames + tail)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def pad_existing_cache() -> int:
    if not CACHE_DIR.exists():
        return 0
    return sum(1 for f in CACHE_DIR.glob("*.wav") if pad_wav(f))


def _write_silence(path: Path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 2400)


def run_worker():
    protocol = sys.stdout
    sys.stdout = sys.stderr
    CACHE_DIR.mkdir(exist_ok=True)

    tts = None
    if os.environ.get("JARVIS_VOICE_FAKE") != "1":
        import torch
        from TTS.api import TTS

        if torch.cuda.is_available():
            device = "cuda"
        elif torch.backends.mps.is_available():
            device = "mps"
        else:
            device = "cpu"
        try:
            tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
        except Exception:
            tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")

    protocol.write(PROTOCOL_PREFIX + json.dumps({"ready": True}) + "\n")
    protocol.flush()

    jobs = queue.Queue()

    def read_stdin():
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("cancel"):
                while True:
                    try:
                        jobs.get_nowait()
                    except queue.Empty:
                        break
                continue
            jobs.put(msg)
        jobs.put(None)

    threading.Thread(target=read_stdin, daemon=True).start()

    fake_delay = float(os.environ.get("JARVIS_VOICE_FAKE_DELAY", "0") or 0)

    while True:
        job = jobs.get()
        if job is None:
            break
        out = CACHE_DIR / cache_name(job["text"])
        reply = {"id": job["id"]}
        try:
            if not out.exists():
                if tts is None:
                    if fake_delay:
                        time.sleep(fake_delay)
                    _write_silence(out)
                else:
                    tts.tts_to_file(
                        text=job["text"],
                        speaker_wav=str(REFERENCE),
                        language="it",
                        file_path=str(out),
                    )
                    pad_wav(out)
            reply["path"] = str(out)
        except Exception as e:
            reply["error"] = str(e)
        protocol.write(PROTOCOL_PREFIX + json.dumps(reply) + "\n")
        protocol.flush()


class _Slot:
    def __init__(self):
        self.event = threading.Event()
        self.path = None


class JarvisVoice:
    def __init__(self):
        self._proc = None
        self._ready = threading.Event()
        self._start_lock = threading.Lock()
        self._id_lock = threading.Lock()
        self._next_id = 0
        self._pending = {}
        self._play_queue = queue.Queue()
        self._generation = 0
        self._current_player = None
        self._player_thread = threading.Thread(target=self._play_loop, daemon=True)
        self._player_thread.start()
        atexit.register(self.shutdown)

    def start(self):
        with self._start_lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            if not REFERENCE.exists():
                return
            pad_existing_cache()
            env = dict(os.environ)
            env["COQUI_TOS_AGREED"] = "1"
            try:
                log = open(WORKER_LOG, "ab")
                self._proc = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--worker"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    text=True,
                    bufsize=1,
                    env=env,
                )
            except Exception:
                self._proc = None
                return
            self._ready.clear()
            threading.Thread(target=self._read_loop, args=(self._proc,), daemon=True).start()

    def _read_loop(self, proc):
        try:
            for line in proc.stdout:
                if not line.startswith(PROTOCOL_PREFIX):
                    continue
                try:
                    msg = json.loads(line[len(PROTOCOL_PREFIX):])
                except ValueError:
                    continue
                if msg.get("ready"):
                    self._ready.set()
                    continue
                with self._id_lock:
                    slot = self._pending.pop(msg.get("id"), None)
                if slot is not None:
                    slot.path = msg.get("path")
                    slot.event.set()
        finally:
            self._ready.clear()
            with self._id_lock:
                stale = list(self._pending.values())
                self._pending.clear()
            for slot in stale:
                slot.event.set()

    def is_ready(self) -> bool:
        return self._ready.is_set()

    def _submit(self, text: str) -> _Slot:
        slot = _Slot()
        cached = CACHE_DIR / cache_name(text)
        if cached.exists():
            slot.path = str(cached)
            slot.event.set()
            return slot
        if not self._ready.is_set() or self._proc is None or self._proc.poll() is not None:
            slot.event.set()
            return slot
        with self._id_lock:
            job_id = self._next_id
            self._next_id += 1
            self._pending[job_id] = slot
        try:
            self._proc.stdin.write(json.dumps({"id": job_id, "text": text}) + "\n")
            self._proc.stdin.flush()
        except Exception:
            with self._id_lock:
                self._pending.pop(job_id, None)
            slot.event.set()
        return slot

    def speak(self, text: str, on_finish=None, block: bool = False):
        if self._proc is None:
            self.start()
        chunks = chunk_text(text)
        done = threading.Event()

        def finish():
            try:
                if on_finish:
                    on_finish()
            finally:
                done.set()

        if not chunks:
            finish()
            return
        whole = clean_text(text)
        if (CACHE_DIR / cache_name(whole)).exists():
            chunks = [whole]
        items = [(chunk, self._submit(chunk)) for chunk in chunks]
        self._play_queue.put((self._generation, items, finish))
        if block:
            done.wait()

    def stop(self):
        self._generation += 1
        with self._id_lock:
            stale = list(self._pending.values())
            self._pending.clear()
        for slot in stale:
            slot.event.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(json.dumps({"cancel": True}) + "\n")
                proc.stdin.flush()
            except Exception:
                pass
        player = self._current_player
        if player is not None:
            try:
                player.terminate()
            except Exception:
                pass

    def _play_loop(self):
        while True:
            generation, items, finish = self._play_queue.get()
            try:
                for chunk, slot in items:
                    if generation != self._generation:
                        break
                    slot.event.wait(timeout=180)
                    if generation != self._generation:
                        break
                    if slot.path and Path(slot.path).exists():
                        self._play_file(slot.path)
                    else:
                        self._say(chunk)
            except Exception:
                pass
            finally:
                try:
                    finish()
                except Exception:
                    pass

    def _play_file(self, path: str):
        try:
            self._current_player = subprocess.Popen(
                ["afplay", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self._current_player.wait()
        except Exception:
            pass
        finally:
            self._current_player = None

    def _say(self, text: str):
        try:
            self._current_player = subprocess.Popen(
                ["say", "-v", FALLBACK_VOICE, "-r", FALLBACK_RATE, text],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._current_player.wait()
        except Exception:
            pass
        finally:
            self._current_player = None

    def shutdown(self):
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass


_voice = None
_voice_lock = threading.Lock()


def get_voice() -> JarvisVoice:
    global _voice
    with _voice_lock:
        if _voice is None:
            _voice = JarvisVoice()
        return _voice


if __name__ == "__main__":
    if "--worker" in sys.argv:
        run_worker()
    elif "--pad-cache" in sys.argv:
        print(f"File sistemati: {pad_existing_cache()}")
    else:
        voice = get_voice()
        voice.start()
        text = " ".join(sys.argv[1:]) or "Sistemi operativi. Sono a tua disposizione."
        voice.speak(text, block=True)