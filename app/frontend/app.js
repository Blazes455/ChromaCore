// ChromaCore Refactored Frontend Controller

const CHANNEL_ORDERS = ["RGB", "GRB", "BRG", "RBG", "GBR", "BGR"];

const state = {
  ws: null,
  rgb: null,
  devices: [],
  presets: [],
  config: null,
  overrideSources: {},
  audioDevices: [],
  audioLevel: { level: 0, bass: 0, beat: false, active: false },
  activeCategory: "anime",
  expandedDevices: new Set(),
  lastStats: null,
  lastDeviceSig: "",
  lastActivePresetId: undefined,
  confirmResetArmed: false,
};

function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function rgbToHex(r, g, b) {
  return (
    "#" +
    [r, g, b]
      .map((v) => {
        const h = Math.max(0, Math.min(255, Math.round(Number(v) || 0))).toString(16);
        return h.length === 1 ? "0" + h : h;
      })
      .join("")
      .toUpperCase()
  );
}

function hexToRgb(hex) {
  let clean = String(hex || "").trim().replace("#", "");
  if (clean.length === 3) {
    clean = clean.split("").map((c) => c + c).join("");
  }
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return null;
  const num = parseInt(clean, 16);
  return {
    r: (num >> 16) & 255,
    g: (num >> 8) & 255,
    b: num & 255,
  };
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

function sendWsOrRest(action, payload, restFallback) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify({ action, ...payload }));
  } else if (restFallback) {
    restFallback().catch((err) => console.error(err));
  }
}

function applyDynamicAccent(colorObj) {
  const uiCfg = (state.config && state.config.ui) || { dynamic_accent: true };
  let r = 255;
  let g = 36;
  let b = 56;
  if (uiCfg.dynamic_accent && state.rgb && state.rgb.power && colorObj) {
    r = Number(colorObj.r ?? 255);
    g = Number(colorObj.g ?? 36);
    b = Number(colorObj.b ?? 56);
    // Keep very dark colors readable in UI borders
    if (r + g + b < 45) {
      r = 120;
      g = 135;
      b = 175;
    }
  }
  const root = document.documentElement;
  root.style.setProperty("--accent-r", String(Math.round(r)));
  root.style.setProperty("--accent-g", String(Math.round(g)));
  root.style.setProperty("--accent-b", String(Math.round(b)));
  root.style.setProperty("--accent-hex", rgbToHex(r, g, b));
}

function renderBranding() {
  if (!state.config) return;
  const ui = state.config.ui || {};
  document.getElementById("ui-app-title").textContent = ui.app_title || "ChromaCore";
  document.getElementById("ui-app-subtitle").textContent = ui.app_subtitle || "Universal RGB & Hardware Monitor";
  document.title = `${ui.app_title || "ChromaCore"} — ${ui.app_subtitle || "RGB & Telemetry"}`;

  const slot = document.getElementById("emblem-slot");
  const imgBa = document.getElementById("emblem-blood-angels");
  const svgPrism = document.getElementById("emblem-prism");
  const emblem = ui.emblem || "blood_angels";

  if (emblem === "none") {
    slot.classList.add("hidden");
  } else if (emblem === "prism") {
    slot.classList.remove("hidden");
    imgBa.classList.add("hidden");
    svgPrism.classList.remove("hidden");
  } else {
    slot.classList.remove("hidden");
    imgBa.classList.remove("hidden");
    svgPrism.classList.add("hidden");
  }

  const telemetryCol = document.getElementById("telemetry-column");
  const grid = document.getElementById("dashboard-grid");
  if (ui.show_telemetry === false) {
    telemetryCol.classList.add("hidden");
    grid.classList.add("no-telemetry");
  } else {
    telemetryCol.classList.remove("hidden");
    grid.classList.remove("no-telemetry");
  }
}

function renderStatusBadges() {
  const rgb = state.rgb || {};
  const b = rgb.backends || {};

  const badgeOrgb = document.getElementById("badge-openrgb");
  const orgbText = document.getElementById("badge-openrgb-text");
  badgeOrgb.classList.toggle("connected", Boolean(b.openrgb_connected));
  orgbText.textContent = b.openrgb_connected
    ? `OpenRGB • ${b.openrgb_led_count || 0} LEDs`
    : "OpenRGB • Offline";

  const badgeSs = document.getElementById("badge-steelseries");
  const ssText = document.getElementById("badge-steelseries-text");
  badgeSs.classList.toggle("connected", Boolean(b.steelseries_connected));
  ssText.textContent = b.steelseries_connected ? "SteelSeries • Ready" : "SteelSeries • Offline";

  const badgeTel = document.getElementById("badge-telemetry");
  const telText = document.getElementById("badge-telemetry-text");
  const wsOpen = state.ws && state.ws.readyState === WebSocket.OPEN;
  badgeTel.classList.toggle("connected", wsOpen || Boolean(state.lastStats));
  const src = state.lastStats && state.lastStats.telemetry_source;
  telText.textContent = src === "mock" ? "Telemetry • Simulated" : src === "lhm" ? "Telemetry • LHM" : "Telemetry • OS";

  const badgeMock = document.getElementById("badge-mock");
  const isMock = Boolean(b.mock || (state.overrideSources && state.overrideSources.mock_mode));
  badgeMock.classList.toggle("hidden", !isMock);
}

