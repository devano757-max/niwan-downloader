(() => {
  "use strict";

  const DEBOUNCE_MS = 600;
  const SUPPORTED_DOMAINS = [
    "tiktok.com",
    "instagram.com",
    "instagr.am",
    "facebook.com",
    "fb.watch",
    "fb.gg",
    "fb.me",
    "youtube.com",
    "youtu.be"
  ];
  const SUPPORTED_QUALITIES = [2160, 1440, 1080, 720, 480, 360];

  const form = document.querySelector("#url-form");
  const input = document.querySelector("#url");
  const pasteButton = document.querySelector("#paste-button");
  const clearButton = document.querySelector("#clear-button");
  const featurePillBar = document.querySelector("#feature-pill-bar");

  const resultBox = document.querySelector("#result");
  const resultMessage = document.querySelector("#result-message");

  const resultPanel = document.querySelector("#result-panel");
  const resultThumbnail = document.querySelector("#result-thumbnail");
  const resultThumbFallback = document.querySelector("#result-thumb-fallback");
  const resultPlatform = document.querySelector("#result-platform");
  const resultDuration = document.querySelector("#result-duration");
  const resultTitle = document.querySelector("#result-title");

  const rowStandard = document.querySelector("#format-row-standard");
  const rowHd = document.querySelector("#format-row-hd");
  const rowMp3 = document.querySelector("#format-row-mp3");

  const standardStatus = document.querySelector("#standard-status");
  const hdStatus = document.querySelector("#hd-status");
  const mp3Status = document.querySelector("#mp3-status");

  const qualitySelect = document.querySelector("#quality-select");
  const btnStandard = document.querySelector("#btn-download-standard");
  const btnHd = document.querySelector("#btn-download-hd");
  const btnMp3 = document.querySelector("#btn-download-mp3");

  const defaultButtonLabels = new Map([
    [btnStandard, "Unduh Video"],
    [btnHd, "Unduh HD"],
    [btnMp3, "Unduh MP3"]
  ]);

  let debounceTimer = null;
  let analyzeController = null;
  let downloadController = null;
  let inFlightUrl = null;
  let lastAnalysis = null;
  let downloading = false;

  function syncClearButton() {
    const hasContent = Boolean(input.value.trim()) || !resultPanel.hidden || Boolean(analyzeController) || downloading;
    clearButton.hidden = !hasContent;
  }

  function showStatus(message, type = "info") {
    if (!message) {
      resultBox.hidden = true;
      resultBox.className = "result";
      resultMessage.textContent = "";
      return;
    }
    resultMessage.textContent = message;
    resultBox.className = `result is-${type}`;
    resultBox.hidden = false;
  }

  function hideStatus() {
    showStatus("");
  }

  function formatDuration(seconds) {
    if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) {
      return "";
    }
    const total = Math.floor(seconds);
    const hrs = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const pad = n => String(n).padStart(2, "0");
    return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
  }

  function extractFirstHttpUrl(value) {
    const trimmed = String(value || "").trim();
    if (!trimmed) return "";
    const match = trimmed.match(/https?:\/\/[^\s<>"']+/i);
    if (!match) return trimmed;
    return match[0].replace(/[.,);!?'"]+$/, "");
  }

  function validateSupportedUrl(value) {
    const cleaned = extractFirstHttpUrl(value);
    if (!cleaned) {
      return { ok: false, reason: "empty" };
    }
    let parsed;
    try {
      parsed = new URL(cleaned);
    } catch {
      return { ok: false, reason: "format" };
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { ok: false, reason: "format" };
    }
    const host = (parsed.hostname || "").toLowerCase().replace(/\.+$/, "");
    if (!host) {
      return { ok: false, reason: "format" };
    }
    const isSupported = SUPPORTED_DOMAINS.some(
      domain => host === domain || host.endsWith("." + domain)
    );
    if (!isSupported) {
      return { ok: false, reason: "unsupported" };
    }
    return { ok: true, url: cleaned };
  }

  function resetQualitySelect(label = "Tidak tersedia") {
    qualitySelect.replaceChildren();
    const opt = document.createElement("option");
    opt.value = "auto";
    opt.textContent = label;
    qualitySelect.appendChild(opt);
    qualitySelect.disabled = true;
  }

  function hideResultPanel() {
    resultPanel.classList.remove("is-open");
    resultPanel.hidden = true;
    resultThumbnail.hidden = true;
    resultThumbnail.removeAttribute("src");
    resultThumbFallback.hidden = false;
    featurePillBar.hidden = false;
    resetQualitySelect("Otomatis");
  }

  function openResultPanel() {
    featurePillBar.hidden = true;
    resultPanel.hidden = false;
    window.requestAnimationFrame(() => {
      resultPanel.classList.add("is-open");
    });
  }

  function setDownloadingState(isBusy, activeButton = null) {
    downloading = isBusy;
    pasteButton.disabled = isBusy;

    const buttons = [btnStandard, btnHd, btnMp3];
    buttons.forEach(btn => {
      if (isBusy) {
        btn.disabled = true;
        if (btn === activeButton) {
          btn.textContent = "Memproses...";
        }
      } else {
        btn.textContent = defaultButtonLabels.get(btn) || btn.textContent;
      }
    });

    if (!isBusy && lastAnalysis) {
      applyFormatAvailability(lastAnalysis.data);
    } else if (isBusy) {
      qualitySelect.disabled = true;
    }

    syncClearButton();
  }

  function applyFormatAvailability(data) {
    const supported = Boolean(data && data.download_supported === true);
    const isPlatform = Boolean(data && data.kind === "platform");

    // 1. Video Biasa (Standard)
    rowStandard.classList.toggle("is-unavailable", !supported);
    btnStandard.disabled = !supported || downloading;
    standardStatus.textContent = supported
      ? "Kualitas standar, 1 klik unduh"
      : "Tidak tersedia untuk tautan ini";

    // 2. Video HD
    const rawQualities = Array.isArray(data?.available_qualities)
      ? data.available_qualities
      : [];
    const qualities = SUPPORTED_QUALITIES.filter(q => rawQualities.includes(q));

    qualitySelect.replaceChildren();
    if (supported && isPlatform && qualities.length > 0) {
      qualities.forEach(height => {
        const option = document.createElement("option");
        option.value = String(height);
        option.textContent = `${height}p`;
        qualitySelect.appendChild(option);
      });
      qualitySelect.disabled = downloading;
      btnHd.disabled = downloading;
      rowHd.classList.remove("is-unavailable");
      hdStatus.textContent = `Tersedia hingga ${qualities[0]}p`;
    } else {
      resetQualitySelect("Tidak tersedia");
      btnHd.disabled = true;
      rowHd.classList.add("is-unavailable");
      hdStatus.textContent = "Resolusi HD tidak tersedia pada tautan ini";
    }

    // 3. Audio MP3
    const mp3Available = supported && isPlatform;
    rowMp3.classList.toggle("is-unavailable", !mp3Available);
    btnMp3.disabled = !mp3Available || downloading;
    mp3Status.textContent = mp3Available
      ? "Ekstrak audio langsung ke MP3"
      : "Tidak tersedia untuk tautan ini";
  }

  function renderAnalysisResult(data) {
    resultTitle.textContent = data.title || "Media siap diunduh";
    resultPlatform.textContent = data.platform || "Media";

    const durationText = formatDuration(data.duration);
    if (durationText) {
      resultDuration.textContent = durationText;
      resultDuration.hidden = false;
    } else {
      resultDuration.textContent = "";
      resultDuration.hidden = true;
    }

    resultThumbnail.hidden = true;
    resultThumbnail.removeAttribute("src");
    resultThumbFallback.hidden = false;

    const thumbnail = typeof data.thumbnail === "string" ? data.thumbnail.trim() : "";
    if (thumbnail) {
      try {
        const safeUrl = new URL(thumbnail, window.location.origin);
        if (safeUrl.origin === window.location.origin) {
          resultThumbnail.onload = () => {
            resultThumbnail.hidden = false;
            resultThumbFallback.hidden = true;
          };
          resultThumbnail.onerror = () => {
            resultThumbnail.hidden = true;
            resultThumbFallback.hidden = false;
          };
          resultThumbnail.src = safeUrl.href;
        }
      } catch {
        // Abaikan URL thumbnail yang tidak valid.
      }
    }

    applyFormatAvailability(data);
    openResultPanel();
  }

  async function postJson(path, payload, signal) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || data.message || `Permintaan gagal (HTTP ${response.status}).`);
    }
    return data;
  }

  function cancelPendingAnalyze() {
    if (debounceTimer !== null) {
      window.clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    if (analyzeController) {
      analyzeController.abort();
      analyzeController = null;
    }
    inFlightUrl = null;
  }

  async function runAnalyze(url) {
    let trimmed = (url || "").trim();
    const validation = validateSupportedUrl(trimmed);

    if (!validation.ok) {
      cancelPendingAnalyze();
      lastAnalysis = null;
      hideResultPanel();
      if (validation.reason === "empty") {
        hideStatus();
      } else if (validation.reason === "format") {
        showStatus("Format tautan tidak valid. Gunakan alamat http:// atau https://.", "error");
      } else {
        showStatus("Masukkan tautan valid dari TikTok, Instagram, Facebook, atau YouTube.", "error");
      }
      syncClearButton();
      return;
    }

    trimmed = validation.url;
    if (input.value.trim() !== trimmed) {
      input.value = trimmed;
    }

    if (trimmed === inFlightUrl) {
      return;
    }

    if (lastAnalysis && lastAnalysis.url === trimmed) {
      if (resultPanel.hidden) {
        renderAnalysisResult(lastAnalysis.data);
      }
      return;
    }

    cancelPendingAnalyze();
    lastAnalysis = null;
    hideResultPanel();

    const controller = new AbortController();
    analyzeController = controller;
    inFlightUrl = trimmed;
    syncClearButton();
    showStatus("Menganalisis tautan...", "loading");

    try {
      const data = await postJson("/api/analyze", { url: trimmed }, controller.signal);
      if (analyzeController !== controller) {
        return;
      }
      analyzeController = null;
      inFlightUrl = null;
      lastAnalysis = { url: trimmed, data };
      hideStatus();
      renderAnalysisResult(data);
    } catch (error) {
      if (error && error.name === "AbortError") {
        return;
      }
      if (analyzeController === controller) {
        analyzeController = null;
        inFlightUrl = null;
      }
      lastAnalysis = null;
      hideResultPanel();
      showStatus(error.message || "Tautan tidak dapat dianalisis. Pastikan media bersifat publik.", "error");
    } finally {
      syncClearButton();
    }
  }

  function scheduleAnalyze(delayMs) {
    if (debounceTimer !== null) {
      window.clearTimeout(debounceTimer);
      debounceTimer = null;
    }

    const current = input.value.trim();
    if (!current) {
      cancelPendingAnalyze();
      lastAnalysis = null;
      hideResultPanel();
      hideStatus();
      syncClearButton();
      return;
    }

    if (lastAnalysis && lastAnalysis.url !== current) {
      lastAnalysis = null;
      hideResultPanel();
    }
    if (inFlightUrl && inFlightUrl !== current) {
      cancelPendingAnalyze();
    }

    if (delayMs <= 0) {
      runAnalyze(current);
      return;
    }

    debounceTimer = window.setTimeout(() => {
      debounceTimer = null;
      runAnalyze(input.value);
    }, delayMs);
  }

  async function triggerDownload(mode, buttonElement) {
    if (downloading) return;

    let url = input.value.trim();
    const validation = validateSupportedUrl(url);
    if (!validation.ok) {
      showStatus("Masukkan tautan valid dari TikTok, Instagram, Facebook, atau YouTube.", "error");
      return;
    }

    url = validation.url;
    if (input.value.trim() !== url) {
      input.value = url;
    }

    if (!lastAnalysis || lastAnalysis.url !== url) {
      await runAnalyze(url);
      if (!lastAnalysis || lastAnalysis.url !== url) return;
    }

    const payload = {
      url,
      format: mode === "mp3" ? "mp3" : "video"
    };

    if (mode === "hd") {
      const selectedQuality = qualitySelect.value;
      if (!selectedQuality || selectedQuality === "auto") {
        showStatus("Pilih resolusi HD yang tersedia terlebih dahulu.", "error");
        return;
      }
      payload.quality = selectedQuality;
    }

    const controller = new AbortController();
    downloadController = controller;
    setDownloadingState(true, buttonElement);

    const statusText = mode === "mp3"
      ? "Sedang mengekstrak audio ke MP3..."
      : mode === "hd"
        ? `Sedang menyiapkan video ${payload.quality}p...`
        : "Sedang menyiapkan video...";
    showStatus(statusText, "loading");

    try {
      const data = await postJson("/api/download", payload, controller.signal);
      if (downloadController !== controller) {
        return;
      }

      const link = document.createElement("a");
      link.href = data.download_url;
      link.download = data.filename;
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      link.remove();

      showStatus(`${data.message || "Unduhan siap."} Berkas mulai diunduh.`, "success");
    } catch (error) {
      if (error && error.name === "AbortError") {
        return;
      }
      showStatus(error.message || "Pengunduhan gagal. Coba lagi beberapa saat.", "error");
    } finally {
      if (downloadController === controller) {
        downloadController = null;
      }
      setDownloadingState(false);
    }
  }

  function resetAll() {
    cancelPendingAnalyze();
    if (downloadController) {
      downloadController.abort();
      downloadController = null;
    }
    downloading = false;
    lastAnalysis = null;
    input.value = "";
    setDownloadingState(false);
    hideResultPanel();
    hideStatus();
    syncClearButton();
    input.focus();
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    scheduleAnalyze(0);
  });

  input.addEventListener("input", () => {
    syncClearButton();
    scheduleAnalyze(DEBOUNCE_MS);
  });

  input.addEventListener("paste", () => {
    window.setTimeout(() => {
      syncClearButton();
      scheduleAnalyze(0);
    }, 0);
  });

  pasteButton.addEventListener("click", async () => {
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        throw new Error("Akses clipboard tidak tersedia. Tempel tautan secara manual.");
      }
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) {
        showStatus("Clipboard kosong. Salin tautan terlebih dahulu.", "error");
        return;
      }
      input.value = text;
      syncClearButton();
      scheduleAnalyze(0);
    } catch (error) {
      showStatus(error.message || "Izin clipboard ditolak. Tempel tautan secara manual.", "error");
      input.focus();
    }
  });

  clearButton.addEventListener("click", resetAll);

  btnStandard.addEventListener("click", () => triggerDownload("standard", btnStandard));
  btnHd.addEventListener("click", () => triggerDownload("hd", btnHd));
  btnMp3.addEventListener("click", () => triggerDownload("mp3", btnMp3));

  hideResultPanel();
  hideStatus();
  syncClearButton();
})();


// NIWAN_TUTORIAL_V2 (dibuka lewat menu Bantuan Cepat)
(function () {
  "use strict";

  const modal = document.getElementById("tutorial-modal");
  const openButton = document.getElementById("tutorial-open");

  if (!modal || !openButton) return;

  let previousFocus = null;

  function showTutorial() {
    previousFocus = document.activeElement;
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    const closeButton = modal.querySelector(".tutorial-close");
    if (closeButton) closeButton.focus();
  }

  function closeTutorial() {
    modal.hidden = true;
    document.body.style.overflow = "";
    if (previousFocus && typeof previousFocus.focus === "function") {
      previousFocus.focus();
    }
  }

  openButton.addEventListener("click", function (event) {
    event.preventDefault();
    showTutorial();
  });

  modal.querySelectorAll("[data-tutorial-close]").forEach(function (button) {
    button.addEventListener("click", closeTutorial);
  });

  modal.addEventListener("click", function (event) {
    if (event.target === modal) closeTutorial();
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !modal.hidden) {
      closeTutorial();
    }
  });
})();
