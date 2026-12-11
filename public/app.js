(() => {
  const STORAGE_KEY = "streampull_api_base";

  const MP4_QUALITIES = [
    { value: "best", label: "Best Available" },
    { value: "2160", label: "2160p (4K)" },
    { value: "1440", label: "1440p (2K)" },
    { value: "1080", label: "1080p (Full HD)" },
    { value: "720", label: "720p (HD)" },
    { value: "480", label: "480p (SD)" },
    { value: "360", label: "360p" },
  ];

  const MP3_QUALITIES = [
    { value: "320", label: "320 kbps (High)" },
    { value: "192", label: "192 kbps (Standard)" },
    { value: "128", label: "128 kbps (Compact)" },
  ];

  const FALLBACK_THUMB =
    "data:image/svg+xml;utf8," +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"><rect width="320" height="180" fill="#0d1320"/><text x="50%" y="52%" dominant-baseline="middle" text-anchor="middle" fill="#64748b" font-family="sans-serif" font-size="14">Preview Unavailable</text></svg>'
    );

  const el = {
    engineStatus: document.getElementById("engineStatus"),
    engineDot: document.getElementById("engineDot"),
    engineText: document.getElementById("engineText"),
    backendConfig: document.getElementById("backendConfig"),
    backendUrlInput: document.getElementById("backendUrlInput"),
    saveBackendBtn: document.getElementById("saveBackendBtn"),
    resetBackendBtn: document.getElementById("resetBackendBtn"),
    form: document.getElementById("downloaderForm"),
    urlInput: document.getElementById("urlInput"),
    detectedBadge: document.getElementById("detectedBadge"),
    pasteBtn: document.getElementById("pasteBtn"),
    clearBtn: document.getElementById("clearBtn"),
    inspectBtn: document.getElementById("inspectBtn"),
    formatButtons: Array.from(document.querySelectorAll(".seg-btn")),
    qualitySelect: document.getElementById("qualitySelect"),
    downloadBtn: document.getElementById("directDownloadBtn"),
    downloadBtnText: document.getElementById("downloadBtnText"),
    errorBanner: document.getElementById("errorBanner"),
    previewCard: document.getElementById("previewCard"),
    previewThumb: document.getElementById("previewThumb"),
    previewDuration: document.getElementById("previewDuration"),
    previewPlatform: document.getElementById("previewPlatform"),
    previewUploader: document.getElementById("previewUploader"),
    previewTitle: document.getElementById("previewTitle"),
    resolutionPills: document.getElementById("resolutionPills"),
    progressCard: document.getElementById("progressCard"),
    progressState: document.getElementById("progressState"),
    progressFilename: document.getElementById("progressFilename"),
    progressPct: document.getElementById("progressPct"),
    progressFill: document.getElementById("progressFill"),
    progressStats: document.getElementById("progressStats"),
    saveFileLink: document.getElementById("saveFileLink"),
    historySection: document.getElementById("historySection"),
    historyList: document.getElementById("historyList"),
    clearHistoryBtn: document.getElementById("clearHistoryBtn"),
    platformChips: Array.from(document.querySelectorAll(".platform-chip")),
  };

  let currentFormat = "mp4";
  let activePollTimer = null;
  const recentExports = [];

  function normalizeApiBase(raw) {
    return (raw || "").trim().replace(/\/+$/, "");
  }

  function resolveInitialApiBase() {
    const queryApi = new URLSearchParams(window.location.search).get("api");
    if (queryApi) {
      const normalized = normalizeApiBase(queryApi);
      localStorage.setItem(STORAGE_KEY, normalized);
      return normalized;
    }
    if (window.STREAMPULL_API_BASE) {
      return normalizeApiBase(window.STREAMPULL_API_BASE);
    }
    return normalizeApiBase(localStorage.getItem(STORAGE_KEY) || "");
  }

  let apiBase = resolveInitialApiBase();
  el.backendUrlInput.value = apiBase;

  function apiUrl(path) {
    if (!path) return apiBase;
    if (/^https?:\/\//i.test(path)) return path;
    return `${apiBase}${path}`;
  }

  function detectClientPlatform(rawUrl) {
    try {
      const parsed = new URL(rawUrl.trim());
      if (!["http:", "https:"].includes(parsed.protocol)) return null;
      const host = parsed.hostname.toLowerCase();
      if (host.includes("youtube.com") || host === "youtu.be" || host.endsWith(".youtu.be")) {
        return "youtube";
      }
      if (host.includes("instagram.com") || host.includes("instagr.am")) {
        return "instagram";
      }
      if (host.includes("facebook.com") || host.includes("fb.watch") || host === "fb.com" || host.endsWith(".fb.com")) {
        return "facebook";
      }
    } catch {
      return null;
    }
    return null;
  }

  function updatePlatformIndicator() {
    const raw = el.urlInput.value;
    el.clearBtn.hidden = raw.trim().length === 0;
    const platform = detectClientPlatform(raw);

    el.platformChips.forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.platform === platform);
    });

    if (platform) {
      el.detectedBadge.textContent = platform;
      el.detectedBadge.className = `detected-badge ${platform}`;
      el.detectedBadge.hidden = false;
    } else {
      el.detectedBadge.hidden = true;
    }
  }

  function populateQualityOptions(availableHeights = null) {
    const previous = el.qualitySelect.value;
    const options = currentFormat === "mp4" ? MP4_QUALITIES : MP3_QUALITIES;
    el.qualitySelect.replaceChildren();

    options.forEach((item) => {
      if (
        currentFormat === "mp4" &&
        Array.isArray(availableHeights) &&
        availableHeights.length > 0 &&
        item.value !== "best"
      ) {
        const numeric = Number(item.value);
        if (!availableHeights.includes(numeric)) {
          return;
        }
      }
      const opt = document.createElement("option");
      opt.value = item.value;
      opt.textContent = item.label;
      el.qualitySelect.appendChild(opt);
    });

    const hasPrev = Array.from(el.qualitySelect.options).some((o) => o.value === previous);
    if (hasPrev) {
      el.qualitySelect.value = previous;
    }
  }

  function setFormat(format) {
    currentFormat = format;
    el.formatButtons.forEach((btn) => {
      const isSelected = btn.dataset.format === format;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    });
    el.downloadBtnText.textContent = format === "mp4" ? "Download MP4" : "Download MP3";
    populateQualityOptions();
  }

  function showError(message) {
    if (!message) {
      el.errorBanner.hidden = true;
      el.errorBanner.textContent = "";
      return;
    }
    el.errorBanner.textContent = message;
    el.errorBanner.hidden = false;
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 MB";
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function setBusy(busy) {
    el.inspectBtn.disabled = busy;
    el.downloadBtn.disabled = busy;
  }

  async function checkHealth() {
    try {
      const res = await fetch(apiUrl("/api/health"));
      const data = await res.json();
      if (res.ok && data.ffmpeg_available) {
        el.engineDot.className = "status-dot ready";
        el.engineText.textContent = `Ready · yt-dlp ${data.yt_dlp_version}`;
        el.backendConfig.hidden = true;
      } else {
        el.engineDot.className = "status-dot error";
        el.engineText.textContent = "ffmpeg missing";
      }
    } catch {
      el.engineDot.className = "status-dot error";
      el.engineText.textContent = apiBase ? "Backend unreachable" : "Connect backend";
      const isLocal = ["localhost", "127.0.0.1"].includes(window.location.hostname);
      if (!isLocal || apiBase) {
        el.backendConfig.hidden = false;
      }
    }
  }

  function renderPreview(info) {
    el.previewTitle.textContent = info.title;
    el.previewPlatform.textContent = info.platform;
    el.previewUploader.textContent = info.uploader || "";
    el.previewDuration.textContent = info.duration_string || "0:00";

    if (info.thumbnail) {
      el.previewThumb.src = apiUrl(`/api/thumbnail?url=${encodeURIComponent(info.thumbnail)}`);
      el.previewThumb.onerror = () => {
        el.previewThumb.src = FALLBACK_THUMB;
      };
    } else {
      el.previewThumb.src = FALLBACK_THUMB;
    }

    el.resolutionPills.replaceChildren();
    const heights = Array.isArray(info.available_heights) ? info.available_heights : [];
    if (currentFormat === "mp4" && heights.length > 0) {
      populateQualityOptions(heights);
      heights.forEach((h) => {
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = "res-pill";
        pill.textContent = `${h}p`;
        pill.addEventListener("click", () => {
          setFormat("mp4");
          el.qualitySelect.value = String(h);
          document.querySelectorAll(".res-pill").forEach((p) => p.classList.remove("active"));
          pill.classList.add("active");
        });
        el.resolutionPills.appendChild(pill);
      });
    }

    el.previewCard.hidden = false;
  }

  async function inspectUrl(e) {
    e.preventDefault();
    showError("");
    const url = el.urlInput.value.trim();
    if (!url) {
      showError("Please paste a YouTube, Instagram, or Facebook URL first.");
      return;
    }

    setBusy(true);
    el.inspectBtn.querySelector(".btn-label").textContent = "Fetching...";
    try {
      const res = await fetch(apiUrl("/api/inspect"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Could not fetch video metadata.");
      }
      renderPreview(data);
    } catch (err) {
      showError(err.message || "Unable to inspect URL.");
    } finally {
      setBusy(false);
      el.inspectBtn.querySelector(".btn-label").textContent = "Fetch Video";
    }
  }

  function addHistoryItem(job) {
    recentExports.unshift(job);
    el.historyList.replaceChildren();
    recentExports.slice(0, 8).forEach((item) => {
      const row = document.createElement("div");
      row.className = "history-item";

      const info = document.createElement("div");
      info.className = "history-info";

      const title = document.createElement("span");
      title.className = "history-title";
      title.textContent = item.filename || item.title || "Media file";

      const sub = document.createElement("span");
      sub.className = "history-sub";
      sub.textContent = `${item.platform.toUpperCase()} · ${item.format.toUpperCase()} · ${
        item.format === "mp3" ? `${item.quality} kbps` : item.quality === "best" ? "Best" : `${item.quality}p`
      }`;

      info.appendChild(title);
      info.appendChild(sub);

      const link = document.createElement("a");
      link.className = "save-link";
      link.href = apiUrl(item.download_url);
      link.download = item.filename || "";
      link.textContent = "Save";

      row.appendChild(info);
      row.appendChild(link);
      el.historyList.appendChild(row);
    });
    el.historySection.hidden = recentExports.length === 0;
  }

  function triggerBrowserDownload(url, filename) {
    const anchor = document.createElement("a");
    anchor.href = apiUrl(url);
    if (filename) anchor.download = filename;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  }

  function renderJobProgress(job) {
    el.progressCard.hidden = false;
    el.progressPct.textContent = `${Math.round(job.progress || 0)}%`;
    el.progressFill.style.width = `${job.progress || 0}%`;
    el.progressFill.classList.toggle("done", job.status === "completed");
    el.progressFilename.textContent = job.filename ? `· ${job.filename}` : "";

    if (job.status === "queued") {
      el.progressState.textContent = "Queued";
      el.progressStats.textContent = "Starting download worker...";
      el.saveFileLink.hidden = true;
    } else if (job.status === "downloading") {
      el.progressState.textContent = "Downloading";
      const parts = [];
      if (job.total_bytes > 0) {
        parts.push(`${formatBytes(job.downloaded_bytes)} / ${formatBytes(job.total_bytes)}`);
      } else if (job.downloaded_bytes > 0) {
        parts.push(formatBytes(job.downloaded_bytes));
      }
      if (job.speed) parts.push(job.speed);
      if (job.eta) parts.push(`ETA ${job.eta}`);
      el.progressStats.textContent = parts.join(" · ") || "Downloading stream...";
      el.saveFileLink.hidden = true;
    } else if (job.status === "converting") {
      el.progressState.textContent = "Processing";
      el.progressStats.textContent =
        job.format === "mp3"
          ? "Extracting and encoding MP3 with ffmpeg..."
          : "Merging video and audio into MP4...";
      el.saveFileLink.hidden = true;
    } else if (job.status === "completed") {
      el.progressState.textContent = "Ready";
      el.progressStats.textContent = "Download ready! Your browser save dialog should start automatically.";
      el.saveFileLink.href = apiUrl(job.download_url);
      el.saveFileLink.download = job.filename || "";
      el.saveFileLink.hidden = false;
    } else if (job.status === "error") {
      el.progressState.textContent = "Failed";
      el.progressStats.textContent = job.error || "An error occurred.";
      el.saveFileLink.hidden = true;
    }
  }

  async function pollJob(jobId) {
    if (activePollTimer) {
      clearInterval(activePollTimer);
      activePollTimer = null;
    }

    const check = async () => {
      try {
        const res = await fetch(apiUrl(`/api/jobs/${jobId}`));
        const job = await res.json();
        if (!res.ok) {
          throw new Error(job.error || "Lost track of download job.");
        }
        renderJobProgress(job);

        if (job.status === "completed") {
          clearInterval(activePollTimer);
          activePollTimer = null;
          setBusy(false);
          addHistoryItem(job);
          triggerBrowserDownload(job.download_url, job.filename);
          return true;
        }
        if (job.status === "error") {
          clearInterval(activePollTimer);
          activePollTimer = null;
          setBusy(false);
          showError(job.error || "Download failed.");
          return true;
        }
        return false;
      } catch (err) {
        clearInterval(activePollTimer);
        activePollTimer = null;
        setBusy(false);
        showError(err.message || "Error polling download status.");
        return true;
      }
    };

    const done = await check();
    if (!done) {
      activePollTimer = setInterval(check, 500);
    }
  }

  async function startDownload() {
    showError("");
    const url = el.urlInput.value.trim();
    if (!url) {
      showError("Please paste a YouTube, Instagram, or Facebook URL first.");
      return;
    }

    setBusy(true);
    try {
      const res = await fetch(apiUrl("/api/download"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          format: currentFormat,
          quality: el.qualitySelect.value,
        }),
      });
      const job = await res.json();
      if (!res.ok) {
        throw new Error(job.error || "Failed to start download.");
      }
      renderJobProgress(job);
      pollJob(job.job_id);
    } catch (err) {
      setBusy(false);
      showError(err.message || "Could not start download.");
    }
  }

  el.engineStatus.addEventListener("click", () => {
    el.backendConfig.hidden = !el.backendConfig.hidden;
  });

  el.saveBackendBtn.addEventListener("click", () => {
    apiBase = normalizeApiBase(el.backendUrlInput.value);
    el.backendUrlInput.value = apiBase;
    if (apiBase) {
      localStorage.setItem(STORAGE_KEY, apiBase);
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
    showError("");
    checkHealth();
  });

  el.resetBackendBtn.addEventListener("click", () => {
    apiBase = "";
    el.backendUrlInput.value = "";
    localStorage.removeItem(STORAGE_KEY);
    showError("");
    checkHealth();
  });

  el.urlInput.addEventListener("input", updatePlatformIndicator);
  el.pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        el.urlInput.value = text.trim();
        updatePlatformIndicator();
      }
    } catch {
      el.urlInput.focus();
    }
  });

  el.clearBtn.addEventListener("click", () => {
    el.urlInput.value = "";
    updatePlatformIndicator();
    showError("");
    el.previewCard.hidden = true;
  });

  el.formatButtons.forEach((btn) => {
    btn.addEventListener("click", () => setFormat(btn.dataset.format));
  });

  el.form.addEventListener("submit", inspectUrl);
  el.downloadBtn.addEventListener("click", startDownload);
  el.clearHistoryBtn.addEventListener("click", () => {
    recentExports.length = 0;
    el.historyList.replaceChildren();
    el.historySection.hidden = true;
  });

  populateQualityOptions();
  updatePlatformIndicator();
  checkHealth();
})();
