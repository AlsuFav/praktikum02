import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.error import HTTPError

import imageio_ffmpeg
import requests
from pypdf import PdfReader
from werkzeug.test import Client

from src import pipeline, web, yandex_io as remote, paper
from src.queue_db import entry
from tools import control, image

SHARE = "https://disk.360.yandex.ru/i/Example01"


class LocalQueue:
    def __init__(self):
        self.rows = {}
        self.lock = threading.Lock()

    def replace(self, row, expected=None):
        with self.lock:
            if self.rows.get(row["ticket"], {}).get("version") != expected:
                return False
            self.rows[row["ticket"]] = row.copy()
            return True

    def one(self, key):
        return self.rows.get(key)

    def history(self):
        return sorted(self.rows.values(), key=lambda r: r["ticket"], reverse=True)

    def available(self, now):
        return [r.copy() for r in sorted(self.rows.values(), key=lambda r: (r["wake"], r["ticket"]))
                if r["wake"] <= now]


def sample(path):
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=128x72:d=3", "-f", "lavfi", "-i", "sine=duration=3",
                    "-c:v", "mpeg4", "-c:a", "aac", "-ac", "2", str(path)], timeout=25, check=True)


class Scenario(unittest.TestCase):
    def setUp(self):
        self.db = LocalQueue()
        self.saved = {}
        self.web = Client(web.application)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(web, "inbox", return_value=self.db))
        stack.enter_context(patch.multiple(remote, save=self.put, read=self.saved.__getitem__, wipe=self.wipe))

    def put(self, name, data, mime):
        self.saved[name] = data if isinstance(data, bytes) else data.read()

    def wipe(self, prefix):
        for k in list(self.saved):
            if k.startswith(prefix):
                self.saved.pop(k, None)

    def submit(self, n=1, link=SHARE):
        title = f"ВвОТ: Лекция № {n}"
        result = self.web.post("/lectures", data={"link": link, "title": title})
        self.assertEqual(result.status_code, 303)
        self.assertTrue(result.location.startswith("/lectures#"))
        return result.location.split("#")[1]

    def show(self):
        response = self.web.get("/lectures")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def pulse(self):
        for r in self.db.rows.values():
            if r["wake"] != pipeline.NEVER:
                r["wake"] = 0
        self.assertEqual(self.web.post("/internal/tick").status_code, 204)

    def test_form_and_required_fields(self):
        self.assertIn("Создать конспект", self.web.get("/").get_data(as_text=True))
        self.assertIn("Добавить первую запись", self.show())
        for title, link in [("", SHARE), ("А", "  "), (" ", "")]:
            res = self.web.post("/lectures", data={"title":title, "link":link})
            self.assertEqual(res.status_code, 400)
            self.assertIn("Заполните", res.get_data(as_text=True))
        self.assertFalse(self.db.rows)

    def test_creation_is_async(self):
        with patch.object(remote, "fetch_mp4") as get:
            t = self.submit()
            get.assert_not_called()
        self.assertIn(t, self.show())
        self.assertIn("В очереди", self.show())
        self.assertEqual(404, self.web.get("/download?id=" + t).status_code)
        self.assertNotIn("Скачать PDF", self.show())

    def test_two_parallel_mp4_to_pdf(self):
        barrier = threading.Barrier(2)
        def download(url, out):
            barrier.wait(timeout=8)
            sample(out)
        with patch.multiple(remote, fetch_mp4=download, start_stt=lambda path:path,
                            poll_stt=lambda op:"Lecture content. " * 120,
                            condense=lambda text:"Binary search compares the key with a midpoint."):
            a, b = self.submit(), self.submit(2, SHARE+"b")
            page = self.show()
            self.assertLess(page.index(b), page.index(a))
            self.assertEqual(page.count("В очереди"), 2)
            metadata = {k:self.db.one(a)[k] for k in ["title", "link", "created", "ticket"]}
            self.pulse()
            self.assertEqual(self.show().count("В обработке"), 2)
            self.assertIn("Распознавание речи", self.show())
            self.pulse()
            self.assertEqual(self.show().count("Подготовка PDF"), 2)
            self.pulse()
        self.assertEqual(self.show().count("Успешно завершено"), 2)
        self.assertEqual(self.show().count("Скачать PDF"), 2)
        self.assertEqual({k:self.db.one(a)[k] for k in metadata}, metadata)
        self.assertEqual(set(self.saved), {pipeline.output_key(a), pipeline.output_key(b)})
        result = self.web.get("/download?id="+a)
        self.assertEqual(result.mimetype, "application/pdf")
        self.assertIn(a+".pdf", result.headers["Content-Disposition"])
        text = PdfReader(BytesIO(result.data)).pages[0].extract_text()
        self.assertIn("ВвОТ: Лекция № 1", text)
        self.assertIn("Binary search", text)
        self.assertFalse(self.db.available(time.time()))

    def test_malformed_and_closed_are_distinct(self):
        self.submit(1, "invalid-url")
        self.submit(2, SHARE)
        with patch.object(remote.requests, "get", return_value=Mock(status_code=404)):
            self.pulse()
        page = self.show()
        self.assertIn("Некорректная ссылка", page)
        self.assertIn("Файл по ссылке недоступен", page)
        self.assertEqual(page.count('data-phase="failed"'), 2)
        self.assertNotIn("Скачать PDF", page)
        self.assertFalse(self.saved)

    def test_expired_item(self):
        t = self.submit()
        self.db.one(t)["created"] -= 800
        self.pulse()
        self.assertIn("Время обработки истекло", self.show())

    def test_temporary_outage(self):
        t = self.submit()
        with patch.object(remote, "fetch_mp4", side_effect=requests.Timeout()):
            with self.assertLogs(level="WARNING"):
                self.pulse()
                self.assertEqual(self.db.one(t)["failures"], 1)
                self.pulse()
                self.pulse()
        self.assertEqual(self.db.one(t)["phase"], "failed")

    def test_lease_acquired_once(self):
        t = self.submit()
        original = self.db.one(t).copy()
        with patch.object(pipeline.Run, "cut", autospec=True) as perform:
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(pipeline.tick, self.db) for _ in range(2)]
                for task in tasks:
                    task.result()
            with self.assertRaises(pipeline.LostLease):
                pipeline.Run(self.db, original).handle()
            perform.assert_called_once()

    def test_cleanup_resumes(self):
        key = self.submit(link="invalid-url")
        self.saved[f"processing/{key}/test"] = b"old"
        with patch.object(remote,"wipe",side_effect=requests.Timeout()), self.assertLogs(level="WARNING"):
            self.pulse()
        self.assertTrue(self.saved)
        self.pulse()
        self.assertFalse(self.saved)
        self.assertEqual(self.db.one(key)["phase"],"failed")

    def test_pending_speech_continues(self):
        key = self.submit()
        self.db.one(key).update(phase="listen",operations=["id"],received=0)
        with patch.object(remote, "poll_stt", side_effect=[None, "hello"]):
            self.pulse()
            self.assertEqual(self.db.one(key)["phase"],"listen")
            self.pulse()
            self.assertEqual(self.db.one(key)["phase"],"write")

    def test_long_transcript(self):
        t = self.submit()
        self.db.one(t).update(phase="write",index=0,level=0)
        self.saved[f"processing/{t}/transcript.txt"] = b"lecture " * 4500
        with patch.object(remote,"condense",return_value="Short text.") as ai:
            for _ in range(6):
                self.pulse()
        self.assertGreaterEqual(ai.call_count,5)
        self.assertEqual(list(self.saved),[pipeline.output_key(t)])

    def test_html_escaped(self):
        self.web.post("/lectures",data={"title":"<svg/onload=bad>", "link":"javascript:x"})
        page = self.show()
        self.assertNotIn("<svg/onload",page)
        self.assertIn("&lt;svg",page)
        self.assertNotIn('href="javascript:',page)

    def test_real_audit_code(self):
        t = self.submit()
        self.db.one(t).update(phase="ready",finished=time.time())
        def get(url, authenticated=False):
            if url.endswith("/lectures"):
                return self.show().encode()
            if "prefix=" in url:
                return b"<ListBucketResult/>"
            if "storage." in url and not authenticated:
                raise HTTPError(url,403,"",{},BytesIO())
            return b"%PDF-1.6"
        with patch.object(control,"get",side_effect=get), patch.object(control,"output",side_effect=["https://site","bucket"]), \
                patch("builtins.print"), self.assertRaisesRegex(SystemExit,"два готовых"):
            control.audit()


