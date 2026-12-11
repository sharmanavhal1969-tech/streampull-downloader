"""Core media inspection and download manager powered by yt-dlp and ffmpeg."""

from __future__ import annotations

import ipaddress
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yt_dlp

BASE_DIR = Path(__file__).resolve().parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
JOB_TTL_SECONDS = 30 * 60

PLATFORM_DOMAINS: dict[str, tuple[str, ...]] = {
    "youtube": (
        "youtube.com",
        "youtu.be",
        "youtube-nocookie.com",
    ),
    "instagram": (
        "instagram.com",
        "instagr.am",
    ),
    "facebook": (
        "facebook.com",
        "fb.watch",
        "fb.com",
    ),
}

MP4_QUALITY_HEIGHTS = {
    "best": None,
    "2160": 2160,
    "1440": 1440,
    "1080": 1080,
    "720": 720,
    "480": 480,
    "360": 360,
}

MP3_BITRATES = {"320", "192", "128"}


def find_ffmpeg_dir() -> str | None:
    """Return the directory containing ffmpeg, checking PATH and local scratch."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        return str(Path(ffmpeg_bin).resolve().parent)

    fallback = (
        BASE_DIR.parent
        / "ffmpeg"
        / "ffmpeg-master-latest-win64-gpl"
        / "bin"
        / "ffmpeg.exe"
    )
    if fallback.is_file():
        return str(fallback.parent)
    return None


def _is_private_host(hostname: str) -> bool:
    """Reject IP literals pointing to loopback/private/link-local addresses."""
    try:
        addr = ipaddress.ip_address(hostname)
        return (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_reserved
            or addr.is_multicast
        )
    except ValueError:
        return hostname in {"localhost", "localhost.localdomain"}


def detect_platform(raw_url: str) -> tuple[str, str]:
    """Validate an HTTP(S) URL and identify whether it belongs to YouTube, Instagram, or Facebook."""
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Please enter a video URL.")

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are supported.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or _is_private_host(hostname):
        raise ValueError("Invalid or unsupported URL host.")

    for platform, domains in PLATFORM_DOMAINS.items():
        if any(hostname == d or hostname.endswith(f".{d}") for d in domains):
            return platform, url

    raise ValueError(
        "Unsupported platform. Please provide a YouTube, Instagram, or Facebook link."
    )


def sanitize_filename(name: str, fallback: str = "media") -> str:
    """Clean a string into a safe download filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned[:120] or fallback).strip()


def format_duration(seconds: float | int | None) -> str:
    """Format seconds into HH:MM:SS or MM:SS."""
    if not seconds or seconds <= 0:
        return "0:00"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _extract_available_heights(info: dict[str, Any]) -> list[int]:
    """Return sorted unique video heights present in extracted formats."""
    heights: set[int] = set()
    for fmt in info.get("formats") or []:
        height = fmt.get("height")
        vcodec = fmt.get("vcodec")
        if isinstance(height, int) and height > 0 and vcodec and vcodec != "none":
            heights.add(height)
    return sorted(heights, reverse=True)


def inspect_media(raw_url: str) -> dict[str, Any]:
    """Fetch metadata and available quality options without downloading the media."""
    platform, url = detect_platform(raw_url)
    ffmpeg_dir = find_ffmpeg_dir()

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    if ffmpeg_dir:
        ydl_opts["ffmpeg_location"] = ffmpeg_dir

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if info is None:
        raise RuntimeError("Could not retrieve video information for this URL.")

    if "entries" in info and info["entries"]:
        info = next((entry for entry in info["entries"] if entry), info)

    heights = _extract_available_heights(info)
    standard_heights = [h for h in (2160, 1440, 1080, 720, 480, 360) if any(x >= h for x in heights)]
    if not standard_heights and heights:
        standard_heights = heights[:4]

    return {
        "platform": platform,
        "url": url,
        "title": info.get("title") or "Untitled Video",
        "uploader": info.get("uploader") or info.get("channel") or "Unknown creator",
        "duration": info.get("duration") or 0,
        "duration_string": info.get("duration_string") or format_duration(info.get("duration")),
        "thumbnail": info.get("thumbnail") or "",
        "webpage_url": info.get("webpage_url") or url,
        "available_heights": standard_heights,
        "ffmpeg_available": ffmpeg_dir is not None,
    }