function renderTelemetry(stats) {
  if (!stats) return;
  state.lastStats = stats;

  const chip = document.getElementById("telemetry-source-chip");
  chip.textContent = stats.telemetry_source === "mock" ? "SIMULATED" : stats.lhm_available ? "LHM LIVE" : "OS LIVE";

  const gpu = stats.gpu || {};
  document.getElementById("gpu-name").textContent = gpu.name || "GPU";
  const temp = gpu.temp_core ?? stats.primary_temp;
  document.getElementById("gpu-temp-val").textContent = temp != null ? Math.round(temp) : "--";

  const tempCircle = document.getElementById("gpu-temp-circle");
  if (temp != null) {
    const pct = Math.max(0, Math.min(100, ((temp - 30) / 65) * 100));
    tempCircle.style.strokeDashoffset = String(301.6 - 301.6 * (pct / 100));
    tempCircle.style.stroke = temp < 52 ? "#00e5ff" : temp < 72 ? "#f59e0b" : "#ef4444";
  }

  document.getElementById("gpu-hotspot-val").textContent = gpu.temp_hotspot != null ? `${gpu.temp_hotspot.toFixed(1)} °C` : "N/A";
  document.getElementById("gpu-mem-val").textContent = gpu.temp_memory != null ? `${gpu.temp_memory.toFixed(1)} °C` : "N/A";
  document.getElementById("gpu-power-val").textContent = `${gpu.power_watts || 0} W`;
  document.getElementById("gpu-clock-val").textContent = `${gpu.clock_core || 0} MHz`;
  document.getElementById("gpu-fan-rpm").textContent = gpu.fan_rpm > 0 ? `${gpu.fan_rpm} RPM` : "0 RPM (Zero-RPM)";

  const vramUsed = ((gpu.vram_used_mb || 0) / 1024).toFixed(1);
  const vramTotal = ((gpu.vram_total_mb || 0) / 1024).toFixed(1);
  const vramPct = gpu.vram_percent || 0;
  document.getElementById("vram-fill").style.width = `${vramPct}%`;
  document.getElementById("vram-text").textContent = gpu.vram_total_mb ? `${vramUsed} / ${vramTotal} GB (${vramPct}%)` : "N/A";

  const cpu = stats.cpu || {};
  document.getElementById("cpu-name").textContent = cpu.name || "CPU";
  document.getElementById("cpu-temp-badge").textContent = cpu.temp != null ? `${cpu.temp.toFixed(1)} °C` : "CPU";
  const cpuLoad = cpu.load || 0;
  document.getElementById("cpu-load-fill").style.width = `${cpuLoad}%`;
  document.getElementById("cpu-load-text").textContent = `${cpuLoad}%`;

  const threadGrid = document.getElementById("thread-grid");
  const coreLoads = cpu.core_loads || [];
  if (threadGrid.children.length !== coreLoads.length) {
    threadGrid.innerHTML = "";
    coreLoads.forEach((_, idx) => {
      const cell = document.createElement("div");
      cell.className = "thread-cell";
      const lbl = document.createElement("span");
      lbl.className = "thread-num";
      lbl.textContent = `T${idx + 1}`;
      const fill = document.createElement("div");
      fill.className = "thread-fill";
      fill.id = `thread-fill-${idx}`;
      cell.appendChild(lbl);
      cell.appendChild(fill);
      threadGrid.appendChild(cell);
    });
  }
  coreLoads.forEach((v, idx) => {
    const el = document.getElementById(`thread-fill-${idx}`);
    if (el) el.style.height = `${v}%`;
  });

  const ram = stats.ram || {};
  document.getElementById("ram-fill").style.width = `${ram.percent || 0}%`;
  document.getElementById("ram-text").textContent = `${ram.used_gb || 0} / ${ram.total_gb || 0} GB (${ram.percent || 0}%)`;

  const mobo = stats.motherboard || {};
  const cooler = stats.cooler || {};
  document.getElementById("mobo-name").textContent = mobo.name || "Motherboard";
  document.getElementById("cooler-status-badge").textContent = cooler.status || "Active";
  document.getElementById("cooler-name").textContent = cooler.name || "System Cooling";

  const fanList = document.getElementById("fan-list");
  const fans = mobo.fans || [];
  fanList.innerHTML = "";
  if (fans.length === 0) {
    const empty = document.createElement("div");
    empty.className = "muted-small";
    empty.textContent = "No motherboard fan sensors reported.";
    fanList.appendChild(empty);
  } else {
    fans.forEach((f) => {
      const row = document.createElement("div");
      row.className = "fan-item";
      const n = document.createElement("span");
      n.textContent = f.name;
      const r = document.createElement("span");
      r.className = "mono";
      r.textContent = `${f.rpm} RPM`;
      row.appendChild(n);
      row.appendChild(r);
      fanList.appendChild(row);
    });
  }

  const thermalLive = document.getElementById("thermal-live-temp");
  if (thermalLive && state.rgb) {
    const src = (state.rgb.thermal && state.rgb.thermal.sensor_source) || "auto";
    let t = stats.primary_temp;
    if (src === "gpu_core") t = gpu.temp_core ?? stats.primary_temp;
    else if (src === "gpu_hotspot") t = gpu.temp_hotspot ?? gpu.temp_core ?? stats.primary_temp;
    else if (src === "cpu_package") t = cpu.temp ?? stats.primary_temp;
    thermalLive.textContent = t != null ? `${Number(t).toFixed(1)} °C` : "-- °C";
  }
}

function renderRGBControls() {
  const rgb = state.rgb;
  if (!rgb) return;

  const powerToggle = document.getElementById("master-power-toggle");
  const powerLabel = document.getElementById("master-power-label");
  powerToggle.checked = Boolean(rgb.power);
  powerLabel.textContent = rgb.power ? "RGB ON" : "RGB OFF";

  document.getElementById("sync-all-toggle").checked = Boolean(rgb.sync_all);

  // Active preset chip
  const chip = document.getElementById("active-preset-chip");
  const matchedPreset = state.presets.find((p) => p.id === rgb.active_preset_id);
  chip.textContent = matchedPreset ? matchedPreset.name : "Custom Lighting";

  // Mode pills
  const mode = rgb.mode || "static";
  document.querySelectorAll("#master-mode-pills .mode-pill").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === mode);
  });

  // Colors
  const c1 = rgb.color || { r: 255, g: 0, b: 0 };
  const hex1 = rgbToHex(c1.r, c1.g, c1.b);
  const wheel1 = document.getElementById("primary-color-wheel");
  const hexInput1 = document.getElementById("primary-hex-input");
  if (document.activeElement !== wheel1) wheel1.value = hex1.toLowerCase();
  if (document.activeElement !== hexInput1) hexInput1.value = hex1;

  document.getElementById("slider-r").value = c1.r;
  document.getElementById("slider-g").value = c1.g;
  document.getElementById("slider-b").value = c1.b;
  document.getElementById("val-r").textContent = c1.r;
  document.getElementById("val-g").textContent = c1.g;
  document.getElementById("val-b").textContent = c1.b;

  const c2 = rgb.secondary_color || { r: 123, g: 44, b: 191 };
  const hex2 = rgbToHex(c2.r, c2.g, c2.b);
  const wheel2 = document.getElementById("secondary-color-wheel");
  const hexInput2 = document.getElementById("secondary-hex-input");
  if (document.activeElement !== wheel2) wheel2.value = hex2.toLowerCase();
  if (document.activeElement !== hexInput2) hexInput2.value = hex2;

  const secBox = document.getElementById("secondary-color-box");
  const audioPalette = (rgb.audio && rgb.audio.palette_mode) || "single";
  const showSecondary = mode === "split" || (mode === "audio" && audioPalette === "dual");
  secBox.classList.toggle("dimmed", !showSecondary);

  // Brightness & Speed
  document.getElementById("slider-brightness").value = rgb.brightness ?? 100;
  document.getElementById("brightness-val").textContent = `${rgb.brightness ?? 100}%`;
  document.getElementById("slider-speed").value = rgb.speed ?? 50;
  document.getElementById("speed-val").textContent = `${rgb.speed ?? 50}%`;
  document.getElementById("speed-block").classList.toggle("dimmed", mode === "static" || mode === "thermal");

  // Contextual Panels
  document.getElementById("panel-thermal").classList.toggle("hidden", mode !== "thermal");
  document.getElementById("panel-audio").classList.toggle("hidden", mode !== "audio");

  const t = rgb.thermal || {};
  const tSrc = document.getElementById("thermal-sensor-source");
  if (document.activeElement !== tSrc) tSrc.value = t.sensor_source || "auto";
  const tLow = document.getElementById("thermal-low");
  const tMid = document.getElementById("thermal-mid");
  const tHigh = document.getElementById("thermal-high");
  if (document.activeElement !== tLow) tLow.value = t.low_temp ?? 40;
  if (document.activeElement !== tMid) tMid.value = t.mid_temp ?? 65;
  if (document.activeElement !== tHigh) tHigh.value = t.high_temp ?? 80;

  const a = rgb.audio || {};
  const aPal = document.getElementById("audio-palette-mode");
  if (document.activeElement !== aPal) aPal.value = a.palette_mode || "single";
  document.getElementById("audio-sensitivity").value = a.sensitivity ?? 1.2;
  document.getElementById("audio-sens-val").textContent = `${Number(a.sensitivity ?? 1.2).toFixed(1)}x`;
  document.getElementById("audio-smoothing").value = a.smoothing ?? 0.35;
  document.getElementById("audio-smooth-val").textContent = Number(a.smoothing ?? 0.35).toFixed(2);
  document.getElementById("audio-silence").value = a.silence_threshold ?? 0.04;
  document.getElementById("audio-silence-val").textContent = Number(a.silence_threshold ?? 0.04).toFixed(2);
  document.getElementById("audio-idle-brightness").value = a.idle_brightness ?? 25;
  document.getElementById("audio-idle-val").textContent = `${a.idle_brightness ?? 25}%`;

  // Dynamic UI accent mirrors active primary or live animated device color
  let accentColor = c1;
  if (mode === "rainbow" || mode === "thermal" || mode === "audio") {
    const firstActive = state.devices.find((d) => d.override && d.override.enabled && d.live_color);
    if (firstActive) accentColor = firstActive.live_color;
  }
  applyDynamicAccent(accentColor);
}

