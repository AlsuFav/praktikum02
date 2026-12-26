"""Each timer invocation advances up to two independently leased jobs."""
import logging
import secrets
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from . import paper
from . import yandex_io as io

NEVER = 2 ** 62
TTL = 13 * 60
PARALLEL = 2
LEASE = 320
FINAL = {"ready", "failed"}
PROBLEM = {
    "cut": "Не удалось получить видео, выделить звук или передать его в SpeechKit.",
    "listen": "Не удалось получить распознанную речь.",
    "write": "Не удалось подготовить и сохранить конспект.",
}


def output_key(ticket):
    return f"library/{ticket}.pdf"


def temporary(row):
    return "processing/" + row["ticket"] + "/"


def split(text, size=9000):
    text = text.strip()
    while len(text) > size:
        gap = text.rfind(" ", size // 2, size + 1)
        gap = size if gap < 0 else gap
        yield text[:gap]
        text = text[gap:].lstrip()
    if text:
        yield text


class LostLease(Exception):
    pass


class Run:
    def __init__(self, database, item):
        self.db = database
        self.item = item
        self.base = temporary(item)

    def store(self, **fields):
        v = self.item["version"]
        new = dict(self.item, **fields, version=v + 1)
        if not self.db.replace(new, v):
            raise LostLease
        self.item = new

    def conclude(self, error=""):
        self.store(phase="failed" if error else "ready", error=error,
                   finished=time.time(), operations=[], wake=int(time.time()) + 45)
        self.clean()

    def clean(self):
        try:
            io.wipe(self.base)
            self.store(wake=NEVER)
        except Exception as exc:
            # Even if this write fails the lease expires, enabling a later sweep.
            logging.warning("cleanup %s %s", self.item["ticket"], type(exc).__name__)

    def advance(self, phase, **fields):
        self.store(phase=phase, failures=0, wake=int(time.time()) + 2, **fields)

    def cut(self):
        with tempfile.TemporaryDirectory() as work:
            video = Path(work) / "input.mp4"
            io.fetch_mp4(self.item["link"], video)
            with video.open("rb") as stream:
                io.save(self.base + "input.mp4", stream, "video/mp4")
            audio = io.soundtracks(video)
            video.unlink()
            for n, track in enumerate(audio):
                if n < len(self.item["operations"]):
                    continue
                name = self.base + f"part-{n}.ogg"
                with track.open("rb") as stream:
                    io.save(name, stream, "audio/ogg")
                op = io.start_stt(name)
                self.store(operations=self.item["operations"] + [op])
        self.advance("listen", received=0)

    def listen(self):
        operations = self.item["operations"]
        for n in range(self.item["received"], len(operations)):
            text = io.poll_stt(operations[n])
            if text is None:
                self.advance("listen")
                return
            io.save(self.base + f"speech-{n}.txt", text.encode(), "text/plain; charset=utf-8")
            self.store(received=n + 1)
        text = " ".join(io.read(self.base + f"speech-{i}.txt").decode()
                        for i in range(len(operations))).strip()
        if not text:
            raise io.Rejection("В аудиодорожке не удалось различить речь.")
        io.save(self.base + "transcript.txt", text.encode(), "text/plain; charset=utf-8")
        self.advance("write", index=0, level=0, operations=[])

    def write(self):
        level = self.item["level"]
        source = self.base + ("transcript.txt" if not level else f"level-{level}.txt")
        text = io.read(source).decode()
        parts = list(split(text))
        if len(parts) > 1:
            start = self.item["index"]
            prefix = self.base + f"section-{level}-"
            for i in range(start, min(start + 2, len(parts))):
                paragraph = io.condense(parts[i], draft=True)
                io.save(prefix + str(i), paragraph.encode(), "text/plain; charset=utf-8")
                self.store(index=i + 1)
            if self.item["index"] < len(parts):
                self.advance("write")
                return
            merged = "\n\n".join(io.read(prefix + str(i)).decode() for i in range(len(parts)))
            if len(merged) >= len(text):
                raise io.Rejection("Не удалось сократить расшифровку по частям.")
            io.save(self.base + f"level-{level+1}.txt", merged.encode(), "text/plain; charset=utf-8")
            self.advance("write", index=0, level=level+1)
            return
        note = io.condense(text)
        if time.time() >= self.item["created"] + TTL:
            raise io.Rejection("Превышено время подготовки конспекта.")
        io.save(output_key(self.item["ticket"]), paper.compose(self.item, note), "application/pdf")
        self.conclude()

    def handle(self):
        now = time.time()
        row = self.item
        if row["wake"] > now:
            return
        phase = "cut" if row["phase"] == "new" else row["phase"]
        # The nonce prevents two concurrent claimers from writing identical payloads.
        self.store(phase=phase, lease=secrets.token_hex(8),
                   wake=min(int(now + LEASE), int(row["created"] + TTL)) if phase not in FINAL
                   else int(now + 90))
        if phase in FINAL:
            self.clean()
            return
        if now >= row["created"] + TTL:
            self.conclude("Время обработки истекло. Попробуйте загрузить лекцию ещё раз.")
            return
        try:
            {"cut": self.cut, "listen": self.listen, "write": self.write}[phase]()
        except LostLease:
            raise
        except io.Rejection as exc:
            self.conclude(str(exc))
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logging.warning("job=%s step=%s error=%s status=%s", row["ticket"], phase, type(exc).__name__, status)
            transient = isinstance(exc, (requests.ConnectionError, requests.Timeout, subprocess.TimeoutExpired))
            if (transient or status in (408, 429, 500, 502, 503, 504)) and row["failures"] < 2:
                self.store(failures=row["failures"] + 1, wake=int(time.time()) + 15)
            else:
                self.conclude(PROBLEM[phase])


def tick(db):
    now = time.time()
    ready = db.available(now)
    # Expired jobs must reach a terminal state even if other jobs are waiting.
    expired = [r for r in ready if r["phase"] not in FINAL and now >= r["created"] + TTL]
    current = [r for r in ready if r not in expired][:PARALLEL]

    def attempt(row):
        try:
            Run(db, row).handle()
        except LostLease:
            pass
        except Exception as exc:
            logging.error("deferred=%s error=%s", row["ticket"], type(exc).__name__)

    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        list(pool.map(attempt, expired + current))
    return len(current) + len(expired)