class Adapters(unittest.TestCase):
    def test_allowlist(self):
        for value in ["https://example.com/i/abc", "https://disk.yandex.ru.example.org/d/x",
                      "https://disk.yandex.ru@localhost/i/x", "file:///test", "https://[a"]:
            with self.assertRaises(remote.Rejection):
                remote.share_info(value)
        self.assertTrue(remote.parse_share(SHARE))

    def test_mime_not_filename(self):
        result = Mock(status_code=200)
        result.json.return_value = {"name":"video.mp4","mime_type":"text/plain","type":"file"}
        with patch.object(remote.requests, "get",return_value=result), self.assertRaisesRegex(remote.Rejection,"video/mp4"):
            remote.share_info(SHARE)

    def test_360_alias(self):
        good = Mock(status_code=200)
        good.json.return_value = {"type":"file", "mime_type":"video/mp4", "size":500}
        with patch.object(remote.requests,"get",side_effect=[Mock(status_code=404),good]):
            self.assertEqual(remote.share_info(SHARE), ("https://disk.yandex.ru/i/Example01",500))

    def test_real_mono_opus(self):
        with tempfile.TemporaryDirectory() as d, patch.object(remote,"SEGMENT",2):
            inp = Path(d) / "clip.mp4"
            sample(inp)
            tracks = remote.soundtracks(inp)
            self.assertEqual(len(tracks),2)
            for track in tracks:
                result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-i",str(track)], capture_output=True)
                self.assertIn(b"Audio: opus",result.stderr)
                self.assertIn(b"mono",result.stderr)

    def test_speech(self):
        def alt(text):
            return {"alternatives":[{"text":text}]}
        events = [{"partial":alt("yo")},{"final":alt("hello")},{"finalRefinement":
                  {"finalIndex":"0","normalizedText":alt("Hello!")}},{"final":alt("World.")}]
        self.assertEqual(remote.collect_text([json.dumps({"result":e}) for e in events]),"Hello! World.")

    def test_split_without_spaces(self):
        chunks = list(pipeline.split("A" * 29001))
        self.assertEqual(len(chunks),4)
        self.assertTrue(all(len(c)<=9000 for c in chunks))

    def test_pdf_unicode_and_long_text(self):
        doc = paper.compose(entry("ВвОТ <тест> & 2", SHARE), "Сравнение соседних элементов.\n"*80)
        pages = PdfReader(BytesIO(doc)).pages
        self.assertGreater(len(pages),1)
        self.assertIn("ВвОТ <тест> & 2",pages[0].extract_text())

    def test_iam_omitted_from_disk(self):
        with patch.object(remote.requests,"get",return_value=Mock(status_code=403)) as req:
            with self.assertRaises(remote.Rejection):
                remote.share_info(SHARE)
            self.assertNotIn("headers",req.call_args.kwargs)

    def test_cleanup_scoped_to_own_repo(self):
        with patch.object(image,"send",return_value={"images":[{"name":"elsewhere/unknown"}]}) as send:
            with self.assertRaises(SystemExit):
                image.empty("registry","folio")
            self.assertEqual(send.call_count,1)