function renderAudioMeter() {
  const a = state.audioLevel || {};
  const bassPct = Math.round(Math.max(0, Math.min(1, a.bass || 0)) * 100);
  const lvlPct = Math.round(Math.max(0, Math.min(1, a.level || 0)) * 100);
  document.getElementById("audio-bass-bar").style.width = `${bassPct}%`;
  document.getElementById("audio-level-bar").style.width = `${lvlPct}%`;
  document.getElementById("audio-beat-led").classList.toggle("lit", Boolean(a.beat));
}

function renderAudioDeviceDropdowns() {
  const selects = [
    document.getElementById("audio-device-select"),
    document.getElementById("cfg-audio-device"),
  ];
  const selectedId = (state.config && state.config.audio && state.config.audio.device_id) || state.audioLevel.device_id || "default";
  selects.forEach((sel) => {
    if (!sel) return;
    sel.innerHTML = "";
    (state.audioDevices || []).forEach((d) => {
      const opt = document.createElement("option");
      opt.value = d.id;
      opt.textContent = d.name;
      sel.appendChild(opt);
    });
    sel.value = selectedId;
  });
}

function updateDeviceLiveSwatchesOnly() {
  (state.devices || []).forEach((dev) => {
    const sw = document.querySelector(`[data-device-swatch="${CSS.escape(dev.id)}"]`);
    if (!sw) return;
    const lc = dev.live_color || { r: 0, g: 0, b: 0 };
    const hex = rgbToHex(lc.r, lc.g, lc.b);
    const enabled = dev.override ? dev.override.enabled : true;
    sw.style.backgroundColor = enabled ? hex : "#1e2433";
    sw.style.boxShadow = enabled ? `0 0 12px ${hex}` : "none";
  });
}

function computeDeviceSig(devices) {
  return JSON.stringify(
    (devices || []).map((d) => ({
      id: d.id,
      connected: d.connected,
      override: d.override,
      sync: state.rgb ? state.rgb.sync_all : true,
    }))
  );
}

