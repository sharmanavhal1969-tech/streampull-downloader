"""HTTP server for the Social Media Downloader (YouTube, Instagram, Facebook)."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import yt_dlp

from downloader import (
    JobManager,
    _is_private_host,
    find_ffmpeg_dir,
    inspect_media,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "public"
CORS_ORIGIN = os.environ.get("CORS_ORIGIN", "*")
MAX_JSON_BODY_BYTES = 64 * 1024
MAX_THUMBNAIL_BYTES = 5 * 1024 * 1024

THUMBNAIL_ALLOWED_SUFFIXES = (
    "ytimg.com",
    "ggpht.com",
    "googleusercontent.com",
    "youtube.com",
    "cdninstagram.com",
    "instagram.com",
    "fbcdn.net",
    "facebook.com",
    "akamaihd.net",
)

JOB_MANAGER = JobManager()


def _is_allowed_thumbnail_url(raw_url: str) -> bool:
    """Allow thumbnail proxying only for known media CDN hosts."""
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or _is_private_host(host):
        return False
    return any(
        host == suffix or host.endswith(f".{suffix}")
        for suffix in THUMBNAIL_ALLOWED_SUFFIXES
    )


class MediaDownloaderHandler(BaseHTTPRequestHandler):
    """Serve static assets and REST endpoints for media inspection and downloading."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        """Emit concise server logs."""
        sys.stderr.write(f"[{self.address_string()}] {format % args}\n")

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return {}
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            raise ValueError("Request body is too large.")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Invalid JSON payload.") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON payload must be an object.")
        return data

    def _serve_static(self, rel_path: str) -> None:
        target = "index.html" if rel_path in {"", "/"} else rel_path.lstrip("/")
        resolved = (STATIC_DIR / target).resolve()
        if not str(resolved).startswith(str(STATIC_DIR.resolve())) or not resolved.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Asset not found."})
            return

        content_type, _ = mimetypes.guess_type(str(resolved))
        if resolved.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"
        elif resolved.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif resolved.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif not content_type:
            content_type = "application/octet-stream"

        data = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _handle_thumbnail(self, query_string: str) -> None:
        params = parse_qs(query_string)
        thumb_url = (params.get("url") or [""])[0].strip()
        if not _is_allowed_thumbnail_url(thumb_url):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid thumbnail URL."})
            return

        req = urllib.request.Request(
            thumb_url,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                content_type = resp.headers.get("Content-Type", "image/jpeg")
                if not content_type.startswith("image/"):
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": "Upstream did not return an image."})
                    return
                data = resp.read(MAX_THUMBNAIL_BYTES + 1)
                if len(data) > MAX_THUMBNAIL_BYTES:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": "Thumbnail too large."})
                    return
        except (urllib.error.URLError, TimeoutError):
            self._send_json(HTTPStatus.BAD_GATEWAY, {"error": "Unable to load thumbnail."})
            return

        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=600")
        self.end_headers()
        self.wfile.write(data)

    def _handle_file_download(self, job_id: str) -> None:
        job = JOB_MANAGER.get_job(job_id)
        if not job:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
            return
        if job.status != "completed" or not job.file_path or not job.file_path.is_file():
            self._send_json(HTTPStatus.CONFLICT, {"error": "File is not ready yet."})
            return

        file_size = job.file_path.stat().st_size
        content_type = "video/mp4" if job.media_format == "mp4" else "audio/mpeg"
        ascii_fallback = re.sub(r"[^\x20-\x7E]", "_", job.filename).replace('"', "")
        encoded_name = quote(job.filename)

        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(file_size))
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}',
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        with job.file_path.open("rb") as fh:
            while chunk := fh.read(64 * 1024):
                try:
                    self.wfile.write(chunk)
                except BrokenPipeError:
                    break

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "yt_dlp_version": yt_dlp.version.__version__,
                    "ffmpeg_available": find_ffmpeg_dir() is not None,
                    "platforms": ["youtube", "instagram", "facebook"],
                    "formats": ["mp4", "mp3"],
                },
            )
            return

        if path == "/api/thumbnail":
            self._handle_thumbnail(parsed.query)
            return

        job_file_match = re.fullmatch(r"/api/jobs/([a-f0-9]{12})/file", path)
        if job_file_match:
            self._handle_file_download(job_file_match.group(1))
            return

        job_match = re.fullmatch(r"/api/jobs/([a-f0-9]{12})", path)
        if job_match:
            job = JOB_MANAGER.get_job(job_match.group(1))
            if not job:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found."})
                return
            self._send_json(HTTPStatus.OK, job.to_dict())
            return

        if path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found."})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/inspect":
            url = body.get("url", "")
            try:
                info = inspect_media(url)
                self._send_json(HTTPStatus.OK, info)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).strip()
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {"error": msg or "Failed to fetch video info."},
                )
            return

        if path == "/api/download":
            url = body.get("url", "")
            fmt = body.get("format", "mp4")
            quality = body.get("quality", "best")
            try:
                job = JOB_MANAGER.start_job(url, media_format=fmt, quality=quality)
                self._send_json(HTTPStatus.ACCEPTED, job.to_dict())
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": str(exc) or "Failed to start download job."},
                )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found."})


def run_server(host: str | None = None, port: int | None = None) -> None:
    """Start the threaded HTTP server."""
    default_host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    bind_host = host or os.environ.get("HOST", default_host)
    bind_port = port or int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer((bind_host, bind_port), MediaDownloaderHandler)
    print(f"StreamPull Studio running at http://{bind_host}:{bind_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
