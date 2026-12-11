"""Unit and integration tests for the StreamPull media downloader."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import downloader
import server


class DownloaderUnitTests(unittest.TestCase):
    def test_detect_platform_valid_urls(self) -> None:
        self.assertEqual(
            downloader.detect_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ")[0],
            "youtube",
        )
        self.assertEqual(
            downloader.detect_platform("https://youtu.be/dQw4w9WgXcQ")[0],
            "youtube",
        )
        self.assertEqual(
            downloader.detect_platform("https://www.instagram.com/reel/ABC123/")[0],
            "instagram",
        )
        self.assertEqual(
            downloader.detect_platform("https://fb.watch/xyz123/")[0],
            "facebook",
        )
        self.assertEqual(
            downloader.detect_platform("https://m.facebook.com/watch/?v=123")[0],
            "facebook",
        )

    def test_detect_platform_rejects_invalid_and_unsupported(self) -> None:
        with self.assertRaises(ValueError):
            downloader.detect_platform("")
        with self.assertRaises(ValueError):
            downloader.detect_platform("file:///etc/passwd")
        with self.assertRaises(ValueError):
            downloader.detect_platform("http://127.0.0.1:8080/video")
        with self.assertRaises(ValueError):
            downloader.detect_platform("https://vimeo.com/123456")

    def test_sanitize_filename_and_format_duration(self) -> None:
        self.assertEqual(
            downloader.sanitize_filename('My: "Cool"/Video?'),
            "My_ _Cool_Video_",
        )
        self.assertEqual(downloader.format_duration(65), "1:05")
        self.assertEqual(downloader.format_duration(3661), "1:01:01")

    def test_thumbnail_allowlist(self) -> None:
        self.assertTrue(server._is_allowed_thumbnail_url("https://i.ytimg.com/vi/abc/hqdefault.jpg"))
        self.assertTrue(server._is_allowed_thumbnail_url("https://scontent.cdninstagram.com/v/img.jpg"))
        self.assertTrue(server._is_allowed_thumbnail_url("https://scontent.xx.fbcdn.net/v/img.jpg"))
        self.assertFalse(server._is_allowed_thumbnail_url("http://169.254.169.254/latest/meta-data"))
        self.assertFalse(server._is_allowed_thumbnail_url("https://example.com/image.jpg"))


class ServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.MediaDownloaderHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _request(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict, bytes]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            try:
                return err.code, dict(err.headers), err.read()
            finally:
                err.close()

    def test_health_and_static_assets(self) -> None:
        status, headers, raw = self._request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["ffmpeg_available"])

        opt_status, opt_headers, _ = self._request("/api/inspect", method="OPTIONS")
        self.assertEqual(opt_status, 204)
        self.assertEqual(opt_headers.get("Access-Control-Allow-Origin"), "*")

        for asset in ("/", "/styles.css", "/app.js"):
            code, _, asset_bytes = self._request(asset)
            self.assertEqual(code, 200)
            self.assertGreater(len(asset_bytes), 50)

    def test_inspect_validation_and_mocked_success(self) -> None:
        code, _, raw = self._request("/api/inspect", method="POST", body={"url": "https://vimeo.com/1"})
        self.assertEqual(code, 400)
        self.assertIn("Unsupported platform", json.loads(raw.decode("utf-8"))["error"])

        fake_info = {
            "platform": "youtube",
            "url": "https://www.youtube.com/watch?v=abc",
            "title": "Sample Video",
            "uploader": "Creator",
            "duration": 90,
            "duration_string": "1:30",
            "thumbnail": "https://i.ytimg.com/vi/abc/hqdefault.jpg",
            "webpage_url": "https://www.youtube.com/watch?v=abc",
            "available_heights": [1080, 720, 360],
            "ffmpeg_available": True,
        }
        with patch("server.inspect_media", return_value=fake_info):
            code, _, raw = self._request(
                "/api/inspect",
                method="POST",
                body={"url": "https://www.youtube.com/watch?v=abc"},
            )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["title"], "Sample Video")

    def test_completed_job_file_streaming(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            sample_file = tmp_path / "demo.mp3"
            sample_file.write_bytes(b"ID3-fake-mp3-data")

            job = downloader.DownloadJob(
                job_id="abcdef123456",
                url="https://youtu.be/demo",
                platform="youtube",
                media_format="mp3",
                quality="320",
                output_dir=tmp_path,
                status="completed",
                progress=100.0,
                title="Demo Track",
                file_path=sample_file,
                filename="Demo Track.mp3",
            )
            server.JOB_MANAGER._jobs[job.job_id] = job
            try:
                status, _, raw = self._request(f"/api/jobs/{job.job_id}")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw.decode("utf-8"))["status"], "completed")

                status, headers, file_bytes = self._request(f"/api/jobs/{job.job_id}/file")
                self.assertEqual(status, 200)
                self.assertEqual(file_bytes, b"ID3-fake-mp3-data")
                self.assertIn("attachment;", headers.get("Content-Disposition", ""))
            finally:
                server.JOB_MANAGER._jobs.pop(job.job_id, None)


if __name__ == "__main__":
    unittest.main()