function renderDevices() {
  const grid = document.getElementById("devices-grid");
  const countLabel = document.getElementById("device-count-label");
  const devices = state.devices || [];
  countLabel.textContent = `${devices.length} device${devices.length === 1 ? "" : "s"}`;

  // Preserve open inputs without clobbering user typing while telemetry streams
  const activeEl = document.activeElement;
  if (activeEl && grid.contains(activeEl) && ["INPUT", "SELECT"].includes(activeEl.tagName)) {
    updateDeviceLiveSwatchesOnly();
    return;
  }

  state.lastDeviceSig = computeDeviceSig(devices);
  grid.innerHTML = "";
  if (devices.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted-small";
    empty.textContent = "No RGB hardware detected yet. Ensure OpenRGB or SteelSeries GG is running, or start with --mock.";
    grid.appendChild(empty);
    return;
  }

  devices.forEach((dev) => {
    const ov = dev.override || {};
    const lc = dev.live_color || { r: 0, g: 0, b: 0 };
    const liveHex = rgbToHex(lc.r, lc.g, lc.b);
    const isExpanded = state.expandedDevices.has(dev.id);
    const isCustomMode = !ov.follow_master || !(state.rgb && state.rgb.sync_all);

    const card = document.createElement("div");
    card.className = `device-card${ov.enabled ? "" : " excluded"}${!ov.follow_master ? " custom-active" : ""}`;

    const top = document.createElement("div");
    top.className = "device-top";

    const ident = document.createElement("div");
    ident.className = "device-identity";

    const swatch = document.createElement("span");
    swatch.className = "live-swatch";
    swatch.setAttribute("data-device-swatch", dev.id);
    swatch.style.backgroundColor = ov.enabled ? liveHex : "#1e2433";
    swatch.style.boxShadow = ov.enabled ? `0 0 12px ${liveHex}` : "none";

    const nameBox = document.createElement("div");
    nameBox.style.minWidth = "0";
    const nameEl = document.createElement("h4");
    nameEl.className = "device-name";
    nameEl.textContent = ov.alias || dev.name;
    const metaEl = document.createElement("div");
    metaEl.className = "device-meta";
    metaEl.textContent = `${dev.vendor} • ${dev.device_type} • ${dev.led_count || 0} LEDs`;
    nameBox.appendChild(nameEl);
    nameBox.appendChild(metaEl);

    ident.appendChild(swatch);
    ident.appendChild(nameBox);

    const includeToggle = document.createElement("label");
    includeToggle.className = "inline-toggle";
    includeToggle.title = "Include or exclude this device from ChromaCore control";
    const includeCb = document.createElement("input");
    includeCb.type = "checkbox";
    includeCb.checked = ov.enabled !== false;
    includeCb.addEventListener("change", () => {
      pushDeviceOverride(dev.id, { enabled: includeCb.checked });
    });
    const track = document.createElement("span");
    track.className = "switch-track small";
    includeToggle.appendChild(includeCb);
    includeToggle.appendChild(track);

    top.appendChild(ident);
    top.appendChild(includeToggle);
    card.appendChild(top);

    const badges = document.createElement("div");
    badges.className = "device-badges";
    const addBadge = (txt, accent = false) => {
      const b = document.createElement("span");
      b.className = `mini-pill${accent ? " accent" : ""}`;
      b.textContent = txt;
      badges.appendChild(b);
    };
    addBadge(dev.backend.toUpperCase());
    addBadge(`Group ${ov.split_group || "A"}`);
    if (ov.channel_order && ov.channel_order !== "RGB") addBadge(ov.channel_order);
    if ((ov.brightness_scale ?? 100) < 100) addBadge(`Cap ${ov.brightness_scale}%`);
    if (!ov.enabled) {
      addBadge("Excluded (Vendor App)");
    } else if (!ov.follow_master) {
      addBadge(`Custom: ${ov.mode}`, true);
    } else {
      addBadge("Master Sync");
    }
    card.appendChild(badges);

    const actionsBar = document.createElement("div");
    actionsBar.className = "device-actions-bar";
    const zonesTxt = document.createElement("span");
    zonesTxt.className = "muted-small";
    zonesTxt.textContent = `${(dev.zones || []).length} zone(s)`;

    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = "btn btn-sm btn-ghost";
    expandBtn.textContent = isExpanded ? "Hide Overrides" : "Overrides";
    expandBtn.addEventListener("click", () => {
      if (state.expandedDevices.has(dev.id)) {
        state.expandedDevices.delete(dev.id);
      } else {
        state.expandedDevices.add(dev.id);
      }
      renderDevices();
    });
    actionsBar.appendChild(zonesTxt);
    actionsBar.appendChild(expandBtn);
    card.appendChild(actionsBar);

    if (isExpanded) {
      const body = document.createElement("div");
      body.className = "device-override-body";

      // Custom alias
      const aliasField = document.createElement("label");
      aliasField.className = "field";
      aliasField.innerHTML = "<span>Custom Alias</span>";
      const aliasInput = document.createElement("input");
      aliasInput.type = "text";
      aliasInput.placeholder = dev.name;
      aliasInput.value = ov.alias || "";
      aliasInput.addEventListener("change", () => {
        pushDeviceOverride(dev.id, { alias: aliasInput.value.trim() });
      });
      aliasField.appendChild(aliasInput);
      body.appendChild(aliasField);

      // Follow Master vs Custom Override
      const followRow = document.createElement("div");
      followRow.className = "ov-row-2";

      const followWrap = document.createElement("div");
      followWrap.className = "field";
      followWrap.innerHTML = "<span>Control Source</span>";
      const followSeg = document.createElement("div");
      followSeg.className = "segmented";
      const btnFollow = document.createElement("button");
      btnFollow.type = "button";
      btnFollow.textContent = "Master";
      btnFollow.className = ov.follow_master ? "active" : "";
      btnFollow.addEventListener("click", () => pushDeviceOverride(dev.id, { follow_master: true }));
      const btnCustom = document.createElement("button");
      btnCustom.type = "button";
      btnCustom.textContent = "Custom";
      btnCustom.className = !ov.follow_master ? "active" : "";
      btnCustom.addEventListener("click", () => pushDeviceOverride(dev.id, { follow_master: false }));
      followSeg.appendChild(btnFollow);
      followSeg.appendChild(btnCustom);
      followWrap.appendChild(followSeg);

      const groupWrap = document.createElement("div");
      groupWrap.className = "field";
      groupWrap.innerHTML = "<span>Split Group</span>";
      const groupSeg = document.createElement("div");
      groupSeg.className = "segmented";
      ["A", "B"].forEach((g) => {
        const gb = document.createElement("button");
        gb.type = "button";
        gb.textContent = `Group ${g}`;
        gb.className = (ov.split_group || "A") === g ? "active" : "";
        gb.addEventListener("click", () => pushDeviceOverride(dev.id, { split_group: g }));
        groupSeg.appendChild(gb);
      });
      groupWrap.appendChild(groupSeg);

      followRow.appendChild(followWrap);
      followRow.appendChild(groupWrap);
      body.appendChild(followRow);

      // Per-device custom mode/color/brightness/speed when Custom Override is active
      if (isCustomMode) {
        const customRow = document.createElement("div");
        customRow.className = "ov-row-2";

        const modeField = document.createElement("label");
        modeField.className = "field";
        modeField.innerHTML = "<span>Device Mode</span>";
        const modeSel = document.createElement("select");
        ["static", "breathing", "rainbow", "thermal", "split", "audio", "off"].forEach((m) => {
          const opt = document.createElement("option");
          opt.value = m;
          opt.textContent = m.charAt(0).toUpperCase() + m.slice(1);
          modeSel.appendChild(opt);
        });
        modeSel.value = ov.mode || "static";
        modeSel.addEventListener("change", () => {
          pushDeviceOverride(dev.id, { follow_master: false, mode: modeSel.value });
        });
        modeField.appendChild(modeSel);

        const colField = document.createElement("label");
        colField.className = "field";
        colField.innerHTML = "<span>Device Color</span>";
        const colWrap = document.createElement("div");
        colWrap.className = "color-hex-group";
        const dc = ov.color || { r: 255, g: 0, b: 0 };
        const wheel = document.createElement("input");
        wheel.type = "color";
        wheel.className = "native-color-input";
        wheel.value = rgbToHex(dc.r, dc.g, dc.b).toLowerCase();
        wheel.addEventListener("input", () => {
          const parsed = hexToRgb(wheel.value);
          if (parsed) pushDeviceOverride(dev.id, { follow_master: false, color: parsed });
        });
        const hexSpan = document.createElement("span");
        hexSpan.className = "mono muted-small";
        hexSpan.textContent = rgbToHex(dc.r, dc.g, dc.b);
        colWrap.appendChild(wheel);
        colWrap.appendChild(hexSpan);
        colField.appendChild(colWrap);

        customRow.appendChild(modeField);
        customRow.appendChild(colField);
        body.appendChild(customRow);

        const bsRow = document.createElement("div");
        bsRow.className = "ov-row-2";
        const dbField = document.createElement("label");
        dbField.className = "field";
        dbField.innerHTML = `<span>Device Brightness (<span class="mono">${ov.brightness ?? 100}%</span>)</span>`;
        const dbSlider = document.createElement("input");
        dbSlider.type = "range";
        dbSlider.min = "0";
        dbSlider.max = "100";
        dbSlider.value = ov.brightness ?? 100;
        dbSlider.addEventListener("input", () => {
          pushDeviceOverride(dev.id, { follow_master: false, brightness: Number(dbSlider.value) });
        });
        dbField.appendChild(dbSlider);

        const dsField = document.createElement("label");
        dsField.className = "field";
        dsField.innerHTML = `<span>Device Speed (<span class="mono">${ov.speed ?? 50}%</span>)</span>`;
        const dsSlider = document.createElement("input");
        dsSlider.type = "range";
        dsSlider.min = "1";
        dsSlider.max = "100";
        dsSlider.value = ov.speed ?? 50;
        dsSlider.addEventListener("input", () => {
          pushDeviceOverride(dev.id, { follow_master: false, speed: Number(dsSlider.value) });
        });
        dsField.appendChild(dsSlider);

        bsRow.appendChild(dbField);
        bsRow.appendChild(dsField);
        body.appendChild(bsRow);
      }

      // Brightness Cap (%)
      const capField = document.createElement("label");
      capField.className = "field";
      capField.innerHTML = `<span>Brightness Cap (<span class="mono">${ov.brightness_scale ?? 100}%</span>)</span>`;
      const capSlider = document.createElement("input");
      capSlider.type = "range";
      capSlider.min = "0";
      capSlider.max = "100";
      capSlider.value = ov.brightness_scale ?? 100;
      capSlider.addEventListener("input", () => {
        pushDeviceOverride(dev.id, { brightness_scale: Number(capSlider.value) });
      });
      capField.appendChild(capSlider);
      body.appendChild(capField);

      // Channel Order + OpenRGB Mode
      const hwRow = document.createElement("div");
      hwRow.className = "ov-row-2";

      const chField = document.createElement("label");
      chField.className = "field";
      chField.innerHTML = "<span>Channel Byte Order</span>";
      const chSel = document.createElement("select");
      CHANNEL_ORDERS.forEach((ord) => {
        const opt = document.createElement("option");
        opt.value = ord;
        opt.textContent = ord;
        chSel.appendChild(opt);
      });
      chSel.value = ov.channel_order || "RGB";
      chSel.addEventListener("change", () => pushDeviceOverride(dev.id, { channel_order: chSel.value }));
      chField.appendChild(chSel);
      hwRow.appendChild(chField);

      if (dev.backend === "openrgb") {
        const omField = document.createElement("label");
        omField.className = "field";
        omField.innerHTML = "<span>OpenRGB Mode</span>";
        const omSel = document.createElement("select");
        const modeChoices = ["auto", ...(dev.available_modes || []).filter((m) => m.toLowerCase() !== "auto")];
        modeChoices.forEach((m) => {
          const opt = document.createElement("option");
          opt.value = m;
          opt.textContent = m === "auto" ? "Auto (Direct/Static)" : m;
          omSel.appendChild(opt);
        });
        omSel.value = ov.openrgb_mode || "auto";
        omSel.addEventListener("change", () => pushDeviceOverride(dev.id, { openrgb_mode: omSel.value }));
        omField.appendChild(omSel);
        hwRow.appendChild(omField);
      }

      body.appendChild(hwRow);

      // Reset button
      const resetRow = document.createElement("div");
      resetRow.className = "action-row space-between";
      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "btn btn-sm btn-ghost";
      resetBtn.textContent = "Reset Device Overrides";
      resetBtn.addEventListener("click", () => {
        sendWsOrRest(
          "reset_device_override",
          { device_id: dev.id },
          () => apiJson(`/api/devices/${encodeURIComponent(dev.id)}/override`, { method: "DELETE" }).then((r) => {
            refreshDevicesAndPresets();
            return r;
          })
        );
      });
      resetRow.appendChild(resetBtn);
      body.appendChild(resetRow);

      card.appendChild(body);
    }

    grid.appendChild(card);
  });
}

