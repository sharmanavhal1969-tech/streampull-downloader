# StreamPull — Social Media Video & Audio Downloader

A web application for downloading **YouTube**, **Instagram**, and **Facebook** videos as **MP4 video** or **MP3 audio**, powered by Python's built-in HTTP server, `yt-dlp`, and `ffmpeg`.

## Features

- **Supported Platforms**: YouTube (`youtube.com`, `youtu.be`, Shorts), Instagram (`instagram.com` Reels/posts), and Facebook (`facebook.com`, `fb.watch`).
- **Formats**:
  - **MP4 Video**: Best available, 2160p (4K), 1440p, 1080p, 720p, 480p, 360p (merged with `ffmpeg`).
  - **MP3 Audio**: 320 kbps, 192 kbps, or 128 kbps.
- **Metadata Preview**: Inspect video thumbnail, title, creator, duration, and available resolutions before downloading.
- **Live Progress**: Real-time download and conversion status with automatic browser download and session history.

## Deploying Online (Vercel + Docker Backend)

> **Why Vercel alone cannot run `yt-dlp` + `ffmpeg`:** Vercel Serverless Functions cap HTTP responses at **4.5 MB**, lack `ffmpeg` by default, and cannot keep background download jobs + `/downloads` files across stateless invocations.

Use this 2-part setup (all files are included in this folder):

1. **Deploy the Frontend on Vercel**:
   - Push this folder to GitHub (or run `vercel --prod` in this folder).
   - Vercel automatically serves `public/` (`index.html`, `styles.css`, `app.js`) using `vercel.json`.
2. **Deploy the Backend (`Dockerfile`) on Render, Railway, or Fly.io**:
   - Create a new Web Service from the same repo using **Docker** (`Dockerfile` installs Python, `yt-dlp`, and `ffmpeg`, and binds to `0.0.0.0:$PORT`).
   - Copy your deployed backend URL (e.g. `https://streampull-api.onrender.com`).
3. **Connect Frontend to Backend**:
   - Open your Vercel site, click the status pill (or fill in the **Backend API URL** box that appears), paste your backend URL, and click **Connect** (or visit `https://your-app.vercel.app/?api=https://your-backend.onrender.com`).

*(Alternatively, your Render/Railway Docker deployment already serves the frontend at `/` too, so you can use it directly without Vercel if you prefer a single service.)*

## Run Locally

Double-click `start.bat` or run it from a terminal:

```cmd
start.bat
```

Or run Python directly:

```powershell
python server.py
```

(If you want to run `.\start.ps1` instead and PowerShell blocks scripts, use `powershell -ExecutionPolicy Bypass -File .\start.ps1`.)

Then open [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser.

## Usage Notice

Only download content you own, have permission to save, or that is licensed for reuse.
