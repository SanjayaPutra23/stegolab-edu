(() => {
  "use strict";

  const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
  const MAX_FILE_PAYLOAD_BYTES = 2 * 1024 * 1024;
  const MAX_MEDIA_BYTES = 20 * 1024 * 1024;
  const AES_OVERHEAD_BYTES = 44;
  const utf8Encoder = new TextEncoder();

  const state = {
    capacity: null,
    stegoDataUri: null,
    bitplaneDataUri: null,
    showingBitplane: false,
    lastMethod: "lsb",
    lastKey: "",
    lastPayloadKind: "text",
    lastStegoText: "",
    lastTextKey: "",
    audioCapacity: null,
    stegoAudioDataUri: null,
    lastAudioKey: "",
    videoCapacity: null,
    stegoVideoDataUri: null,
    lastVideoKey: "",
    lastPatchworkUri: null,
    lastPatchworkKey: "",
    lastLogoUri: null,
    lastLogoKey: "",
  };

  // --- Shared Helpers ---
  function formatBytes(bytes) {
    if (bytes === null || bytes === undefined) return "—";
    return `${bytes.toLocaleString("id-ID")} byte`;
  }

  function showError(el, msg) {
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function hideError(el) {
    el.textContent = "";
    el.classList.add("hidden");
  }

  function setButtonLoading(btn, isLoading, defaultText, loadingText) {
    btn.disabled = isLoading;
    btn.textContent = isLoading ? loadingText : defaultText;
  }

  function setBadge(badgeEl, type, label) {
    const base = "px-3 py-1 rounded-full text-sm font-semibold";
    if (type === "success") {
      badgeEl.className = `${base} bg-emerald-100 text-emerald-800`;
    } else if (type === "error") {
      badgeEl.className = `${base} bg-rose-100 text-rose-800`;
    } else {
      badgeEl.className = `${base} bg-slate-100 text-slate-600`;
    }
    badgeEl.textContent = label;
  }

  function previewFileOnImg(file, imgEl, placeholderEl) {
    if (!file) {
      imgEl.classList.add("hidden");
      imgEl.removeAttribute("src");
      placeholderEl.classList.remove("hidden");
      return;
    }
    const reader = new FileReader();
    reader.onload = (e) => {
      imgEl.src = e.target.result;
      imgEl.classList.remove("hidden");
      placeholderEl.classList.add("hidden");
    };
    reader.readAsDataURL(file);
  }

  async function dataUriToFile(dataUri, filename, mimeType) {
    const res = await fetch(dataUri);
    const blob = await res.blob();
    return new File([blob], filename, { type: mimeType || blob.type });
  }

  function assignFileToInput(inputEl, file) {
    const dt = new DataTransfer();
    dt.items.add(file);
    inputEl.files = dt.files;
    inputEl.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function renderCapacityMeter({
    rawBytes,
    encryptEnabled,
    maxBytes,
    barEl,
    textEl,
    byteCountEl,
    emptyMsg,
  }) {
    const effectiveBytes =
      rawBytes > 0 && encryptEnabled ? rawBytes + AES_OVERHEAD_BYTES : rawBytes;

    byteCountEl.textContent = encryptEnabled
      ? `${formatBytes(rawBytes)} (+44B AES)`
      : formatBytes(rawBytes);

    if (maxBytes === null || maxBytes === undefined) {
      textEl.textContent = emptyMsg;
      barEl.style.width = "0%";
      barEl.className = "h-full bg-emerald-500 transition-all duration-200";
      return;
    }

    if (maxBytes <= 0) {
      textEl.textContent = `${formatBytes(effectiveBytes)} / 0 byte (kapasitas nol)`;
      barEl.style.width = "100%";
      barEl.className = "h-full bg-rose-500 transition-all duration-200";
      return;
    }

    const ratio = (effectiveBytes / maxBytes) * 100;
    barEl.style.width = `${Math.min(100, ratio).toFixed(1)}%`;

    if (effectiveBytes > maxBytes) {
      barEl.className = "h-full bg-rose-500 transition-all duration-200";
      textEl.textContent = `${formatBytes(effectiveBytes)} / ${formatBytes(maxBytes)} (Melebihi batas!)`;
    } else if (ratio >= 75) {
      barEl.className = "h-full bg-amber-500 transition-all duration-200";
      textEl.textContent = `${formatBytes(effectiveBytes)} / ${formatBytes(maxBytes)} (${ratio.toFixed(1)}%)`;
    } else {
      barEl.className = "h-full bg-emerald-500 transition-all duration-200";
      textEl.textContent = `${formatBytes(effectiveBytes)} / ${formatBytes(maxBytes)} (${ratio.toFixed(1)}%)`;
    }
  }

  // --- Sidebar Collapse, Mobile Drawer & Top-Level Tabs ---
  const SIDEBAR_STORAGE_KEY = "stegolab_sidebar_collapsed";
  const sidebarEl = document.getElementById("sidebar");
  const sidebarToggleBtn = document.getElementById("sidebar-toggle-btn");
  const sidebarBackdrop = document.getElementById("sidebar-backdrop");
  const mobileMenuBtn = document.getElementById("mobile-menu-btn");
  const mobileCloseBtn = document.getElementById("mobile-close-btn");
  const contextTitleEl = document.getElementById("context-title");
  const contextDescEl = document.getElementById("context-desc");
  const contextBadgeEl = document.getElementById("context-badge");

  const TAB_META = {
    image: {
      title: "Gambar & Sembunyikan File",
      desc: "Sisipkan pesan UTF-8 atau berkas rahasia ke gambar RGB melalui metode LSB atau DCT 8×8 dengan output Lossless PNG.",
      badge: "Spatial & Frequency",
      badgeClass: "bg-indigo-100 text-indigo-800 border-indigo-200",
    },
    text: {
      title: "Steganografi Teks (Zero-Width)",
      desc: "Sembunyikan pesan rahasia di dalam teks normal menggunakan karakter Unicode tak terlihat (\\u200B, \\u200C, \\u200D).",
      badge: "Unicode Zero-Width",
      badgeClass: "bg-violet-100 text-violet-800 border-violet-200",
    },
    audio: {
      title: "Steganografi Audio (WAV PCM)",
      desc: "Sisipkan payload rahasia pada bit LSB sampel audio WAV 16-bit tanpa kompresi serta ukur SNR (dB).",
      badge: "Audio PCM 16-Bit",
      badgeClass: "bg-emerald-100 text-emerald-800 border-emerald-200",
    },
    video: {
      title: "Steganografi Video (Lossless AVI)",
      desc: "Sisipkan pesan lintas frame video secara berurutan dengan codec lossless (FFV1/HFYU) agar bit tetap utuh.",
      badge: "Lossless Frame LSB",
      badgeClass: "bg-amber-100 text-amber-800 border-amber-200",
    },
    watermark: {
      title: "Digital Watermarking (Patchwork & Logo)",
      desc: "Sematkan watermark statistik 1-bit Patchwork atau logo monokrom 48×48 untuk uji kepemilikan, BER, dan NC.",
      badge: "Copyright & Auth",
      badgeClass: "bg-rose-100 text-rose-800 border-rose-200",
    },
    steganalysis: {
      title: "Steganalysis LSB & Chi-Square PoV",
      desc: "Inspeksi visual Bit-Plane RGB ke-0 dan deteksi anomali penyisipan berurutan dengan uji statistik Pair-of-Values.",
      badge: "Forensik & Deteksi",
      badgeClass: "bg-cyan-100 text-cyan-800 border-cyan-200",
    },
    attack: {
      title: "Lab Uji Serangan (Robustness)",
      desc: "Simulasikan kompresi JPEG, derau Gaussian, pergeseran kecerahan, dan resize pada LSB, DCT, Patchwork, dan Logo.",
      badge: "Distortion Lab",
      badgeClass: "bg-red-100 text-red-800 border-red-200",
    },
    learn: {
      title: "Ringkasan Materi Kuliah Kriptografi",
      desc: "Panduan konsep inti Steganography, Watermarking, Steganalysis, Fidelity, Robustness, dan Security.",
      badge: "Referensi Akademik",
      badgeClass: "bg-teal-100 text-teal-800 border-teal-200",
    },
  };

  function applySidebarCollapsed(collapsed) {
    if (!sidebarEl) return;
    sidebarEl.classList.toggle("is-collapsed", collapsed);
    if (sidebarToggleBtn) {
      sidebarToggleBtn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    }
  }

  try {
    const savedCollapsed = localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true";
    applySidebarCollapsed(savedCollapsed);
  } catch {
    applySidebarCollapsed(false);
  }

  if (sidebarToggleBtn) {
    sidebarToggleBtn.addEventListener("click", () => {
      const nextCollapsed = !sidebarEl.classList.contains("is-collapsed");
      applySidebarCollapsed(nextCollapsed);
      try {
        localStorage.setItem(SIDEBAR_STORAGE_KEY, String(nextCollapsed));
      } catch {
        // Ignore storage restrictions
      }
    });
  }

  function openMobileDrawer() {
    if (!sidebarEl || !sidebarBackdrop) return;
    sidebarEl.classList.remove("-translate-x-full");
    sidebarBackdrop.classList.remove("hidden");
  }

  function closeMobileDrawer() {
    if (!sidebarEl || !sidebarBackdrop) return;
    sidebarEl.classList.add("-translate-x-full");
    sidebarBackdrop.classList.add("hidden");
  }

  if (mobileMenuBtn) mobileMenuBtn.addEventListener("click", openMobileDrawer);
  if (mobileCloseBtn) mobileCloseBtn.addEventListener("click", closeMobileDrawer);
  if (sidebarBackdrop) sidebarBackdrop.addEventListener("click", closeMobileDrawer);

  const tabButtons = document.querySelectorAll(".tab-btn");
  const tabPanels = document.querySelectorAll(".tab-panel");

  function switchTab(tabName) {
    tabButtons.forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    tabPanels.forEach((panel) => {
      panel.classList.toggle("hidden", panel.id !== `tab-${tabName}`);
    });

    const meta = TAB_META[tabName];
    if (meta && contextTitleEl && contextDescEl && contextBadgeEl) {
      contextTitleEl.textContent = meta.title;
      contextDescEl.textContent = meta.desc;
      contextBadgeEl.textContent = meta.badge;
      contextBadgeEl.className = `px-3 py-1 rounded-full text-sm font-semibold border ${meta.badgeClass}`;
    }

    closeMobileDrawer();
  }

  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  function switchSubtab(group, subtabName) {
    document
      .querySelectorAll(`.subtab-btn[data-subtab-group="${group}"]`)
      .forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.subtab === subtabName);
      });
    document
      .querySelectorAll(`[data-subtab-panel="${group}"]`)
      .forEach((panel) => {
        panel.classList.toggle("hidden", panel.id !== `subtab-${group}-${subtabName}`);
      });
  }

  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchSubtab(btn.dataset.subtabGroup, btn.dataset.subtab);
    });
  });

  // --- Password Visibility Toggles ---
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.togglePassword);
      if (!input) return;
      const isPassword = input.type === "password";
      input.type = isPassword ? "text" : "password";
      btn.textContent = isPassword ? "Sembunyi" : "Lihat";
    });
  });

  // --- Drag & Drop Zones ---
  document.querySelectorAll(".drop-zone").forEach((zone) => {
    const input = zone.querySelector('input[type="file"]');
    if (!input) return;

    ["dragenter", "dragover"].forEach((evtName) => {
      zone.addEventListener(evtName, (e) => {
        e.preventDefault();
        zone.classList.add("drag-over");
      });
    });

    ["dragleave", "drop"].forEach((evtName) => {
      zone.addEventListener(evtName, (e) => {
        e.preventDefault();
        zone.classList.remove("drag-over");
      });
    });

    zone.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length > 0) {
        assignFileToInput(input, files[0]);
      }
    });
  });

  // =====================================================================
  // TAB 1A: IMAGE & FILE-IN-IMAGE EMBED
  // =====================================================================
  const embedForm = document.getElementById("embed-form");
  const embedImageInput = document.getElementById("embed-image");
  const embedFileLabel = document.getElementById("embed-file-label");
  const embedMethodGroup = document.getElementById("embed-method-group");
  const embedTextPayloadBox = document.getElementById("embed-text-payload-box");
  const embedFilePayloadBox = document.getElementById("embed-file-payload-box");
  const embedSecretFileInput = document.getElementById("embed-secret-file");
  const secretFileByteCount = document.getElementById("secret-file-byte-count");
  const embedMessageInput = document.getElementById("embed-message");
  const embedEncryptCheckbox = document.getElementById("embed-encrypt");
  const embedKeyInput = document.getElementById("embed-key");
  const embedKeyHint = document.getElementById("embed-key-hint");
  const embedError = document.getElementById("embed-error");
  const embedSubmitBtn = document.getElementById("embed-submit-btn");

  const capacityMethodBadge = document.getElementById("capacity-method-badge");
  const capacityText = document.getElementById("capacity-text");
  const capacityBar = document.getElementById("capacity-bar");
  const capacityDimensions = document.getElementById("capacity-dimensions");
  const messageByteCount = document.getElementById("message-byte-count");

  const metricMse = document.getElementById("metric-mse");
  const metricPsnr = document.getElementById("metric-psnr");
  const metricPayload = document.getElementById("metric-payload");
  const metricSecurity = document.getElementById("metric-security");

  const coverPreview = document.getElementById("cover-preview");
  const coverPlaceholder = document.getElementById("cover-placeholder");
  const stegoPreview = document.getElementById("stego-preview");
  const stegoPlaceholder = document.getElementById("stego-placeholder");
  const stegoPreviewLabel = document.getElementById("stego-preview-label");

  const toggleBitplaneBtn = document.getElementById("toggle-bitplane-btn");
  const downloadStegoBtn = document.getElementById("download-stego-btn");
  const embedQuickActions = document.getElementById("embed-quick-actions");
  const sendToExtractBtn = document.getElementById("send-to-extract-btn");
  const sendToSteganalysisBtn = document.getElementById("send-to-steganalysis-btn");
  const sendToAttackBtn = document.getElementById("send-to-attack-btn");

  function getSelectedPayloadKind() {
    return embedForm.querySelector('input[name="payload_kind"]:checked')?.value || "text";
  }

  function getSelectedEmbedMethod() {
    if (getSelectedPayloadKind() === "file") return "lsb";
    return embedForm.querySelector('input[name="method"]:checked')?.value || "lsb";
  }

  function updateEmbedPayloadModeUI() {
    const kind = getSelectedPayloadKind();
    if (kind === "file") {
      embedTextPayloadBox.classList.add("hidden");
      embedFilePayloadBox.classList.remove("hidden");
      embedMethodGroup.classList.add("hidden");
    } else {
      embedTextPayloadBox.classList.remove("hidden");
      embedFilePayloadBox.classList.add("hidden");
      embedMethodGroup.classList.remove("hidden");
    }
    updateCapacityDisplay();
  }

  function updateCapacityDisplay() {
    const kind = getSelectedPayloadKind();
    const method = getSelectedEmbedMethod();
    capacityMethodBadge.textContent = kind === "file" ? "LSB FILE" : method.toUpperCase();

    const encryptEnabled = embedEncryptCheckbox.checked;
    if (encryptEnabled) {
      embedKeyInput.required = true;
      embedKeyHint.textContent = "(Wajib diisi untuk AES-256-GCM & acak indeks)";
      embedKeyInput.placeholder = "Masukkan kata sandi enkripsi AES-256-GCM";
    } else {
      embedKeyInput.required = false;
      embedKeyHint.textContent = "(Opsional — acak indeks via SHA-256)";
      embedKeyInput.placeholder = "Kosongkan untuk mode sekuensial tanpa kunci";
    }

    let rawBytes = 0;
    let countEl = messageByteCount;
    if (kind === "file") {
      const f = embedSecretFileInput.files?.[0];
      rawBytes = f ? f.size + 2 + utf8Encoder.encode(f.name).length : 0;
      countEl = secretFileByteCount;
    } else {
      rawBytes = utf8Encoder.encode(embedMessageInput.value).length;
    }

    let maxBytes = null;
    if (state.capacity) {
      maxBytes =
        kind === "file"
          ? state.capacity.max_file_bytes
          : method === "lsb"
            ? state.capacity.lsb_max_bytes
            : state.capacity.dct_max_bytes;
      capacityDimensions.textContent = `Resolusi: ${state.capacity.width} × ${state.capacity.height} px (${state.capacity.format}) — LSB: ${formatBytes(state.capacity.lsb_max_bytes)} | DCT: ${formatBytes(state.capacity.dct_max_bytes)}`;
      capacityDimensions.classList.remove("hidden");
    }

    renderCapacityMeter({
      rawBytes,
      encryptEnabled,
      maxBytes,
      barEl: capacityBar,
      textEl: capacityText,
      byteCountEl: countEl,
      emptyMsg: "Pilih gambar terlebih dahulu",
    });
  }

  embedForm.querySelectorAll('input[name="payload_kind"]').forEach((r) => {
    r.addEventListener("change", updateEmbedPayloadModeUI);
  });
  embedForm.querySelectorAll('input[name="method"]').forEach((r) => {
    r.addEventListener("change", updateCapacityDisplay);
  });
  embedMessageInput.addEventListener("input", updateCapacityDisplay);
  embedSecretFileInput.addEventListener("change", updateCapacityDisplay);
  embedEncryptCheckbox.addEventListener("change", updateCapacityDisplay);

  embedImageInput.addEventListener("change", async () => {
    hideError(embedError);
    const file = embedImageInput.files?.[0];
    if (!file) {
      state.capacity = null;
      embedFileLabel.textContent = "Klik atau seret gambar ke sini";
      previewFileOnImg(null, coverPreview, coverPlaceholder);
      updateCapacityDisplay();
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      showError(embedError, "Ukuran berkas gambar melebihi batas maksimal 5 MB.");
      embedImageInput.value = "";
      return;
    }

    embedFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    previewFileOnImg(file, coverPreview, coverPlaceholder);

    const formData = new FormData();
    formData.append("image", file);
    formData.append("method", getSelectedEmbedMethod());
    capacityText.textContent = "Menghitung kapasitas...";

    try {
      const res = await fetch("/api/image/capacity", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        state.capacity = null;
        showError(embedError, data.error || "Gagal membaca kapasitas gambar.");
      } else {
        state.capacity = data;
      }
    } catch {
      state.capacity = null;
      showError(embedError, "Gagal terhubung ke server.");
    }
    updateCapacityDisplay();
  });

  toggleBitplaneBtn.addEventListener("click", () => {
    if (!state.stegoDataUri || !state.bitplaneDataUri) return;
    state.showingBitplane = !state.showingBitplane;
    if (state.showingBitplane) {
      stegoPreview.src = state.bitplaneDataUri;
      stegoPreviewLabel.textContent = "Visualisasi LSB Bit-Plane (Bit ke-0 RGB)";
      toggleBitplaneBtn.textContent = "Lihat Stego Image";
    } else {
      stegoPreview.src = state.stegoDataUri;
      stegoPreviewLabel.textContent = `Stego Image (${state.lastMethod.toUpperCase()} — Lossless PNG)`;
      toggleBitplaneBtn.textContent = "Lihat LSB Bit-Plane";
    }
  });

  embedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(embedError);

    const coverFile = embedImageInput.files?.[0];
    if (!coverFile) {
      showError(embedError, "Silakan pilih gambar cover terlebih dahulu.");
      return;
    }

    const kind = getSelectedPayloadKind();
    const encryptEnabled = embedEncryptCheckbox.checked;
    const key = embedKeyInput.value;
    if (encryptEnabled && !key) {
      showError(embedError, "Kata sandi wajib diisi jika enkripsi AES-256-GCM diaktifkan.");
      return;
    }

    const formData = new FormData();
    formData.append("image", coverFile);
    formData.append("key", key);
    formData.append("encrypt", encryptEnabled ? "true" : "false");

    let endpoint = "/api/image/embed";
    if (kind === "file") {
      const secretFile = embedSecretFileInput.files?.[0];
      if (!secretFile) {
        showError(embedError, "Silakan pilih berkas rahasia yang akan disembunyikan.");
        return;
      }
      if (secretFile.size > MAX_FILE_PAYLOAD_BYTES) {
        showError(embedError, "Ukuran berkas rahasia melebihi batas maksimal 2 MB.");
        return;
      }
      formData.append("file", secretFile);
      endpoint = "/api/file/embed";
    } else {
      if (!embedMessageInput.value) {
        showError(embedError, "Pesan rahasia tidak boleh kosong.");
        return;
      }
      formData.append("method", getSelectedEmbedMethod());
      formData.append("message", embedMessageInput.value);
    }

    setButtonLoading(embedSubmitBtn, true, "Sisipkan ke Gambar & Hitung Metrik", "Memproses...");

    try {
      const res = await fetch(endpoint, { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(embedError, data.error || "Terjadi kesalahan saat penyisipan.");
        return;
      }

      state.stegoDataUri = data.stego_image;
      state.bitplaneDataUri = data.bitplane_image;
      state.showingBitplane = false;
      state.lastMethod = kind === "file" ? "lsb" : data.method;
      state.lastPayloadKind = kind;
      state.lastKey = key;

      metricMse.textContent = data.mse;
      metricPsnr.textContent = data.psnr === "Infinity" ? "Infinity" : `${data.psnr} dB`;
      metricPayload.textContent = formatBytes(kind === "file" ? data.file_size : data.payload_bytes);
      metricSecurity.textContent = data.encrypted
        ? "AES-256 + SHA-256"
        : data.keyed
          ? "Key Shuffle (SHA-256)"
          : "Sekuensial (Polos)";

      stegoPreview.src = data.stego_image;
      stegoPreview.classList.remove("hidden");
      stegoPlaceholder.classList.add("hidden");
      stegoPreviewLabel.textContent =
        kind === "file"
          ? `Stego Image (File: ${data.filename} — Lossless PNG)`
          : `Stego Image (${data.method.toUpperCase()} — Lossless PNG)`;

      toggleBitplaneBtn.disabled = false;
      toggleBitplaneBtn.textContent = "Lihat LSB Bit-Plane";
      downloadStegoBtn.href = data.stego_image;
      downloadStegoBtn.download = `stegolab_${kind === "file" ? "file" : data.method}.png`;
      downloadStegoBtn.classList.remove("hidden");
      embedQuickActions.classList.remove("hidden");
    } catch {
      showError(embedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(embedSubmitBtn, false, "Sisipkan ke Gambar & Hitung Metrik", "Memproses...");
    }
  });

  // =====================================================================
  // TAB 1B: IMAGE & FILE EXTRACT
  // =====================================================================
  const extractForm = document.getElementById("extract-form");
  const extractImageInput = document.getElementById("extract-image");
  const extractFileLabel = document.getElementById("extract-file-label");
  const extractMethodGroup = document.getElementById("extract-method-group");
  const extractKeyInput = document.getElementById("extract-key");
  const extractSubmitBtn = document.getElementById("extract-submit-btn");
  const extractPreview = document.getElementById("extract-preview");
  const extractPlaceholder = document.getElementById("extract-placeholder");
  const extractStatusBadge = document.getElementById("extract-status-badge");
  const extractTextResultBox = document.getElementById("extract-text-result-box");
  const extractOutput = document.getElementById("extract-output");
  const extractMeta = document.getElementById("extract-meta");
  const extractFileResultBox = document.getElementById("extract-file-result-box");
  const extractedFileName = document.getElementById("extracted-file-name");
  const extractedFileInfo = document.getElementById("extracted-file-info");
  const downloadExtractedFileBtn = document.getElementById("download-extracted-file-btn");
  const extractError = document.getElementById("extract-error");

  function getSelectedExtractKind() {
    return extractForm.querySelector('input[name="extract_kind"]:checked')?.value || "text";
  }

  extractForm.querySelectorAll('input[name="extract_kind"]').forEach((r) => {
    r.addEventListener("change", () => {
      const isFile = getSelectedExtractKind() === "file";
      extractMethodGroup.classList.toggle("hidden", isFile);
      extractTextResultBox.classList.toggle("hidden", isFile);
      extractFileResultBox.classList.add("hidden");
      hideError(extractError);
    });
  });

  extractImageInput.addEventListener("change", () => {
    hideError(extractError);
    const file = extractImageInput.files?.[0];
    if (!file) {
      extractFileLabel.textContent = "Klik atau seret gambar stego ke sini";
      previewFileOnImg(null, extractPreview, extractPlaceholder);
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      showError(extractError, "Ukuran berkas gambar melebihi batas maksimal 5 MB.");
      extractImageInput.value = "";
      return;
    }
    extractFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    previewFileOnImg(file, extractPreview, extractPlaceholder);
  });

  extractForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(extractError);
    extractOutput.value = "";
    extractMeta.textContent = "";
    extractFileResultBox.classList.add("hidden");

    const file = extractImageInput.files?.[0];
    if (!file) {
      showError(extractError, "Silakan unggah gambar stego terlebih dahulu.");
      return;
    }

    const kind = getSelectedExtractKind();
    const formData = new FormData();
    formData.append("image", file);
    formData.append("key", extractKeyInput.value);
    if (kind === "text") {
      const method = extractForm.querySelector('input[name="method"]:checked')?.value || "lsb";
      formData.append("method", method);
    }

    const endpoint = kind === "file" ? "/api/file/extract" : "/api/image/extract";
    setButtonLoading(extractSubmitBtn, true, "Ekstrak dari Gambar", "Mengekstrak...");

    try {
      const res = await fetch(endpoint, { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setBadge(extractStatusBadge, "error", "Ekstraksi Gagal");
        showError(extractError, data.error || "Gagal mengekstrak payload.");
        return;
      }

      setBadge(extractStatusBadge, "success", "Berhasil Terverifikasi");
      if (kind === "file") {
        extractedFileName.textContent = data.filename;
        extractedFileInfo.textContent = `Ukuran: ${formatBytes(data.file_size)} | MIME: ${data.mime_type} | ${data.encrypted ? "AES-256-GCM" : "Tanpa Enkripsi"}`;
        downloadExtractedFileBtn.href = `data:${data.mime_type};base64,${data.file_base64}`;
        downloadExtractedFileBtn.download = data.filename;
        extractFileResultBox.classList.remove("hidden");
      } else {
        extractOutput.value = data.message;
        extractMeta.textContent = `Metode: ${data.method.toUpperCase()} | ${formatBytes(data.payload_bytes)} | ${data.keyed ? "Berkunci" : "Sekuensial"}`;
      }
    } catch {
      setBadge(extractStatusBadge, "error", "Kesalahan Jaringan");
      showError(extractError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(extractSubmitBtn, false, "Ekstrak dari Gambar", "Mengekstrak...");
    }
  });

  // Quick transfers from Image Embed
  sendToExtractBtn.addEventListener("click", async () => {
    if (!state.stegoDataUri) return;
    const file = await dataUriToFile(state.stegoDataUri, "stegolab_stego.png", "image/png");
    const kindRadio = extractForm.querySelector(`input[name="extract_kind"][value="${state.lastPayloadKind}"]`);
    if (kindRadio) {
      kindRadio.checked = true;
      kindRadio.dispatchEvent(new Event("change"));
    }
    const methodRadio = extractForm.querySelector(`input[name="method"][value="${state.lastMethod}"]`);
    if (methodRadio) methodRadio.checked = true;
    extractKeyInput.value = state.lastKey;
    assignFileToInput(extractImageInput, file);
    switchTab("image");
    switchSubtab("image", "extract");
  });

  sendToSteganalysisBtn.addEventListener("click", async () => {
    if (!state.stegoDataUri) return;
    const file = await dataUriToFile(state.stegoDataUri, "stegolab_stego.png", "image/png");
    assignFileToInput(stegaImageInput, file);
    switchTab("steganalysis");
  });

  sendToAttackBtn.addEventListener("click", async () => {
    if (!state.stegoDataUri) return;
    const file = await dataUriToFile(state.stegoDataUri, "stegolab_stego.png", "image/png");
    const radio = attackForm.querySelector(`input[name="method"][value="${state.lastMethod}"]`);
    if (radio) radio.checked = true;
    attackKeyInput.value = state.lastKey;
    assignFileToInput(attackImageInput, file);
    switchTab("attack");
  });

  // =====================================================================
  // TAB 2: TEXT ZERO-WIDTH STEGANOGRAPHY
  // =====================================================================
  const textEmbedForm = document.getElementById("text-embed-form");
  const textCoverInput = document.getElementById("text-cover");
  const textSecretInput = document.getElementById("text-secret");
  const textEncryptCheckbox = document.getElementById("text-encrypt");
  const textEmbedKeyInput = document.getElementById("text-embed-key");
  const textEmbedError = document.getElementById("text-embed-error");
  const textEmbedBtn = document.getElementById("text-embed-btn");
  const textStegoOutput = document.getElementById("text-stego-output");
  const textEmbedStats = document.getElementById("text-embed-stats");
  const copyStegoTextBtn = document.getElementById("copy-stego-text-btn");
  const sendTextToExtractBtn = document.getElementById("send-text-to-extract-btn");
  const copyFeedback = document.getElementById("copy-feedback");

  const textExtractForm = document.getElementById("text-extract-form");
  const textStegoInput = document.getElementById("text-stego-input");
  const textExtractKeyInput = document.getElementById("text-extract-key");
  const textExtractError = document.getElementById("text-extract-error");
  const textExtractBtn = document.getElementById("text-extract-btn");
  const textExtractBadge = document.getElementById("text-extract-badge");
  const textExtractOutput = document.getElementById("text-extract-output");

  textEmbedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(textEmbedError);
    copyFeedback.classList.add("hidden");

    const encrypt = textEncryptCheckbox.checked;
    const key = textEmbedKeyInput.value;
    if (encrypt && !key) {
      showError(textEmbedError, "Kata sandi wajib diisi jika enkripsi AES-256-GCM diaktifkan.");
      return;
    }

    setButtonLoading(textEmbedBtn, true, "Buat Teks Stego Zero-Width", "Memproses...");
    try {
      const res = await fetch("/api/text/embed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cover_text: textCoverInput.value,
          message: textSecretInput.value,
          key,
          encrypt,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showError(textEmbedError, data.error || "Gagal menyisipkan pesan ke teks.");
        return;
      }

      state.lastStegoText = data.stego_text;
      state.lastTextKey = encrypt ? key : "";
      textStegoOutput.value = data.stego_text;
      textEmbedStats.textContent = `Cover: ${data.cover_length} kar | Stego: ${data.stego_length} kar (${data.zwc_count} Zero-Width)`;
      copyStegoTextBtn.disabled = false;
      sendTextToExtractBtn.disabled = false;
    } catch {
      showError(textEmbedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(textEmbedBtn, false, "Buat Teks Stego Zero-Width", "Memproses...");
    }
  });

  copyStegoTextBtn.addEventListener("click", async () => {
    if (!textStegoOutput.value) return;
    try {
      await navigator.clipboard.writeText(textStegoOutput.value);
    } catch {
      textStegoOutput.select();
      document.execCommand("copy");
    }
    copyFeedback.classList.remove("hidden");
    setTimeout(() => copyFeedback.classList.add("hidden"), 2000);
  });

  sendTextToExtractBtn.addEventListener("click", () => {
    if (!state.lastStegoText) return;
    textStegoInput.value = state.lastStegoText;
    textExtractKeyInput.value = state.lastTextKey;
  });

  textExtractForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(textExtractError);
    textExtractOutput.value = "";

    setButtonLoading(textExtractBtn, true, "Ekstrak Pesan dari Teks", "Mengekstrak...");
    try {
      const res = await fetch("/api/text/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stego_text: textStegoInput.value,
          key: textExtractKeyInput.value,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setBadge(textExtractBadge, "error", "Gagal");
        showError(textExtractError, data.error || "Gagal mengekstrak pesan dari teks.");
        return;
      }

      setBadge(textExtractBadge, "success", "Berhasil (CRC32 OK)");
      textExtractOutput.value = data.message;
    } catch {
      showError(textExtractError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(textExtractBtn, false, "Ekstrak Pesan dari Teks", "Mengekstrak...");
    }
  });

  // =====================================================================
  // TAB 3: AUDIO WAV LSB
  // =====================================================================
  const loadAudioSampleBtn = document.getElementById("load-audio-sample-btn");
  const audioEmbedForm = document.getElementById("audio-embed-form");
  const audioEmbedFile = document.getElementById("audio-embed-file");
  const audioEmbedFileLabel = document.getElementById("audio-embed-file-label");
  const audioCapacityText = document.getElementById("audio-capacity-text");
  const audioCapacityBar = document.getElementById("audio-capacity-bar");
  const audioMetaInfo = document.getElementById("audio-meta-info");
  const audioEmbedMessage = document.getElementById("audio-embed-message");
  const audioMessageBytes = document.getElementById("audio-message-bytes");
  const audioEmbedEncrypt = document.getElementById("audio-embed-encrypt");
  const audioEmbedKey = document.getElementById("audio-embed-key");
  const audioEmbedError = document.getElementById("audio-embed-error");
  const audioEmbedBtn = document.getElementById("audio-embed-btn");

  const audioMetricMse = document.getElementById("audio-metric-mse");
  const audioMetricSnr = document.getElementById("audio-metric-snr");
  const audioMetricSecurity = document.getElementById("audio-metric-security");
  const audioCoverPlayer = document.getElementById("audio-cover-player");
  const audioStegoPlayer = document.getElementById("audio-stego-player");
  const downloadStegoAudioBtn = document.getElementById("download-stego-audio-btn");
  const audioQuickActions = document.getElementById("audio-quick-actions");
  const sendAudioToExtractBtn = document.getElementById("send-audio-to-extract-btn");

  const audioExtractForm = document.getElementById("audio-extract-form");
  const audioExtractFile = document.getElementById("audio-extract-file");
  const audioExtractFileLabel = document.getElementById("audio-extract-file-label");
  const audioExtractKey = document.getElementById("audio-extract-key");
  const audioExtractBtn = document.getElementById("audio-extract-btn");
  const audioExtractBadge = document.getElementById("audio-extract-badge");
  const audioExtractMeta = document.getElementById("audio-extract-meta");
  const audioExtractOutput = document.getElementById("audio-extract-output");
  const audioExtractError = document.getElementById("audio-extract-error");

  function updateAudioCapacityDisplay() {
    const encryptEnabled = audioEmbedEncrypt.checked;
    audioEmbedKey.required = encryptEnabled;
    renderCapacityMeter({
      rawBytes: utf8Encoder.encode(audioEmbedMessage.value).length,
      encryptEnabled,
      maxBytes: state.audioCapacity ? state.audioCapacity.max_payload_bytes : null,
      barEl: audioCapacityBar,
      textEl: audioCapacityText,
      byteCountEl: audioMessageBytes,
      emptyMsg: "Pilih berkas WAV dahulu",
    });
  }

  loadAudioSampleBtn.addEventListener("click", async () => {
    hideError(audioEmbedError);
    setButtonLoading(loadAudioSampleBtn, true, "Gunakan Sample WAV Langsung", "Memuat...");
    try {
      const res = await fetch("/api/audio/sample");
      if (!res.ok) throw new Error("fetch failed");
      const blob = await res.blob();
      const file = new File([blob], "sample_stegolab.wav", { type: "audio/wav" });
      switchSubtab("audio", "embed");
      assignFileToInput(audioEmbedFile, file);
    } catch {
      showError(audioEmbedError, "Gagal memuat sample WAV dari server.");
    } finally {
      setButtonLoading(loadAudioSampleBtn, false, "Gunakan Sample WAV Langsung", "Memuat...");
    }
  });

  audioEmbedFile.addEventListener("change", async () => {
    hideError(audioEmbedError);
    const file = audioEmbedFile.files?.[0];
    if (!file) {
      state.audioCapacity = null;
      audioEmbedFileLabel.textContent = 'Klik, seret file WAV, atau klik "Gunakan Sample WAV"';
      audioCoverPlayer.removeAttribute("src");
      audioMetaInfo.classList.add("hidden");
      updateAudioCapacityDisplay();
      return;
    }
    if (file.size > MAX_MEDIA_BYTES) {
      showError(audioEmbedError, "Ukuran berkas audio melebihi batas maksimal 20 MB.");
      audioEmbedFile.value = "";
      return;
    }

    audioEmbedFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    audioCoverPlayer.src = URL.createObjectURL(file);

    const formData = new FormData();
    formData.append("audio", file);
    audioCapacityText.textContent = "Memeriksa WAV...";

    try {
      const res = await fetch("/api/audio/capacity", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        state.audioCapacity = null;
        audioMetaInfo.classList.add("hidden");
        showError(audioEmbedError, data.error || "Format audio tidak valid.");
      } else {
        state.audioCapacity = data;
        audioMetaInfo.textContent = `Channels: ${data.channels} | Sample Rate: ${data.sample_rate} Hz | Durasi: ${data.duration_sec} dtk | Kapasitas: ${formatBytes(data.max_payload_bytes)}`;
        audioMetaInfo.classList.remove("hidden");
      }
    } catch {
      state.audioCapacity = null;
      showError(audioEmbedError, "Gagal terhubung ke server.");
    }
    updateAudioCapacityDisplay();
  });

  audioEmbedMessage.addEventListener("input", updateAudioCapacityDisplay);
  audioEmbedEncrypt.addEventListener("change", updateAudioCapacityDisplay);

  audioEmbedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(audioEmbedError);
    const file = audioEmbedFile.files?.[0];
    if (!file) {
      showError(audioEmbedError, "Silakan unggah atau muat sample WAV terlebih dahulu.");
      return;
    }
    const encryptEnabled = audioEmbedEncrypt.checked;
    const key = audioEmbedKey.value;
    if (encryptEnabled && !key) {
      showError(audioEmbedError, "Kata sandi wajib diisi jika enkripsi AES-256-GCM diaktifkan.");
      return;
    }

    const formData = new FormData();
    formData.append("audio", file);
    formData.append("message", audioEmbedMessage.value);
    formData.append("key", key);
    formData.append("encrypt", encryptEnabled ? "true" : "false");

    setButtonLoading(audioEmbedBtn, true, "Sisipkan ke Audio WAV", "Memproses...");
    try {
      const res = await fetch("/api/audio/embed", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(audioEmbedError, data.error || "Gagal menyisipkan pesan ke audio.");
        return;
      }

      state.stegoAudioDataUri = data.stego_audio;
      state.lastAudioKey = key;

      audioMetricMse.textContent = data.mse;
      audioMetricSnr.textContent = data.snr_db === "Infinity" ? "Infinity" : `${data.snr_db} dB`;
      audioMetricSecurity.textContent = data.encrypted
        ? "AES-256 + SHA-256"
        : data.key_shuffled
          ? "Key Shuffle (SHA-256)"
          : "Sekuensial (Polos)";

      audioStegoPlayer.src = data.stego_audio;
      downloadStegoAudioBtn.href = data.stego_audio;
      downloadStegoAudioBtn.classList.remove("hidden");
      audioQuickActions.classList.remove("hidden");
    } catch {
      showError(audioEmbedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(audioEmbedBtn, false, "Sisipkan ke Audio WAV", "Memproses...");
    }
  });

  audioExtractFile.addEventListener("change", () => {
    hideError(audioExtractError);
    const file = audioExtractFile.files?.[0];
    if (!file) {
      audioExtractFileLabel.textContent = "Klik atau seret berkas WAV stego ke sini";
      return;
    }
    if (file.size > MAX_MEDIA_BYTES) {
      showError(audioExtractError, "Ukuran berkas audio melebihi batas maksimal 20 MB.");
      audioExtractFile.value = "";
      return;
    }
    audioExtractFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
  });

  audioExtractForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(audioExtractError);
    audioExtractOutput.value = "";
    audioExtractMeta.textContent = "";

    const file = audioExtractFile.files?.[0];
    if (!file) {
      showError(audioExtractError, "Silakan unggah berkas WAV stego terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("audio", file);
    formData.append("key", audioExtractKey.value);

    setButtonLoading(audioExtractBtn, true, "Ekstrak Pesan Audio", "Mengekstrak...");
    try {
      const res = await fetch("/api/audio/extract", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setBadge(audioExtractBadge, "error", "Ekstraksi Gagal");
        showError(audioExtractError, data.error || "Gagal mengekstrak pesan audio.");
        return;
      }

      setBadge(audioExtractBadge, "success", "Berhasil Terverifikasi");
      audioExtractOutput.value = data.message;
      audioExtractMeta.textContent = `${formatBytes(data.payload_bytes)} | ${data.sample_rate} Hz | ${data.channels} ch`;
    } catch {
      setBadge(audioExtractBadge, "error", "Kesalahan Jaringan");
      showError(audioExtractError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(audioExtractBtn, false, "Ekstrak Pesan Audio", "Mengekstrak...");
    }
  });

  sendAudioToExtractBtn.addEventListener("click", async () => {
    if (!state.stegoAudioDataUri) return;
    const file = await dataUriToFile(state.stegoAudioDataUri, "stegolab_audio.wav", "audio/wav");
    audioExtractKey.value = state.lastAudioKey;
    assignFileToInput(audioExtractFile, file);
    switchSubtab("audio", "extract");
  });

  // =====================================================================
  // TAB 4: VIDEO LOSSLESS FRAME LSB
  // =====================================================================
  const loadVideoSampleBtn = document.getElementById("load-video-sample-btn");
  const videoEmbedForm = document.getElementById("video-embed-form");
  const videoEmbedFile = document.getElementById("video-embed-file");
  const videoEmbedFileLabel = document.getElementById("video-embed-file-label");
  const videoCapacityText = document.getElementById("video-capacity-text");
  const videoCapacityBar = document.getElementById("video-capacity-bar");
  const videoMetaInfo = document.getElementById("video-meta-info");
  const videoEmbedMessage = document.getElementById("video-embed-message");
  const videoMessageBytes = document.getElementById("video-message-bytes");
  const videoEmbedEncrypt = document.getElementById("video-embed-encrypt");
  const videoEmbedKey = document.getElementById("video-embed-key");
  const videoEmbedError = document.getElementById("video-embed-error");
  const videoEmbedBtn = document.getElementById("video-embed-btn");

  const videoMetricMse = document.getElementById("video-metric-mse");
  const videoMetricPsnr = document.getElementById("video-metric-psnr");
  const videoMetricFrames = document.getElementById("video-metric-frames");
  const videoMetricCodec = document.getElementById("video-metric-codec");
  const downloadStegoVideoBtn = document.getElementById("download-stego-video-btn");
  const videoResultSummary = document.getElementById("video-result-summary");
  const videoQuickActions = document.getElementById("video-quick-actions");
  const sendVideoToExtractBtn = document.getElementById("send-video-to-extract-btn");

  const videoExtractForm = document.getElementById("video-extract-form");
  const videoExtractFile = document.getElementById("video-extract-file");
  const videoExtractFileLabel = document.getElementById("video-extract-file-label");
  const videoExtractKey = document.getElementById("video-extract-key");
  const videoExtractBtn = document.getElementById("video-extract-btn");
  const videoExtractBadge = document.getElementById("video-extract-badge");
  const videoExtractMeta = document.getElementById("video-extract-meta");
  const videoExtractOutput = document.getElementById("video-extract-output");
  const videoExtractError = document.getElementById("video-extract-error");

  function updateVideoCapacityDisplay() {
    const encryptEnabled = videoEmbedEncrypt.checked;
    videoEmbedKey.required = encryptEnabled;
    renderCapacityMeter({
      rawBytes: utf8Encoder.encode(videoEmbedMessage.value).length,
      encryptEnabled,
      maxBytes: state.videoCapacity ? state.videoCapacity.max_payload_bytes : null,
      barEl: videoCapacityBar,
      textEl: videoCapacityText,
      byteCountEl: videoMessageBytes,
      emptyMsg: "Pilih video dahulu",
    });
  }

  loadVideoSampleBtn.addEventListener("click", async () => {
    hideError(videoEmbedError);
    setButtonLoading(loadVideoSampleBtn, true, "Gunakan Sample Video Langsung", "Membuat...");
    try {
      const res = await fetch("/api/video/sample");
      if (!res.ok) throw new Error("fetch failed");
      const blob = await res.blob();
      const file = new File([blob], "sample_stegolab.avi", { type: "video/x-msvideo" });
      switchSubtab("video", "embed");
      assignFileToInput(videoEmbedFile, file);
    } catch {
      showError(videoEmbedError, "Gagal memuat sample video dari server.");
    } finally {
      setButtonLoading(loadVideoSampleBtn, false, "Gunakan Sample Video Langsung", "Membuat...");
    }
  });

  videoEmbedFile.addEventListener("change", async () => {
    hideError(videoEmbedError);
    const file = videoEmbedFile.files?.[0];
    if (!file) {
      state.videoCapacity = null;
      videoEmbedFileLabel.textContent = 'Klik, seret video (.avi/.mp4), atau klik "Gunakan Sample Video"';
      videoMetaInfo.classList.add("hidden");
      updateVideoCapacityDisplay();
      return;
    }
    if (file.size > MAX_MEDIA_BYTES) {
      showError(videoEmbedError, "Ukuran berkas video melebihi batas maksimal 20 MB.");
      videoEmbedFile.value = "";
      return;
    }

    videoEmbedFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    const formData = new FormData();
    formData.append("video", file);
    videoCapacityText.textContent = "Menganalisis frame...";

    try {
      const res = await fetch("/api/video/capacity", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        state.videoCapacity = null;
        videoMetaInfo.classList.add("hidden");
        showError(videoEmbedError, data.error || "Berkas video tidak valid.");
      } else {
        state.videoCapacity = data;
        videoMetaInfo.textContent = `${data.width}×${data.height} px | ${data.fps} FPS | ${data.frame_count} frame | Kapasitas: ${formatBytes(data.max_payload_bytes)}`;
        videoMetaInfo.classList.remove("hidden");
      }
    } catch {
      state.videoCapacity = null;
      showError(videoEmbedError, "Gagal terhubung ke server.");
    }
    updateVideoCapacityDisplay();
  });

  videoEmbedMessage.addEventListener("input", updateVideoCapacityDisplay);
  videoEmbedEncrypt.addEventListener("change", updateVideoCapacityDisplay);

  videoEmbedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(videoEmbedError);
    const file = videoEmbedFile.files?.[0];
    if (!file) {
      showError(videoEmbedError, "Silakan unggah atau muat sample video terlebih dahulu.");
      return;
    }
    const encryptEnabled = videoEmbedEncrypt.checked;
    const key = videoEmbedKey.value;
    if (encryptEnabled && !key) {
      showError(videoEmbedError, "Kata sandi wajib diisi jika enkripsi AES-256-GCM diaktifkan.");
      return;
    }

    const formData = new FormData();
    formData.append("video", file);
    formData.append("message", videoEmbedMessage.value);
    formData.append("key", key);
    formData.append("encrypt", encryptEnabled ? "true" : "false");

    setButtonLoading(videoEmbedBtn, true, "Sisipkan ke Video Lossless (.avi)", "Mengodekan...");
    try {
      const res = await fetch("/api/video/embed", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(videoEmbedError, data.error || "Gagal menyisipkan pesan ke video.");
        return;
      }

      state.stegoVideoDataUri = data.stego_video;
      state.lastVideoKey = key;

      videoMetricMse.textContent = data.mse;
      videoMetricPsnr.textContent = data.psnr === "Infinity" ? "Infinity" : `${data.psnr} dB`;
      videoMetricFrames.textContent = `${data.modified_frames} / ${data.frame_count}`;
      videoMetricCodec.textContent = data.codec_used;

      videoResultSummary.textContent =
        `Berhasil menyisipkan ${formatBytes(data.payload_bytes)} ke ${data.modified_frames} dari ${data.frame_count} frame ` +
        `(${data.width}×${data.height} @ ${data.fps} FPS) menggunakan codec lossless ${data.codec_used}.`;

      downloadStegoVideoBtn.href = data.stego_video;
      downloadStegoVideoBtn.classList.remove("hidden");
      videoQuickActions.classList.remove("hidden");
    } catch {
      showError(videoEmbedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(videoEmbedBtn, false, "Sisipkan ke Video Lossless (.avi)", "Mengodekan...");
    }
  });

  videoExtractFile.addEventListener("change", () => {
    hideError(videoExtractError);
    const file = videoExtractFile.files?.[0];
    if (!file) {
      videoExtractFileLabel.textContent = "Klik atau seret berkas .avi stego ke sini";
      return;
    }
    if (file.size > MAX_MEDIA_BYTES) {
      showError(videoExtractError, "Ukuran berkas video melebihi batas maksimal 20 MB.");
      videoExtractFile.value = "";
      return;
    }
    videoExtractFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
  });

  videoExtractForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(videoExtractError);
    videoExtractOutput.value = "";
    videoExtractMeta.textContent = "";

    const file = videoExtractFile.files?.[0];
    if (!file) {
      showError(videoExtractError, "Silakan unggah berkas video stego terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("video", file);
    formData.append("key", videoExtractKey.value);

    setButtonLoading(videoExtractBtn, true, "Ekstrak Pesan Video", "Mengekstrak...");
    try {
      const res = await fetch("/api/video/extract", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok || !data.success) {
        setBadge(videoExtractBadge, "error", "Ekstraksi Gagal");
        showError(videoExtractError, data.error || "Gagal mengekstrak pesan video.");
        return;
      }

      setBadge(videoExtractBadge, "success", "Berhasil Terverifikasi");
      videoExtractOutput.value = data.message;
      videoExtractMeta.textContent = `${formatBytes(data.payload_bytes)} | ${data.width}×${data.height} | ${data.frame_count} frame`;
    } catch {
      setBadge(videoExtractBadge, "error", "Kesalahan Jaringan");
      showError(videoExtractError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(videoExtractBtn, false, "Ekstrak Pesan Video", "Mengekstrak...");
    }
  });

  sendVideoToExtractBtn.addEventListener("click", async () => {
    if (!state.stegoVideoDataUri) return;
    const file = await dataUriToFile(state.stegoVideoDataUri, "stegolab_video.avi", "video/x-msvideo");
    videoExtractKey.value = state.lastVideoKey;
    assignFileToInput(videoExtractFile, file);
    switchSubtab("video", "extract");
  });

  // =====================================================================
  // TAB 5: WATERMARKING (PATCHWORK & INVISIBLE LOGO)
  // =====================================================================
  const pwEmbedForm = document.getElementById("pw-embed-form");
  const pwEmbedImage = document.getElementById("pw-embed-image");
  const pwPairsInput = document.getElementById("pw-pairs");
  const pwDeltaInput = document.getElementById("pw-delta");
  const pwEmbedKey = document.getElementById("pw-embed-key");
  const pwEmbedError = document.getElementById("pw-embed-error");
  const pwEmbedBtn = document.getElementById("pw-embed-btn");

  const pwVerifyForm = document.getElementById("pw-verify-form");
  const pwVerifyImage = document.getElementById("pw-verify-image");
  const pwVerifyKey = document.getElementById("pw-verify-key");
  const pwVerifyError = document.getElementById("pw-verify-error");
  const pwVerifyBtn = document.getElementById("pw-verify-btn");

  const pwPsnr = document.getElementById("pw-psnr");
  const pwScore = document.getElementById("pw-score");
  const pwThreshold = document.getElementById("pw-threshold");
  const pwStatusBadge = document.getElementById("pw-status-badge");
  const pwResultImg = document.getElementById("pw-result-img");
  const pwResultPh = document.getElementById("pw-result-ph");
  const pwOverlayImg = document.getElementById("pw-overlay-img");
  const pwOverlayPh = document.getElementById("pw-overlay-ph");
  const pwDownloadBtn = document.getElementById("pw-download-btn");
  const pwSendVerifyBtn = document.getElementById("pw-send-verify-btn");
  const pwSendAttackBtn = document.getElementById("pw-send-attack-btn");

  pwEmbedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(pwEmbedError);
    const file = pwEmbedImage.files?.[0];
    if (!file) {
      showError(pwEmbedError, "Pilih gambar host terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("image", file);
    formData.append("num_pairs", pwPairsInput.value);
    formData.append("delta", pwDeltaInput.value);
    formData.append("key", pwEmbedKey.value);

    setButtonLoading(pwEmbedBtn, true, "Sisipkan Patchwork & Visualisasikan Patch", "Memproses...");
    try {
      const res = await fetch("/api/watermark/patchwork/embed", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(pwEmbedError, data.error || "Gagal menyisipkan Patchwork.");
        return;
      }

      state.lastPatchworkUri = data.watermarked_image;
      state.lastPatchworkKey = pwEmbedKey.value;

      pwPsnr.textContent = data.psnr === "Infinity" ? "Infinity" : `${data.psnr} dB`;
      pwResultImg.src = data.watermarked_image;
      pwResultImg.classList.remove("hidden");
      pwResultPh.classList.add("hidden");

      pwOverlayImg.src = data.patch_overlay;
      pwOverlayImg.classList.remove("hidden");
      pwOverlayPh.classList.add("hidden");

      pwDownloadBtn.href = data.watermarked_image;
      pwDownloadBtn.classList.remove("hidden");
      pwSendVerifyBtn.classList.remove("hidden");
      pwSendAttackBtn.classList.remove("hidden");
    } catch {
      showError(pwEmbedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(pwEmbedBtn, false, "Sisipkan Patchwork & Visualisasikan Patch", "Memproses...");
    }
  });

  pwVerifyForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(pwVerifyError);
    const file = pwVerifyImage.files?.[0];
    if (!file) {
      showError(pwVerifyError, "Pilih gambar uji terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("image", file);
    formData.append("num_pairs", pwPairsInput.value);
    formData.append("delta", pwDeltaInput.value);
    formData.append("key", pwVerifyKey.value);

    setButtonLoading(pwVerifyBtn, true, "Verifikasi Keberadaan Watermark", "Memeriksa...");
    try {
      const res = await fetch("/api/watermark/patchwork/verify", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(pwVerifyError, data.error || "Gagal memverifikasi Patchwork.");
        return;
      }

      pwScore.textContent = data.score;
      pwThreshold.textContent = data.threshold;
      pwOverlayImg.src = data.patch_overlay;
      pwOverlayImg.classList.remove("hidden");
      pwOverlayPh.classList.add("hidden");

      if (data.detected) {
        setBadge(pwStatusBadge, "success", "Terdeteksi");
      } else {
        setBadge(pwStatusBadge, "error", "Tidak Terdeteksi");
      }
    } catch {
      showError(pwVerifyError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(pwVerifyBtn, false, "Verifikasi Keberadaan Watermark", "Memeriksa...");
    }
  });

  pwSendVerifyBtn.addEventListener("click", async () => {
    if (!state.lastPatchworkUri) return;
    const file = await dataUriToFile(state.lastPatchworkUri, "stegolab_patchwork.png", "image/png");
    pwVerifyKey.value = state.lastPatchworkKey;
    assignFileToInput(pwVerifyImage, file);
  });

  pwSendAttackBtn.addEventListener("click", async () => {
    if (!state.lastPatchworkUri) return;
    const file = await dataUriToFile(state.lastPatchworkUri, "stegolab_patchwork.png", "image/png");
    const radio = attackForm.querySelector('input[name="method"][value="patchwork"]');
    if (radio) radio.checked = true;
    attackKeyInput.value = state.lastPatchworkKey;
    assignFileToInput(attackImageInput, file);
    switchTab("attack");
  });

  // Logo Watermark
  const useSampleLogoBtn = document.getElementById("use-sample-logo-btn");
  const logoEmbedForm = document.getElementById("logo-embed-form");
  const logoHostImage = document.getElementById("logo-host-image");
  const logoFileInput = document.getElementById("logo-file-input");
  const sampleLogoThumb = document.getElementById("sample-logo-thumb");
  const logoEmbedKey = document.getElementById("logo-embed-key");
  const logoEmbedError = document.getElementById("logo-embed-error");
  const logoEmbedBtn = document.getElementById("logo-embed-btn");

  const logoExtractForm = document.getElementById("logo-extract-form");
  const logoExtractImage = document.getElementById("logo-extract-image");
  const logoExtractKey = document.getElementById("logo-extract-key");
  const logoUseSampleRef = document.getElementById("logo-use-sample-ref");
  const logoExtractError = document.getElementById("logo-extract-error");
  const logoExtractBtn = document.getElementById("logo-extract-btn");

  const logoPsnr = document.getElementById("logo-psnr");
  const logoBer = document.getElementById("logo-ber");
  const logoNc = document.getElementById("logo-nc");
  const logoHostResult = document.getElementById("logo-host-result");
  const logoHostPh = document.getElementById("logo-host-ph");
  const logoExtractedImg = document.getElementById("logo-extracted-img");
  const logoExtractedPh = document.getElementById("logo-extracted-ph");
  const logoDownloadBtn = document.getElementById("logo-download-btn");
  const logoSendExtractBtn = document.getElementById("logo-send-extract-btn");
  const logoSendAttackBtn = document.getElementById("logo-send-attack-btn");

  useSampleLogoBtn.addEventListener("click", () => {
    logoFileInput.value = "";
    sampleLogoThumb.src = `/api/watermark/logo/sample?t=${Date.now()}`;
    logoUseSampleRef.checked = true;
  });

  logoFileInput.addEventListener("change", () => {
    const f = logoFileInput.files?.[0];
    if (f) {
      const reader = new FileReader();
      reader.onload = (ev) => {
        sampleLogoThumb.src = ev.target.result;
      };
      reader.readAsDataURL(f);
    } else {
      sampleLogoThumb.src = "/api/watermark/logo/sample";
    }
  });

  logoEmbedForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(logoEmbedError);
    const hostFile = logoHostImage.files?.[0];
    if (!hostFile) {
      showError(logoEmbedError, "Pilih gambar host terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("image", hostFile);
    formData.append("key", logoEmbedKey.value);
    if (logoFileInput.files?.[0]) {
      formData.append("logo", logoFileInput.files[0]);
    }

    setButtonLoading(logoEmbedBtn, true, "Sisipkan Logo Watermark", "Memproses...");
    try {
      const res = await fetch("/api/watermark/logo/embed", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(logoEmbedError, data.error || "Gagal menyisipkan logo watermark.");
        return;
      }

      state.lastLogoUri = data.watermarked_image;
      state.lastLogoKey = logoEmbedKey.value;

      logoPsnr.textContent = data.psnr === "Infinity" ? "Infinity" : `${data.psnr} dB`;
      logoHostResult.src = data.watermarked_image;
      logoHostResult.classList.remove("hidden");
      logoHostPh.classList.add("hidden");

      logoDownloadBtn.href = data.watermarked_image;
      logoDownloadBtn.classList.remove("hidden");
      logoSendExtractBtn.classList.remove("hidden");
      logoSendAttackBtn.classList.remove("hidden");
    } catch {
      showError(logoEmbedError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(logoEmbedBtn, false, "Sisipkan Logo Watermark", "Memproses...");
    }
  });

  logoExtractForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(logoExtractError);
    const file = logoExtractImage.files?.[0];
    if (!file) {
      showError(logoExtractError, "Pilih gambar ber-watermark terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("image", file);
    formData.append("key", logoExtractKey.value);
    formData.append("use_sample_ref", logoUseSampleRef.checked ? "true" : "false");

    setButtonLoading(logoExtractBtn, true, "Ekstrak Logo Watermark", "Mengekstrak...");
    try {
      const res = await fetch("/api/watermark/logo/extract", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(logoExtractError, data.error || "Gagal mengekstrak logo.");
        return;
      }

      logoExtractedImg.src = data.logo_image;
      logoExtractedImg.classList.remove("hidden");
      logoExtractedPh.classList.add("hidden");
      logoBer.textContent = data.ber !== null ? data.ber : "—";
      logoNc.textContent = data.nc !== null ? data.nc : "—";
    } catch {
      showError(logoExtractError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(logoExtractBtn, false, "Ekstrak Logo Watermark", "Mengekstrak...");
    }
  });

  logoSendExtractBtn.addEventListener("click", async () => {
    if (!state.lastLogoUri) return;
    const file = await dataUriToFile(state.lastLogoUri, "stegolab_logo_watermark.png", "image/png");
    logoExtractKey.value = state.lastLogoKey;
    assignFileToInput(logoExtractImage, file);
  });

  logoSendAttackBtn.addEventListener("click", async () => {
    if (!state.lastLogoUri) return;
    const file = await dataUriToFile(state.lastLogoUri, "stegolab_logo_watermark.png", "image/png");
    const radio = attackForm.querySelector('input[name="method"][value="logo"]');
    if (radio) radio.checked = true;
    attackKeyInput.value = state.lastLogoKey;
    assignFileToInput(attackImageInput, file);
    switchTab("attack");
  });

  // =====================================================================
  // TAB 6: STEGANALYSIS
  // =====================================================================
  const stegaForm = document.getElementById("steganalysis-form");
  const stegaImageInput = document.getElementById("stega-image");
  const stegaFileLabel = document.getElementById("stega-file-label");
  const stegaError = document.getElementById("stega-error");
  const stegaSubmitBtn = document.getElementById("stega-submit-btn");

  const stegaVerdictCard = document.getElementById("stega-verdict-card");
  const stegaVerdictTitle = document.getElementById("stega-verdict-title");
  const stegaVerdictDesc = document.getElementById("stega-verdict-desc");
  const stegaTopPval = document.getElementById("stega-top-pval");
  const stegaFullPval = document.getElementById("stega-full-pval");
  const stegaTopRatio = document.getElementById("stega-top-ratio");
  const stegaFullRatio = document.getElementById("stega-full-ratio");

  const stegaBpCombined = document.getElementById("stega-bp-combined");
  const stegaBpRed = document.getElementById("stega-bp-red");
  const stegaBpGreen = document.getElementById("stega-bp-green");
  const stegaBpBlue = document.getElementById("stega-bp-blue");

  stegaImageInput.addEventListener("change", () => {
    hideError(stegaError);
    const file = stegaImageInput.files?.[0];
    if (!file) {
      stegaFileLabel.textContent = "Klik atau seret gambar PNG/foto ke sini";
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      showError(stegaError, "Ukuran berkas gambar melebihi batas maksimal 5 MB.");
      stegaImageInput.value = "";
      return;
    }
    stegaFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
  });

  stegaForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(stegaError);
    const file = stegaImageInput.files?.[0];
    if (!file) {
      showError(stegaError, "Pilih gambar yang akan dianalisis terlebih dahulu.");
      return;
    }

    const formData = new FormData();
    formData.append("image", file);

    setButtonLoading(stegaSubmitBtn, true, "Analisis Bit-Plane & Chi-Square PoV", "Menganalisis...");
    try {
      const res = await fetch("/api/steganalysis/analyze", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(stegaError, data.error || "Gagal menganalisis gambar.");
        return;
      }

      stegaTopPval.textContent = data.top_p_value;
      stegaFullPval.textContent = data.full_p_value;
      stegaTopRatio.textContent = data.top_lsb_ratio;
      stegaFullRatio.textContent = data.full_lsb_ratio;

      stegaVerdictTitle.textContent = data.verdict;
      stegaVerdictDesc.textContent = data.explanation;
      stegaVerdictCard.classList.remove("hidden");

      if (data.severity === "danger") {
        stegaVerdictCard.className = "rounded-xl border border-rose-200 bg-rose-50 text-rose-900 p-4 space-y-2";
      } else if (data.severity === "warning") {
        stegaVerdictCard.className = "rounded-xl border border-amber-200 bg-amber-50 text-amber-900 p-4 space-y-2";
      } else {
        stegaVerdictCard.className = "rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-900 p-4 space-y-2";
      }

      const bpPairs = [
        [stegaBpCombined, data.bitplanes.combined],
        [stegaBpRed, data.bitplanes.red],
        [stegaBpGreen, data.bitplanes.green],
        [stegaBpBlue, data.bitplanes.blue],
      ];
      bpPairs.forEach(([imgEl, uri]) => {
        imgEl.src = uri;
        imgEl.classList.remove("hidden");
      });
      document.querySelectorAll(".stega-ph").forEach((el) => el.classList.add("hidden"));
    } catch {
      showError(stegaError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(stegaSubmitBtn, false, "Analisis Bit-Plane & Chi-Square PoV", "Menganalisis...");
    }
  });

  // =====================================================================
  // TAB 7: EXPANDED ROBUSTNESS ATTACK LAB
  // =====================================================================
  const attackForm = document.getElementById("attack-form");
  const attackImageInput = document.getElementById("attack-image");
  const attackFileLabel = document.getElementById("attack-file-label");
  const attackTypeSelect = document.getElementById("attack-type-select");
  const attackParamSlider = document.getElementById("attack-param-slider");
  const attackParamLabel = document.getElementById("attack-param-label");
  const attackParamValue = document.getElementById("attack-param-value");
  const attackParamHints = document.getElementById("attack-param-hints");
  const attackKeyInput = document.getElementById("attack-key");
  const attackError = document.getElementById("attack-error");
  const attackSubmitBtn = document.getElementById("attack-submit-btn");

  const attackMse = document.getElementById("attack-mse");
  const attackPsnr = document.getElementById("attack-psnr");
  const attackSurvivalBadge = document.getElementById("attack-survival-badge");
  const attackBeforePreview = document.getElementById("attack-before-preview");
  const attackBeforePlaceholder = document.getElementById("attack-before-placeholder");
  const attackAfterPreview = document.getElementById("attack-after-preview");
  const attackAfterPlaceholder = document.getElementById("attack-after-placeholder");
  const attackAfterLabel = document.getElementById("attack-after-label");
  const attackResultBox = document.getElementById("attack-result-box");
  const attackLogoPreview = document.getElementById("attack-logo-preview");

  const ATTACK_CONFIGS = {
    jpeg: {
      label: "Kualitas Kompresi JPEG",
      min: 10,
      max: 95,
      value: 70,
      unit: "%",
      hints: ["10 (Agresif)", "50 (Sedang)", "95 (Ringan)"],
    },
    noise: {
      label: "Intensitas Derau Gaussian (Sigma)",
      min: 1,
      max: 25,
      value: 5,
      unit: " σ",
      hints: ["1 (Ringan)", "12 (Sedang)", "25 (Berat)"],
    },
    brightness: {
      label: "Pergeseran Kecerahan (Brightness)",
      min: -50,
      max: 50,
      value: 20,
      unit: "",
      hints: ["-50 (Gelap)", "0 (Netral)", "+50 (Terang)"],
    },
    resize: {
      label: "Skala Pengecilan Lalu Pulihkan (Resize)",
      min: 50,
      max: 95,
      value: 75,
      unit: "%",
      hints: ["50% (Kecil)", "75% (Sedang)", "95% (Hampir Asli)"],
    },
  };

  function syncAttackSliderConfig() {
    const cfg = ATTACK_CONFIGS[attackTypeSelect.value];
    attackParamLabel.textContent = cfg.label;
    attackParamSlider.min = cfg.min;
    attackParamSlider.max = cfg.max;
    attackParamSlider.value = cfg.value;
    attackParamValue.textContent = `${cfg.value}${cfg.unit}`;
    attackParamHints.innerHTML = cfg.hints.map((h) => `<span>${h}</span>`).join("");
  }

  attackTypeSelect.addEventListener("change", syncAttackSliderConfig);
  attackParamSlider.addEventListener("input", () => {
    const cfg = ATTACK_CONFIGS[attackTypeSelect.value];
    const val = Number(attackParamSlider.value);
    const prefix = attackTypeSelect.value === "brightness" && val > 0 ? "+" : "";
    attackParamValue.textContent = `${prefix}${val}${cfg.unit}`;
  });

  attackImageInput.addEventListener("change", () => {
    hideError(attackError);
    const file = attackImageInput.files?.[0];
    if (!file) {
      attackFileLabel.textContent = "Klik atau seret gambar uji ke sini";
      previewFileOnImg(null, attackBeforePreview, attackBeforePlaceholder);
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      showError(attackError, "Ukuran berkas gambar melebihi batas maksimal 5 MB.");
      attackImageInput.value = "";
      return;
    }
    attackFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
    previewFileOnImg(file, attackBeforePreview, attackBeforePlaceholder);
  });

  attackForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError(attackError);
    attackLogoPreview.classList.add("hidden");

    const file = attackImageInput.files?.[0];
    if (!file) {
      showError(attackError, "Silakan unggah gambar uji terlebih dahulu.");
      return;
    }

    const attackType = attackTypeSelect.value;
    const method = attackForm.querySelector('input[name="method"]:checked')?.value || "lsb";
    const param = attackParamSlider.value;
    const key = attackKeyInput.value;

    if (method === "patchwork" && !key) {
      showError(attackError, "Kunci wajib diisi untuk menguji metode Patchwork.");
      return;
    }

    const formData = new FormData();
    formData.append("image", file);
    formData.append("attack_type", attackType);
    formData.append("method", method);
    formData.append("param", param);
    formData.append("key", key);
    formData.append("use_sample_ref", "true");

    setButtonLoading(attackSubmitBtn, true, "Jalankan Serangan & Uji Robustness", "Mensimulasikan...");

    try {
      const res = await fetch("/api/attack/run", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showError(attackError, data.error || "Gagal menjalankan simulasi serangan.");
        return;
      }

      attackMse.textContent = data.mse;
      attackPsnr.textContent = data.psnr === "Infinity" ? "Infinity" : `${data.psnr} dB`;
      attackAfterLabel.textContent = `Hasil Degradasi (${data.attack_type.toUpperCase()} = ${data.param})`;
      attackAfterPreview.src = data.degraded_image;
      attackAfterPreview.classList.remove("hidden");
      attackAfterPlaceholder.classList.add("hidden");

      if (data.survived) {
        setBadge(attackSurvivalBadge, "success", "Bertahan (Survive)");
        attackResultBox.className =
          "flex-1 w-full rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-base font-mono text-emerald-900 min-h-[84px] whitespace-pre-wrap";
      } else {
        setBadge(attackSurvivalBadge, "error", "Rusak / Gagal");
        attackResultBox.className =
          "flex-1 w-full rounded-xl border border-rose-200 bg-rose-50 p-4 text-base font-mono text-rose-800 min-h-[84px]";
      }

      if (method === "patchwork") {
        attackResultBox.textContent =
          `Patchwork Score: ${data.score} (Threshold: ${data.threshold}) — ` +
          (data.detected ? "Watermark TERDETEKSI." : "Watermark TIDAK terdeteksi.");
      } else if (method === "logo") {
        attackLogoPreview.src = data.logo_image;
        attackLogoPreview.classList.remove("hidden");
        attackResultBox.textContent =
          `Logo 48×48 diekstrak | BER: ${data.ber ?? "—"} | NC: ${data.nc ?? "—"}` +
          (data.survived ? " (Logo masih dapat dikenali)" : " (Degradasi berat)");
      } else {
        attackResultBox.textContent = data.survived
          ? data.extracted_message
          : data.error || "Pesan gagal diekstrak akibat distorsi serangan.";
      }
    } catch {
      showError(attackError, "Gagal terhubung ke server.");
    } finally {
      setButtonLoading(attackSubmitBtn, false, "Jalankan Serangan & Uji Robustness", "Mensimulasikan...");
    }
  });
})();