function renderPresets() {
  const presets = state.presets || [];
  const counts = { anime: 0, warhammer_40k: 0, custom: 0 };
  presets.forEach((p) => {
    if (counts[p.category] !== undefined) counts[p.category] += 1;
  });
  document.getElementById("count-anime").textContent = counts.anime;
  document.getElementById("count-40k").textContent = counts.warhammer_40k;
  document.getElementById("count-custom").textContent = counts.custom;

  document.querySelectorAll("#preset-tabs .tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.category === state.activeCategory);
  });

  const query = document.getElementById("preset-search").value.trim().toLowerCase();
  const filtered = presets.filter((p) => {
    if (p.category !== state.activeCategory) return false;
    if (!query) return true;
    return (
      (p.name || "").toLowerCase().includes(query) ||
      (p.subtitle || "").toLowerCase().includes(query) ||
      (p.description || "").toLowerCase().includes(query)
    );
  });

  const grid = document.getElementById("presets-grid");
  grid.innerHTML = "";
  if (filtered.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted-small";
    empty.textContent =
      state.activeCategory === "custom"
        ? "No custom presets yet. Configure your lighting and click '+ Save Current as Preset'."
        : "No presets match your filter.";
    grid.appendChild(empty);
    return;
  }

  const activeId = state.rgb && state.rgb.active_preset_id;
  filtered.forEach((p) => {
    const c1 = p.color || { r: 255, g: 0, b: 0 };
    const c2 = p.secondary_color || c1;
    const h1 = rgbToHex(c1.r, c1.g, c1.b);
    const h2 = rgbToHex(c2.r, c2.g, c2.b);

    const card = document.createElement("div");
    card.className = `preset-card${p.id === activeId ? " active" : ""}`;
    card.addEventListener("click", (e) => {
      if (e.target.closest(".preset-card-actions")) return;
      applyPreset(p.id);
    });

    const top = document.createElement("div");
    const strip = document.createElement("div");
    strip.className = "preset-strip";
    strip.style.background = p.mode === "split" ? `linear-gradient(90deg, ${h1} 50%, ${h2} 50%)` : `linear-gradient(90deg, ${h1}, ${h2})`;

    const title = document.createElement("h4");
    title.className = "preset-title";
    title.textContent = p.name;

    const sub = document.createElement("p");
    sub.className = "preset-sub";
    sub.textContent = p.subtitle || "";

    top.appendChild(strip);
    top.appendChild(title);
    top.appendChild(sub);
    card.appendChild(top);

    if (p.description) {
      const desc = document.createElement("p");
      desc.className = "preset-desc";
      desc.textContent = p.description;
      card.appendChild(desc);
    }

    const foot = document.createElement("div");
    foot.className = "preset-foot";
    const modePill = document.createElement("span");
    modePill.className = "mini-pill";
    modePill.textContent = (p.mode || "static").toUpperCase();
    foot.appendChild(modePill);

    if (!p.builtin) {
      const act = document.createElement("div");
      act.className = "preset-card-actions";
      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "tiny-btn";
      editBtn.textContent = "Edit";
      editBtn.addEventListener("click", () => openPresetModal(p));

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "tiny-btn danger";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => deleteCustomPreset(p.id));

      act.appendChild(editBtn);
      act.appendChild(delBtn);
      foot.appendChild(act);
    }

    card.appendChild(foot);
    grid.appendChild(card);
  });
}

function pushSettings(data, clearPreset = false) {
  sendWsOrRest(
    "update_settings",
    { data, clear_active_preset: clearPreset },
    () =>
      apiJson("/api/rgb/settings", {
        method: "POST",
        body: JSON.stringify(data),
      }).then((res) => {
        if (res.rgb) {
          state.rgb = res.rgb;
          renderRGBControls();
          renderStatusBadges();
        }
      })
  );
}

function pushDeviceOverride(deviceId, overridePatch) {
  sendWsOrRest(
    "update_device_override",
    { device_id: deviceId, override: overridePatch },
    () =>
      apiJson(`/api/devices/${encodeURIComponent(deviceId)}/override`, {
        method: "PUT",
        body: JSON.stringify(overridePatch),
      }).then(() => refreshDevicesAndPresets())
  );
}