@dataclass
class DownloadJob:
    """State for a single asynchronous media download job."""

    job_id: str
    url: str
    platform: str
    media_format: str  # "mp4" | "mp3"
    quality: str
    output_dir: Path
    status: str = "queued"  # queued | downloading | converting | completed | error
    progress: float = 0.0
    speed_text: str = ""
    eta_text: str = ""
    downloaded_bytes: int = 0
    total_bytes: int = 0
    title: str = ""
    file_path: Path | None = None
    filename: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize job status for JSON API responses."""
        return {
            "job_id": self.job_id,
            "url": self.url,
            "platform": self.platform,
            "format": self.media_format,
            "quality": self.quality,
            "status": self.status,
            "progress": round(self.progress, 1),
            "speed": self.speed_text,
            "eta": self.eta_text,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "title": self.title,
            "filename": self.filename,
            "error": self.error,
            "download_url": (
                f"/api/jobs/{self.job_id}/file"
                if self.status == "completed" and self.file_path
                else None
            ),
        }


class JobManager:
    """Thread-safe manager for background yt-dlp download and conversion jobs."""

    def __init__(self, downloads_root: Path = DOWNLOADS_DIR) -> None:
        self._root = downloads_root
        self._root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, DownloadJob] = {}
        self._lock = threading.Lock()

    def cleanup_expired(self) -> None:
        """Delete jobs and temporary files older than JOB_TTL_SECONDS."""
        now = time.time()
        expired_ids: list[str] = []
        with self._lock:
            for job_id, job in self._jobs.items():
                if now - job.updated_at > JOB_TTL_SECONDS:
                    expired_ids.append(job_id)
            for job_id in expired_ids:
                job = self._jobs.pop(job_id)
                shutil.rmtree(job.output_dir, ignore_errors=True)

    def get_job(self, job_id: str) -> DownloadJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start_job(
        self,
        raw_url: str,
        media_format: str = "mp4",
        quality: str = "best",
    ) -> DownloadJob:
        """Validate parameters, create a job record, and start downloading in a background thread."""
        self.cleanup_expired()
        platform, url = detect_platform(raw_url)

        fmt = (media_format or "mp4").lower().strip()
        if fmt not in {"mp4", "mp3"}:
            raise ValueError("Format must be 'mp4' or 'mp3'.")

        qual = (quality or "best").lower().strip()
        if fmt == "mp4" and qual not in MP4_QUALITY_HEIGHTS:
            raise ValueError("Unsupported MP4 quality option.")
        if fmt == "mp3":
            if qual == "best":
                qual = "320"
            if qual not in MP3_BITRATES:
                raise ValueError("Unsupported MP3 bitrate option.")

        if not find_ffmpeg_dir():
            raise RuntimeError(
                "ffmpeg was not found on this machine. Please install ffmpeg to merge MP4 or convert MP3."
            )

        job_id = uuid.uuid4().hex[:12]
        output_dir = self._root / job_id
        output_dir.mkdir(parents=True, exist_ok=True)

        job = DownloadJob(
            job_id=job_id,
            url=url,
            platform=platform,
            media_format=fmt,
            quality=qual,
            output_dir=output_dir,
        )
        with self._lock:
            self._jobs[job_id] = job

        worker = threading.Thread(target=self._run_job, args=(job,), daemon=True)
        worker.start()
        return job

    def _run_job(self, job: DownloadJob) -> None:
        """Execute yt-dlp download and postprocessing inside a worker thread."""
        ffmpeg_dir = find_ffmpeg_dir()

        def progress_hook(data: dict[str, Any]) -> None:
            status = data.get("status")
            with self._lock:
                job.updated_at = time.time()
                if status == "downloading":
                    job.status = "downloading"
                    downloaded = data.get("downloaded_bytes") or 0
                    total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                    job.downloaded_bytes = int(downloaded)
                    job.total_bytes = int(total)
                    if total > 0:
                        job.progress = min(99.0, (downloaded / total) * 100.0)
                    speed = data.get("speed")
                    eta = data.get("eta")
                    job.speed_text = f"{speed / (1024 * 1024):.2f} MB/s" if speed else ""
                    job.eta_text = f"{int(eta)}s" if eta is not None else ""
                elif status == "finished":
                    job.status = "converting"
                    job.progress = 99.0
                    job.speed_text = ""
                    job.eta_text = "Processing..."

        def postprocessor_hook(data: dict[str, Any]) -> None:
            with self._lock:
                job.updated_at = time.time()
                if data.get("status") == "started":
                    job.status = "converting"
                    job.eta_text = "Converting with ffmpeg..."

        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "outtmpl": str(job.output_dir / "%(title).100s [%(id)s].%(ext)s"),
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "restrictfilenames": False,
            "windowsfilenames": True,
        }
        if ffmpeg_dir:
            ydl_opts["ffmpeg_location"] = ffmpeg_dir

        if job.media_format == "mp4":
            max_height = MP4_QUALITY_HEIGHTS[job.quality]
            if max_height is None:
                fmt_selector = (
                    "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                    "bestvideo+bestaudio/best[ext=mp4]/best"
                )
            else:
                fmt_selector = (
                    f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={max_height}]+bestaudio/"
                    f"best[height<={max_height}][ext=mp4]/"
                    f"best[height<={max_height}]/best"
                )
            ydl_opts["format"] = fmt_selector
            ydl_opts["merge_output_format"] = "mp4"
            ydl_opts["postprocessors"] = [
                {"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}
            ]
        else:
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": job.quality,
                }
            ]

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(job.url, download=True)
                if info and "entries" in info and info["entries"]:
                    info = next((e for e in info["entries"] if e), info)

            target_ext = f".{job.media_format}"
            candidates = sorted(
                (p for p in job.output_dir.iterdir() if p.is_file() and p.suffix.lower() == target_ext),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if not candidates:
                candidates = sorted(
                    (p for p in job.output_dir.iterdir() if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )

            if not candidates:
                raise RuntimeError("Download finished, but no output file was produced.")

            output_file = candidates[0]
            raw_title = (info or {}).get("title") or output_file.stem
            clean_stem = sanitize_filename(raw_title, fallback=f"{job.platform}_media")

            with self._lock:
                job.title = raw_title
                job.file_path = output_file
                job.filename = f"{clean_stem}.{job.media_format}"
                job.progress = 100.0
                job.status = "completed"
                job.eta_text = ""
                job.updated_at = time.time()

        except Exception as exc:
            message = str(exc).strip() or "Download failed."
            # Trim noisy yt-dlp ANSI escape codes if any remain
            message = re.sub(r"\x1b\[[0-9;]*m", "", message)
            with self._lock:
                job.status = "error"
                job.error = message
                job.eta_text = ""
                job.updated_at = time.time()
