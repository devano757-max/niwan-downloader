(() => {
  "use strict";

  const form = document.querySelector("#url-form");
  const input = document.querySelector("#url");
  const result = document.querySelector("#result");
  const resultMessage = document.querySelector("#result-message");
  const analyzeButton = document.querySelector("#analyze-button");
  const downloadButton = document.querySelector("#download-button");
  const pasteButton = document.querySelector("#paste-button");
  const clearButton = document.querySelector("#clear-button");
  const serverStatus = document.querySelector("#server-status");
  const downloadButtons = [...document.querySelectorAll("[data-download]")];

  let busy = false;
  let lastAnalysis = null;

  function show(message, type = "") {
    resultMessage.textContent = message;
    result.className = "result" + (type ? ` ${type}` : "");
  }

  function setBusy(value) {
    busy = value;
    analyzeButton.disabled = value;
    downloadButton.disabled = value;
    pasteButton.disabled = value;
    downloadButtons.forEach(button => button.disabled = value);
  }

  function validWebUrl(value) {
    try {
      const parsed = new URL(value);
      return ["http:", "https:"].includes(parsed.protocol) && Boolean(parsed.hostname);
    } catch {
      return false;
    }
  }

  async function request(path, url) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `Permintaan gagal (HTTP ${response.status}).`);
    return data;
  }

  async function analyze() {
    const url = input.value.trim();
    if (!url) return show("Masukkan tautan terlebih dahulu.", "error");
    if (!validWebUrl(url)) return show("Format tautan tidak valid. Gunakan alamat yang diawali http:// atau https://.", "error");

    setBusy(true);
    show("Sedang menganalisis tautan...");
    try {
      const data = await request("/api/analyze", url);
      lastAnalysis = { url, data };
      const prefix = data.platform ? `${data.platform}: ` : "";
      show(prefix + (data.message || "Analisis selesai."), data.kind === "direct" ? "success" : "");
    } catch (error) {
      lastAnalysis = null;
      show(error.message || "Analisis gagal. Coba lagi.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function download(mode) {
    const url = input.value.trim();
    if (!url) return show("Masukkan tautan terlebih dahulu.", "error");
    if (!validWebUrl(url)) return show("Format tautan tidak valid. Periksa kembali tautanmu.", "error");

    if (mode === "mp3") {
      show("Mode MP3 saat ini hanya menerima tautan file audio langsung. Konversi video ke MP3 belum tersedia.", "error");
      return;
    }
    if (mode === "hd") {
      show("Mode HD belum menyediakan pemilihan resolusi. Saat ini hanya file langsung dari sumber yang dapat diunduh; reward iklan belum terintegrasi.", "error");
      return;
    }

    setBusy(true);
    show("Sedang memeriksa dan mengunduh file langsung...");
    try {
      if (!lastAnalysis || lastAnalysis.url !== url) {
        const analysis = await request("/api/analyze", url);
        lastAnalysis = { url, data: analysis };
      }
      if (lastAnalysis.data.kind === "platform") {
        show(lastAnalysis.data.message, "error");
        return;
      }
      const data = await request("/api/download", url);
      const link = document.createElement("a");
      link.href = data.download_url;
      link.setAttribute("download", data.filename);
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      link.remove();
      show(`${data.message} Berkas ${data.filename} sedang diunduh.`, "success");
    } catch (error) {
      show(error.message || "Pengunduhan gagal. Periksa tautan dan koneksi internet.", "error");
    } finally {
      setBusy(false);
    }
  }

  analyzeButton.addEventListener("click", analyze);
  downloadButton.addEventListener("click", () => download("standard"));
  form.addEventListener("submit", event => {
    event.preventDefault();
    download("standard");
  });

  pasteButton.addEventListener("click", async () => {
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        throw new Error("Fitur clipboard tidak tersedia di browser ini. Tempel tautan secara manual.");
      }
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) return show("Clipboard kosong. Salin tautan terlebih dahulu.", "error");
      input.value = text;
      lastAnalysis = null;
      show("Tautan berhasil ditempel. Tekan Analisis URL untuk memeriksanya.", "success");
      input.focus();
    } catch (error) {
      show(error.message || "Akses clipboard ditolak. Tempel tautan secara manual.", "error");
    }
  });

  clearButton.addEventListener("click", () => {
    input.value = "";
    lastAnalysis = null;
    show("Kolom tautan telah dikosongkan.");
    input.focus();
  });

  downloadButtons.forEach(button => {
    button.addEventListener("click", () => download(button.dataset.download));
  });

  async function checkServer() {
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      if (!response.ok) throw new Error("Server tidak merespons.");
      const data = await response.json();
      serverStatus.classList.add("online");
      serverStatus.classList.remove("offline");
      serverStatus.querySelector("span").textContent = data.status === "online" ? "SERVER ONLINE" : "SERVER AKTIF";
    } catch {
      serverStatus.classList.add("offline");
      serverStatus.classList.remove("online");
      serverStatus.querySelector("span").textContent = "SERVER OFFLINE";
    }
  }

  checkServer();
})();


// NIWAN_TUTORIAL_V1
(function () {
  "use strict";

  const modal = document.getElementById("tutorial-modal");
  const openButton = document.getElementById("tutorial-open");

  if (!modal || !openButton) return;

  const storageKey = "niwan_tutorial_seen_v1";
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

    try {
      localStorage.setItem(storageKey, "yes");
    } catch (error) {
      // Tutorial tetap dapat ditutup jika penyimpanan browser tidak tersedia.
    }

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

  let alreadySeen = false;
  try {
    alreadySeen = localStorage.getItem(storageKey) === "yes";
  } catch (error) {
    alreadySeen = false;
  }

  if (!alreadySeen) showTutorial();
})();