function applyPreset(presetId) {
  sendWsOrRest(
    "apply_preset",
    { preset_id: presetId },
    () =>
      apiJson("/api/presets/apply", {
        method: "POST",
        body: JSON.stringify({ preset_id: presetId }),
      }).then((res) => {
        if (res.rgb) state.rgb = res.rgb;
        renderRGBControls();
        renderPresets();
      })
  );
}

async function deleteCustomPreset(presetId) {
  await apiJson(`/api/presets/custom/${encodeURIComponent(presetId)}`, { method: "DELETE" });
  await refreshDevicesAndPresets();
}

async function refreshDevicesAndPresets() {
  const [devRes, preRes] = await Promise.all([apiJson("/api/devices"), apiJson("/api/presets")]);
  state.devices = devRes.devices || [];
  state.presets = preRes.presets || [];
  renderDevices();
  renderPresets();
}

async function refreshAudioDevices() {
  try {
    const res = await apiJson("/api/audio/devices");
    state.audioDevices = res.devices || [];
    state.audioLevel = res.audio || state.audioLevel;
    renderAudioDeviceDropdowns();
    renderAudioMeter();
  } catch (err) {
    console.error("Failed to list audio devices:", err);
  }
}

/* Custom Preset Modal */
function openPresetModal(editPreset = null) {
  const modal = document.getElementById("preset-modal");
  const titleEl = document.getElementById("preset-modal-title");
  const editIdEl = document.getElementById("preset-edit-id");
  const nameEl = document.getElementById("preset-name-input");
  const subEl = document.getElementById("preset-subtitle-input");
  const descEl = document.getElementById("preset-desc-input");
  const snapOpts = document.getElementById("preset-snapshot-options");

  if (editPreset) {
    titleEl.textContent = "Edit Custom Preset";
    editIdEl.value = editPreset.id;
    nameEl.value = editPreset.name || "";
    subEl.value = editPreset.subtitle || "";
    descEl.value = editPreset.description || "";
    snapOpts.classList.add("hidden");
  } else {
    titleEl.textContent = "Save Current State as Custom Preset";
    editIdEl.value = "";
    nameEl.value = "";
    subEl.value = "Custom User Profile";
    descEl.value = "";
    snapOpts.classList.remove("hidden");
  }
  modal.classList.remove("hidden");
  nameEl.focus();
}

function closePresetModal() {
  document.getElementById("preset-modal").classList.add("hidden");
}

/* Settings & Portable Overrides Modal */
function populateSettingsForm() {
  if (!state.config) return;
  const cfg = state.config;
  const orgb = cfg.backends.openrgb || {};
  const ss = cfg.backends.steelseries || {};
  const tel = cfg.telemetry || {};
  const labels = tel.hardware_labels || {};
  const audio = cfg.audio || {};
  const srv = cfg.server || {};
  const lnc = cfg.launcher || {};
  const ui = cfg.ui || {};

  document.getElementById("cfg-openrgb-enabled").checked = orgb.enabled !== false;
  document.getElementById("cfg-openrgb-autolaunch").checked = orgb.auto_launch !== false;
  document.getElementById("cfg-openrgb-host").value = orgb.host || "127.0.0.1";
  document.getElementById("cfg-openrgb-port").value = orgb.port || 6742;
  document.getElementById("cfg-openrgb-mode").value = orgb.default_mode || "auto";
  document.getElementById("cfg-openrgb-reconnect").value = orgb.reconnect_interval_sec ?? 5;
  document.getElementById("cfg-openrgb-exe").value = orgb.exe_path || "";

  document.getElementById("cfg-ss-enabled").checked = ss.enabled !== false;
  document.getElementById("cfg-ss-heartbeat").value = ss.heartbeat_interval_sec ?? 10;
  document.getElementById("cfg-ss-kb").checked = ss.keyboard_enabled !== false;
  document.getElementById("cfg-ss-mouse").checked = ss.mouse_enabled !== false;
  document.getElementById("cfg-ss-address").value = ss.address || "";
  document.getElementById("cfg-ss-props").value = ss.core_props_path || "";

  document.getElementById("cfg-tel-enabled").checked = tel.enabled !== false;
  document.getElementById("cfg-tel-poll").value = tel.poll_interval_ms ?? 500;
  document.getElementById("cfg-tel-dll").value = tel.lhm_dll_path || "";
  document.getElementById("cfg-label-cpu").value = labels.cpu_name || "";
  document.getElementById("cfg-label-gpu").value = labels.gpu_name || "";
  document.getElementById("cfg-label-mobo").value = labels.motherboard_name || "";
  document.getElementById("cfg-label-cooler").value = labels.cooler_name || "";

  document.getElementById("cfg-audio-enabled").checked = audio.enabled !== false;
  renderAudioDeviceDropdowns();

  document.getElementById("cfg-srv-host").value = srv.host || "127.0.0.1";
  document.getElementById("cfg-srv-port").value = srv.port || 7860;
  document.getElementById("cfg-launcher-browser").value = lnc.browser_mode || "auto";
  document.getElementById("cfg-launcher-bpath").value = lnc.browser_path || "";
  document.getElementById("cfg-launcher-tray").checked = lnc.tray_enabled !== false;

  document.getElementById("cfg-ui-title").value = ui.app_title || "ChromaCore";
  document.getElementById("cfg-ui-subtitle").value = ui.app_subtitle || "";
  document.getElementById("cfg-ui-emblem").value = ui.emblem || "blood_angels";
  document.getElementById("cfg-ui-accent").checked = ui.dynamic_accent !== false;
  document.getElementById("cfg-ui-telemetry").checked = ui.show_telemetry !== false;

  document.getElementById("settings-feedback").textContent = "";
  document.getElementById("share-feedback").textContent = "";
  state.confirmResetArmed = false;
  document.getElementById("btn-reset-defaults").textContent = "Reset Config to Defaults";
}

function openSettingsModal() {
  populateSettingsForm();
  document.getElementById("settings-modal").classList.remove("hidden");
}

function closeSettingsModal() {
  document.getElementById("settings-modal").classList.add("hidden");
}

async function saveSettingsFromModal() {
  const feedback = document.getElementById("settings-feedback");
  feedback.classList.remove("error");
  feedback.textContent = "Saving...";

  const payload = {
    server: {
      host: document.getElementById("cfg-srv-host").value.trim() || "127.0.0.1",
      port: Number(document.getElementById("cfg-srv-port").value) || 7860,
    },
    launcher: {
      browser_mode: document.getElementById("cfg-launcher-browser").value,
      browser_path: document.getElementById("cfg-launcher-bpath").value.trim(),
      tray_enabled: document.getElementById("cfg-launcher-tray").checked,
    },
    backends: {
      openrgb: {
        enabled: document.getElementById("cfg-openrgb-enabled").checked,
        auto_launch: document.getElementById("cfg-openrgb-autolaunch").checked,
        host: document.getElementById("cfg-openrgb-host").value.trim() || "127.0.0.1",
        port: Number(document.getElementById("cfg-openrgb-port").value) || 6742,
        default_mode: document.getElementById("cfg-openrgb-mode").value.trim() || "auto",
        reconnect_interval_sec: Number(document.getElementById("cfg-openrgb-reconnect").value) || 5,
        exe_path: document.getElementById("cfg-openrgb-exe").value.trim(),
      },
      steelseries: {
        enabled: document.getElementById("cfg-ss-enabled").checked,
        heartbeat_interval_sec: Number(document.getElementById("cfg-ss-heartbeat").value) || 10,
        keyboard_enabled: document.getElementById("cfg-ss-kb").checked,
        mouse_enabled: document.getElementById("cfg-ss-mouse").checked,
        address: document.getElementById("cfg-ss-address").value.trim(),
        core_props_path: document.getElementById("cfg-ss-props").value.trim(),
      },
    },
    telemetry: {
      enabled: document.getElementById("cfg-tel-enabled").checked,
      poll_interval_ms: Number(document.getElementById("cfg-tel-poll").value) || 500,
      lhm_dll_path: document.getElementById("cfg-tel-dll").value.trim(),
      hardware_labels: {
        cpu_name: document.getElementById("cfg-label-cpu").value.trim(),
        gpu_name: document.getElementById("cfg-label-gpu").value.trim(),
        motherboard_name: document.getElementById("cfg-label-mobo").value.trim(),
        cooler_name: document.getElementById("cfg-label-cooler").value.trim(),
      },
    },
    audio: {
      enabled: document.getElementById("cfg-audio-enabled").checked,
      device_id: document.getElementById("cfg-audio-device").value || "default",
    },
    ui: {
      app_title: document.getElementById("cfg-ui-title").value.trim() || "ChromaCore",
      app_subtitle: document.getElementById("cfg-ui-subtitle").value.trim(),
      emblem: document.getElementById("cfg-ui-emblem").value,
      dynamic_accent: document.getElementById("cfg-ui-accent").checked,
      show_telemetry: document.getElementById("cfg-ui-telemetry").checked,
    },
  };

  try {
    const res = await apiJson("/api/config", { method: "PUT", body: JSON.stringify(payload) });
    state.config = res.config;
    renderBranding();
    renderRGBControls();
    await refreshDevicesAndPresets();
    feedback.textContent = "Overrides saved and applied.";
  } catch (err) {
    feedback.classList.add("error");
    feedback.textContent = `Save failed: ${err.message}`;
  }
}

async function generateExportJson() {
  const sanitize = document.getElementById("export-sanitize").checked;
  const bundle = document.getElementById("export-bundle").checked;
  const feedback = document.getElementById("share-feedback");
  feedback.classList.remove("error");
  try {
    const data = await apiJson(`/api/config/export?sanitize=${sanitize}&bundle=${bundle}`);
    const text = JSON.stringify(data, null, 2);
    document.getElementById("bundle-json-box").value = text;
    feedback.textContent = sanitize
      ? "Generated sanitized JSON (safe to send to a friend)."
      : "Generated full local configuration JSON.";
    return text;
  } catch (err) {
    feedback.classList.add("error");
    feedback.textContent = `Export failed: ${err.message}`;
    return null;
  }
}

function bindEvents() {
  document.getElementById("master-power-toggle").addEventListener("change", (e) => {
    pushSettings({ power: e.target.checked });
  });

  document.getElementById("sync-all-toggle").addEventListener("change", (e) => {
    pushSettings({ sync_all: e.target.checked });
    renderDevices();
  });

  document.getElementById("btn-rescan-devices").addEventListener("click", async () => {
    await apiJson("/api/devices/rescan", { method: "POST" });
    await refreshDevicesAndPresets();
  });

  document.querySelectorAll("#master-mode-pills .mode-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      pushSettings({ power: true, mode: btn.dataset.mode }, true);
    });
  });

  const pushPrimaryRgb = (r, g, b) => {
    pushSettings({ color: { r, g, b } }, true);
  };

  ["r", "g", "b"].forEach((ch) => {
    document.getElementById(`slider-${ch}`).addEventListener("input", () => {
      const r = Number(document.getElementById("slider-r").value);
      const g = Number(document.getElementById("slider-g").value);
      const b = Number(document.getElementById("slider-b").value);
      pushPrimaryRgb(r, g, b);
    });
  });

  document.getElementById("primary-color-wheel").addEventListener("input", (e) => {
    const rgb = hexToRgb(e.target.value);
    if (rgb) pushPrimaryRgb(rgb.r, rgb.g, rgb.b);
  });

  document.getElementById("primary-hex-input").addEventListener("change", (e) => {
    const rgb = hexToRgb(e.target.value);
    if (rgb) pushPrimaryRgb(rgb.r, rgb.g, rgb.b);
  });

  document.querySelectorAll("#quick-swatches .swatch").forEach((sw) => {
    sw.addEventListener("click", () => {
      const rgb = hexToRgb(sw.dataset.hex);
      if (rgb) pushPrimaryRgb(rgb.r, rgb.g, rgb.b);
    });
  });

  document.getElementById("secondary-color-wheel").addEventListener("input", (e) => {
    const rgb = hexToRgb(e.target.value);
    if (rgb) pushSettings({ secondary_color: rgb }, true);
  });

  document.getElementById("secondary-hex-input").addEventListener("change", (e) => {
    const rgb = hexToRgb(e.target.value);
    if (rgb) pushSettings({ secondary_color: rgb }, true);
  });

  document.getElementById("slider-brightness").addEventListener("input", (e) => {
    pushSettings({ brightness: Number(e.target.value) });
  });

  document.getElementById("slider-speed").addEventListener("input", (e) => {
    pushSettings({ speed: Number(e.target.value) });
  });

  // Thermal controls
  const pushThermal = () => {
    pushSettings({
      thermal: {
        sensor_source: document.getElementById("thermal-sensor-source").value,
        low_temp: Number(document.getElementById("thermal-low").value),
        mid_temp: Number(document.getElementById("thermal-mid").value),
        high_temp: Number(document.getElementById("thermal-high").value),
      },
    });
  };
  ["thermal-sensor-source", "thermal-low", "thermal-mid", "thermal-high"].forEach((id) => {
    document.getElementById(id).addEventListener("change", pushThermal);
  });

  // Audio controls
  const pushAudioSettings = () => {
    pushSettings({
      audio: {
        palette_mode: document.getElementById("audio-palette-mode").value,
        sensitivity: Number(document.getElementById("audio-sensitivity").value),
        smoothing: Number(document.getElementById("audio-smoothing").value),
        silence_threshold: Number(document.getElementById("audio-silence").value),
        idle_brightness: Number(document.getElementById("audio-idle-brightness").value),
      },
    });
  };
  ["audio-palette-mode", "audio-sensitivity", "audio-smoothing", "audio-silence", "audio-idle-brightness"].forEach((id) => {
    document.getElementById(id).addEventListener("input", pushAudioSettings);
  });

  document.getElementById("audio-device-select").addEventListener("change", async (e) => {
    await apiJson("/api/audio/device", {
      method: "POST",
      body: JSON.stringify({ device_id: e.target.value }),
    });
    if (state.config && state.config.audio) state.config.audio.device_id = e.target.value;
    renderAudioDeviceDropdowns();
  });

  document.getElementById("btn-refresh-audio").addEventListener("click", refreshAudioDevices);

  // Presets tabs & search
  document.querySelectorAll("#preset-tabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeCategory = btn.dataset.category;
      renderPresets();
    });
  });

  document.getElementById("preset-search").addEventListener("input", renderPresets);

  // Preset modal
  document.getElementById("btn-new-preset").addEventListener("click", () => openPresetModal(null));
  document.getElementById("btn-close-preset-modal").addEventListener("click", closePresetModal);
  document.getElementById("btn-cancel-preset-modal").addEventListener("click", closePresetModal);
  document.getElementById("preset-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = document.getElementById("preset-edit-id").value;
    const body = {
      name: document.getElementById("preset-name-input").value.trim(),
      subtitle: document.getElementById("preset-subtitle-input").value.trim(),
      description: document.getElementById("preset-desc-input").value.trim(),
    };

    if (editId) {
      await apiJson(`/api/presets/custom/${encodeURIComponent(editId)}`, {
        method: "PUT",
        body: JSON.stringify(body),
      });
    } else {
      body.snapshot_current = true;
      body.include_device_overrides = document.getElementById("preset-include-overrides").checked;
      const incAt = document.getElementById("preset-include-audio-thermal").checked;
      body.include_thermal = incAt;
      body.include_audio = incAt;
      await apiJson("/api/presets/custom", {
        method: "POST",
        body: JSON.stringify(body),
      });
      state.activeCategory = "custom";
    }
    closePresetModal();
    await refreshDevicesAndPresets();
  });

  // Settings modal
  document.getElementById("btn-open-settings").addEventListener("click", openSettingsModal);
  document.getElementById("btn-close-settings-modal").addEventListener("click", closeSettingsModal);
  document.getElementById("btn-cancel-settings-modal").addEventListener("click", closeSettingsModal);
  document.getElementById("btn-save-settings").addEventListener("click", saveSettingsFromModal);

  document.querySelectorAll("#settings-tabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.stab;
      document.querySelectorAll("#settings-tabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".settings-tab-pane").forEach((pane) => {
        pane.classList.toggle("hidden", pane.dataset.spane !== target);
      });
      document.getElementById("settings-save-footer").classList.toggle("hidden", target === "share");
    });
  });

  document.getElementById("btn-generate-export").addEventListener("click", generateExportJson);

  document.getElementById("btn-download-export").addEventListener("click", async () => {
    const txt = await generateExportJson();
    if (!txt) return;
    const blob = new Blob([txt], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = document.getElementById("export-sanitize").checked
      ? "chromacore-portable-bundle.json"
      : "chromacore-local-backup.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  });

  document.getElementById("btn-copy-export").addEventListener("click", async () => {
    let txt = document.getElementById("bundle-json-box").value.trim();
    if (!txt) txt = await generateExportJson();
    if (!txt) return;
    const feedback = document.getElementById("share-feedback");
    try {
      await navigator.clipboard.writeText(txt);
      feedback.classList.remove("error");
      feedback.textContent = "JSON copied to clipboard.";
    } catch (_) {
      feedback.classList.remove("error");
      feedback.textContent = "Preview ready in text box (copy manually).";
    }
  });

  document.getElementById("import-file-input").addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      document.getElementById("bundle-json-box").value = String(reader.result || "");
      document.getElementById("share-feedback").textContent = `Loaded ${file.name}. Click 'Import JSON' to apply.`;
    };
    reader.readAsText(file);
  });

  document.getElementById("btn-apply-import").addEventListener("click", async () => {
    const feedback = document.getElementById("share-feedback");
    feedback.classList.remove("error");
    try {
      const parsed = JSON.parse(document.getElementById("bundle-json-box").value);
      const res = await apiJson("/api/config/import", { method: "POST", body: JSON.stringify(parsed) });
      state.config = res.config;
      populateSettingsForm();
      renderBranding();
      await refreshDevicesAndPresets();
      const status = await apiJson("/api/status");
      state.rgb = status.rgb;
      renderRGBControls();
      feedback.textContent = `Imported configuration (${res.imported_custom_presets || 0} custom presets merged).`;
    } catch (err) {
      feedback.classList.add("error");
      feedback.textContent = `Import failed: ${err.message}`;
    }
  });

  document.getElementById("btn-reset-defaults").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const feedback = document.getElementById("share-feedback");
    if (!state.confirmResetArmed) {
      state.confirmResetArmed = true;
      btn.textContent = "Click Again to Confirm Reset";
      return;
    }
    state.confirmResetArmed = false;
    btn.textContent = "Reset Config to Defaults";
    const res = await apiJson("/api/config/reset", { method: "POST" });
    state.config = res.config;
    populateSettingsForm();
    renderBranding();
    await refreshDevicesAndPresets();
    feedback.classList.remove("error");
    feedback.textContent = "Configuration reset to defaults.";
  });
}

function connectWebSocket() {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
  state.ws = ws;

  ws.onopen = () => {
    renderStatusBadges();
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      if (msg.type !== "telemetry") return;
      if (msg.rgb) state.rgb = msg.rgb;
      if (msg.devices) state.devices = msg.devices;
      if (msg.audio) state.audioLevel = msg.audio;
      if (msg.stats) renderTelemetry(msg.stats);

      renderRGBControls();
      renderAudioMeter();
      renderStatusBadges();

      const devSig = computeDeviceSig(state.devices);
      if (devSig !== state.lastDeviceSig) {
        renderDevices();
      } else {
        updateDeviceLiveSwatchesOnly();
      }

      const activePreset = state.rgb ? state.rgb.active_preset_id : null;
      if (activePreset !== state.lastActivePresetId) {
        state.lastActivePresetId = activePreset;
        renderPresets();
      }
    } catch (err) {
      console.error("WS parse error:", err);
    }
  };

  ws.onclose = () => {
    renderStatusBadges();
    setTimeout(connectWebSocket, 1800);
  };
}

async function init() {
  bindEvents();
  try {
    const [status, sensors, audioRes] = await Promise.all([
      apiJson("/api/status"),
      apiJson("/api/sensors"),
      apiJson("/api/audio/devices"),
    ]);
    state.rgb = status.rgb;
    state.devices = status.devices || [];
    state.presets = status.presets || [];
    state.config = status.config;
    state.overrideSources = status.override_sources || {};
    state.audioLevel = status.audio || state.audioLevel;
    state.audioDevices = audioRes.devices || [];

    renderBranding();
    renderTelemetry(sensors);
    renderRGBControls();
    renderDevices();
    renderPresets();
    renderAudioDeviceDropdowns();
    renderAudioMeter();
    renderStatusBadges();
  } catch (err) {
    console.error("Initial load error:", err);
  }
  connectWebSocket();
}

document.addEventListener("DOMContentLoaded", init);
