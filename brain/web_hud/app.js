(() => {
  const $ = (id) => document.getElementById(id);

  const coreCanvas = $("coreCanvas");
  const ctx = coreCanvas.getContext("2d");
  const miniCanvas = $("miniRingCanvas");
  const mctx = miniCanvas.getContext("2d");
  const radarCanvas = $("radarCanvas");
  const rctx = radarCanvas.getContext("2d");

  const stateLabel = $("stateLabel");
  const subStateLabel = $("subStateLabel");
  const transcriptStream = $("transcriptStream");
  const micBtn = $("micBtn");
  const chatForm = $("chatForm");
  const chatInput = $("chatInput");
  const drawer = $("drawer");
  const tokenInput = $("tokenInput");
  const setupModal = $("setupModal");
  const setupForm = $("setupForm");
  const toastEl = $("toast");

  let hudState = "standby";
  let amplitude = 0.08;
  let targetAmp = 0.08;
  let time = 0;
  let audioCtx = null;
  let analyser = null;
  let freqBins = new Uint8Array(64);
  let currentSource = null;
  let fallbackAudioEl = null;
  let ws = null;
  let toastTimer = null;
  let lastUserMsg = "";
  let liveNodes = { laptop: false, drive: false, ml: true, phone: true };

  tokenInput.value = localStorage.getItem("vision_auth_token") || "";
  tokenInput.addEventListener("change", () => {
    localStorage.setItem("vision_auth_token", tokenInput.value.trim());
    connectWS();
    refreshVault();
  });

  function authHeaders() {
    const t = tokenInput.value.trim();
    return t ? { Authorization: `Bearer ${t}` } : {};
  }

  function showToast(text) {
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 3200);
  }

  function setState(next, subText = "") {
    hudState = next;
    document.body.dataset.state = next;
    document.body.classList.toggle("speaking-focus", next === "speaking" || next === "listening");
    stateLabel.textContent = next.toUpperCase();
    const defaults = {
      standby: "CORE NOMINAL · AWAITING COMMAND",
      listening: "VOICE CAPTURE ACTIVE",
      thinking: "NEURAL SYNTHESIS · ML ROUTING",
      speaking: "AUDIO OUTPUT · SYNCHRONIZED",
    };
    subStateLabel.textContent = subText || defaults[next] || "";
  }

  // ---- Clock, Week Strip & Date Tile ----
  function updateClock() {
    const now = new Date();
    const h24 = now.getHours();
    const ampm = h24 >= 12 ? "PM" : "AM";
    const h12 = String(h24 % 12 || 12).padStart(2, "0");
    const mins = String(now.getMinutes()).padStart(2, "0");
    const clockStr = `${h12}:${mins}`;
    $("liveClock").textContent = clockStr;
    $("liveAmPm").textContent = ampm;
    $("liveClockReflect").textContent = clockStr;

    const months = ["JANUARY","FEBRUARY","MARCH","APRIL","MAY","JUNE","JULY","AUGUST","SEPTEMBER","OCTOBER","NOVEMBER","DECEMBER"];
    const days = ["SUNDAY","MONDAY","TUESDAY","WEDNESDAY","THURSDAY","FRIDAY","SATURDAY"];
    const shortDays = ["Su","Mo","Tu","We","Th","Fr","Sa"];
    $("dateNum").textContent = String(now.getDate()).padStart(2, "0");
    $("dateMonth").textContent = months[now.getMonth()];
    $("dateWeekday").textContent = days[now.getDay()];
    $("clockDateLine").textContent = `${now.getDate()}-${months[now.getMonth()].slice(0,3)}., ${days[now.getDay()]}`;

    const strip = $("weekStrip");
    if (strip && strip.dataset.day !== String(now.getDate())) {
      strip.dataset.day = String(now.getDate());
      strip.innerHTML = "";
      const sunday = new Date(now);
      sunday.setDate(now.getDate() - now.getDay());
      for (let i = 0; i < 7; i++) {
        const d = new Date(sunday);
        d.setDate(sunday.getDate() + i);
        const col = document.createElement("div");
        col.className = "day-col" + (i === now.getDay() ? " today" : "");
        col.innerHTML = `${shortDays[i]}<b>${String(d.getDate()).padStart(2,"0")}</b>`;
        strip.appendChild(col);
      }
    }
  }
  updateClock();
  setInterval(updateClock, 1000);

  function fmtBytesPerSec(bps) {
    if (typeof bps !== "number" || bps <= 0) return "0.0 B/s";
    if (bps < 1024) return `${bps.toFixed(1)} B/s`;
    if (bps < 1048576) return `${(bps / 1024).toFixed(1)} KB/s`;
    return `${(bps / 1048576).toFixed(2)} MB/s`;
  }

  function fmtUptime(sec) {
    if (!sec || sec <= 0) return "--";
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return d > 0 ? `${d}d ${h}h ${m}m` : `${h}h ${m}m`;
  }

  // ---- Audio Unlock & Playback ----
  function unlockAudio() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      const silent = audioCtx.createBuffer(1, 1, 22050);
      const src = audioCtx.createBufferSource();
      src.buffer = silent;
      src.connect(audioCtx.destination);
      src.start(0);
    } catch {}
  }
  window.addEventListener("pointerdown", unlockAudio, { once: true, passive: true });
  window.addEventListener("keydown", unlockAudio, { once: true, passive: true });

  function speakBrowserFallback(text) {
    const clean = (text || "").replace(/[*_`#>]/g, "").trim();
    if (!clean || !window.speechSynthesis) { setState("standby"); return; }
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(clean.slice(0, 600));
      const voices = window.speechSynthesis.getVoices() || [];
      const pick = voices.find((v) => /ryan|uk english male|george|daniel|en-gb/i.test(v.name + " " + v.lang))
        || voices.find((v) => /^en/i.test(v.lang));
      if (pick) u.voice = pick;
      u.rate = 1.02;
      u.pitch = 0.94;
      setState("speaking", "BROWSER VOICE");
      u.onend = () => setState("standby");
      u.onerror = () => setState("standby");
      window.speechSynthesis.speak(u);
    } catch { setState("standby"); }
  }

  function playBase64Audio(b64, fallbackText = "") {
    if (!b64) { if (fallbackText) speakBrowserFallback(fallbackText); else setState("standby"); return; }
    try {
      if (fallbackAudioEl) { try { fallbackAudioEl.pause(); } catch {} fallbackAudioEl = null; }
      if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch {} }
      if (currentSource) { try { currentSource.stop(); } catch {} currentSource = null; }

      const AC = window.AudioContext || window.webkitAudioContext;
      if (!audioCtx && AC) audioCtx = new AC();
      if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});

      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);

      if (audioCtx) {
        audioCtx.decodeAudioData(bytes.buffer.slice(0), (buffer) => {
          const src = audioCtx.createBufferSource();
          src.buffer = buffer;
          analyser = audioCtx.createAnalyser();
          analyser.fftSize = 128;
          analyser.smoothingTimeConstant = 0.78;
          freqBins = new Uint8Array(analyser.frequencyBinCount);
          src.connect(analyser);
          analyser.connect(audioCtx.destination);
          currentSource = src;
          setState("speaking");
          src.onended = () => { analyser = null; currentSource = null; setState("standby"); };
          try { src.start(0); } catch { speakBrowserFallback(fallbackText); }
        }, () => {
          const el = new Audio(`data:audio/mpeg;base64,${b64}`);
          fallbackAudioEl = el;
          setState("speaking");
          el.onended = () => { fallbackAudioEl = null; setState("standby"); };
          el.onerror = () => { fallbackAudioEl = null; speakBrowserFallback(fallbackText); };
          el.play().catch(() => speakBrowserFallback(fallbackText));
        });
      }
    } catch { speakBrowserFallback(fallbackText); }
  }

  // ---- Chat Bubbles + Action Cards + RL Feedback ----
  async function sendFeedback(userMsg, replyText, reward, correction = "", btnEl = null) {
    try {
      const res = await fetch("/api/learning/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ user_msg: userMsg, assistant_reply: replyText, reward, correction }),
      });
      if (res.ok) {
        if (btnEl) btnEl.classList.add("active");
        showToast(reward > 0 ? "ML + RL Reinforced (+1)" : "Self-Correction Saved (-1)");
        refreshHealth();
        refreshVault();
      }
    } catch { showToast("Feedback error (check Auth Token in Vault)."); }
  }

  function appendMessage(role, text, tag = "", clientActions = []) {
    if (role === "user") lastUserMsg = text;
    const bubble = document.createElement("div");
    bubble.className = `msg-bubble ${role}`;
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.innerHTML = `<span>${role === "user" ? "YOU" : "VISION"}</span><span class="mono">${tag || new Date().toLocaleTimeString()}</span>`;
    const body = document.createElement("div");
    body.className = "msg-body";
    body.textContent = text;
    bubble.appendChild(meta);
    bubble.appendChild(body);

    if (Array.isArray(clientActions) && clientActions.length > 0) {
      const actRow = document.createElement("div");
      actRow.className = "msg-actions";
      clientActions.forEach((act) => {
        if (!act || !act.href) return;
        const a = document.createElement("a");
        a.className = "action-card-btn";
        a.href = act.href;
        a.target = act.href.startsWith("tel:") ? "_self" : "_blank";
        a.rel = "noopener";
        a.textContent = (act.type === "call" ? "📞 " : "💬 ") + (act.label || "Open");
        actRow.appendChild(a);
      });
      bubble.appendChild(actRow);
    }

    if (role === "assistant" && tag !== "ONLINE") {
      const fb = document.createElement("div");
      fb.className = "msg-feedback";
      const uCopy = lastUserMsg;
      const mkBtn = (lbl, tip, fn) => {
        const b = document.createElement("button");
        b.className = "fb-btn";
        b.type = "button";
        b.textContent = lbl;
        b.title = tip;
        b.addEventListener("click", () => fn(b));
        return b;
      };
      fb.appendChild(mkBtn("👍", "Reward +1", (b) => sendFeedback(uCopy, text, 1.0, "", b)));
      fb.appendChild(mkBtn("👎", "Penalize -1", (b) => sendFeedback(uCopy, text, -1.0, "", b)));
      fb.appendChild(mkBtn("Teach", "Correct VISION", (b) => {
        const c = window.prompt("How should VISION correct itself next time?");
        if (c && c.trim()) sendFeedback(uCopy, text, -0.8, c.trim(), b);
      }));
      bubble.appendChild(fb);
    }

    transcriptStream.appendChild(bubble);
    while (transcriptStream.children.length > 24) transcriptStream.removeChild(transcriptStream.firstChild);
    transcriptStream.scrollTop = transcriptStream.scrollHeight;

    const li = document.createElement("li");
    li.textContent = `${role === "user" ? "YOU" : "VISION"}: ${text}`;
    $("logList").prepend(li);
    while ($("logList").children.length > 20) $("logList").removeChild($("logList").lastChild);
  }

  // ---- Telemetry Polling ----
  function setBar(barId, textId, pct, labelText) {
    const bar = $(barId);
    const txt = $(textId);
    if (bar) bar.style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
    if (txt) txt.textContent = labelText;
  }

  async function refreshHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) throw new Error("health");
      const d = await res.json();

      const brainEl = $("brainBadge");
      brainEl.textContent = d.gemini_configured ? "ONLINE" : "LOCAL";
      brainEl.className = d.gemini_configured ? "ok" : "warn";
      $("modelVal").textContent = (d.gemini_model || "local").replace("gemini-", "G").toUpperCase();

      const lapEl = $("laptopBadge");
      lapEl.textContent = d.laptop_online ? "ONLINE" : "OFFLINE";
      lapEl.className = d.laptop_online ? "ok" : "warn";

      const driveOk = !!(d.drive_status && d.drive_status.authenticated);
      const drvEl = $("driveBadge");
      drvEl.textContent = driveOk ? "LINKED" : "SETUP";
      drvEl.className = driveOk ? "ok" : "warn";

      const vlEl = $("voiceLockBadge");
      vlEl.textContent = d.voiceprint_enrolled ? "LOCKED" : "OPEN";
      vlEl.className = d.voiceprint_enrolled ? "ok" : "warn";

      const mem = d.memory_stats || {};
      $("memBadge").textContent = String((mem.facts || 0) + (mem.project_chunks || 0) + (mem.episodes || 0));
      $("netEndpoint").textContent = location.hostname === "127.0.0.1" ? "local" : "24/7 cloud";

      liveNodes = { laptop: !!d.laptop_online, drive: driveOk, ml: true, phone: true };
      $("radarLabel").textContent = `NODES: ${[d.laptop_online, driveOk, true, true].filter(Boolean).length}/4 ONLINE`;

      if (d.ml_metrics) {
        $("mlAccBadge").textContent = `${Math.round(d.ml_metrics.accuracy_pct ?? 100)}%`;
        $("mlStepsVal").textContent = String(d.ml_metrics.training_steps ?? 0);
        $("mlFixVal").textContent = String(d.ml_metrics.self_corrections ?? 0);
      }

      const lap = (d.connected_nodes || []).find((n) => n.device_id === "laptop");
      if (lap && lap.meta) {
        const m = lap.meta;
        const cpu = Number(m.cpu_percent ?? 0);
        const ram = Number(m.ram_percent ?? 0);
        const swap = Number(m.swap_percent ?? 0);
        const batt = m.battery_percent;

        $("topRamVal").textContent = `${Math.round(ram)}%`;
        setBar("cpuBar", "cpuVal", cpu, `${cpu.toFixed(0)}%`);
        setBar("ramBar", "ramVal", ram, `${ram.toFixed(0)}%`);
        setBar("swapBar", "swapVal", swap, `${swap.toFixed(0)}%`);

        $("holoUptime").textContent = `UpTime: ${fmtUptime(m.uptime_seconds || d.uptime_seconds)}`;
        $("holoCpu").textContent = `${Math.round(cpu)}%`;
        $("holoRam").textContent = `${Math.round(ram)}%`;
        $("netUpVal").textContent = fmtBytesPerSec(m.net_up_bps);
        $("netDownVal").textContent = fmtBytesPerSec(m.net_down_bps);

        if (batt !== null && batt !== undefined) {
          $("battVal").textContent = `${Math.round(batt)}%`;
          $("battBar").style.width = `${Math.max(0, Math.min(100, batt))}%`;
          $("battMode").textContent = m.power_plugged ? "AC POWER" : (batt > 40 ? "HIGH" : "LOW");
        } else {
          $("battVal").textContent = "AC";
          $("battBar").style.width = "100%";
          $("battMode").textContent = "PLUGGED IN";
        }

        const disks = Array.isArray(m.disks) ? m.disks : [];
        const dc = disks.find((x) => (x.drive || "").toUpperCase().startsWith("C"));
        const dd = disks.find((x) => (x.drive || "").toUpperCase().startsWith("D"));
        if (dc) {
          setBar("diskCBar", "diskCText", dc.percent, `${dc.used_gb} / ${dc.total_gb} GB`);
          $("holoDiskC").textContent = `${dc.used_gb}G`;
        }
        if (dd) {
          setBar("diskDBar", "diskDText", dd.percent, `${dd.used_gb} / ${dd.total_gb} GB`);
          $("holoDiskD").textContent = `${dd.used_gb}G`;
        }
      } else {
        $("topRamVal").textContent = "--%";
        $("holoUptime").textContent = `Cloud: ${fmtUptime(d.uptime_seconds)}`;
        $("battMode").textContent = "LAPTOP OFF";
      }
    } catch {
      const b = $("brainBadge");
      b.textContent = "OFFLINE";
      b.className = "warn";
    }
  }

  async function refreshVault() {
    try {
      const [fRes, rRes, lRes] = await Promise.all([
        fetch("/api/memory/facts", { headers: authHeaders() }),
        fetch("/api/memory/reminders", { headers: authHeaders() }),
        fetch("/api/learning/summary", { headers: authHeaders() }),
      ]);
      if (fRes.ok) {
        const { facts } = await fRes.json();
        const el = $("factsList");
        el.innerHTML = facts.length ? "" : '<li class="muted">No facts stored yet.</li>';
        facts.slice(0, 15).forEach((f) => {
          const li = document.createElement("li");
          li.textContent = `${f.key}: ${f.value}`;
          el.appendChild(li);
        });
      }
      if (rRes.ok) {
        const { reminders } = await rRes.json();
        const el = $("remindersList");
        el.innerHTML = reminders.length ? "" : '<li class="muted">No pending reminders.</li>';
        reminders.forEach((r) => {
          const li = document.createElement("li");
          li.textContent = `#${r.id} ${r.text}`;
          el.appendChild(li);
        });
      }
      if (lRes.ok) {
        const ls = await lRes.json();
        const p = ls.active_policy || {};
        const ml = ls.ml_metrics || {};
        $("rlToneVal").textContent = (p.tone || "stark").split("_")[0].toUpperCase();
        $("slangCountVal").textContent = String((ls.slang || []).length);
        $("rlPolicyBox").innerHTML = `
          <li>Tone: <strong>${p.tone || "balanced_stark"}</strong> &middot; Length: <strong>${p.length || "concise"}</strong></li>
          <li>ML Accuracy: <strong>${ml.accuracy_pct ?? 100}%</strong> &middot; Steps: <strong>${ml.training_steps ?? 0}</strong> &middot; Self-Fixes: <strong>${ml.self_corrections ?? 0}</strong></li>
          <li>RL Feedback: <strong>${ls.feedback_count || 0}</strong> &middot; Avg Reward: <strong>${ls.avg_reward || 0}</strong></li>
        `;
        const sl = $("slangList");
        sl.innerHTML = (ls.slang || []).length ? "" : '<li class="muted">No slang learned yet.</li>';
        (ls.slang || []).slice(0, 15).forEach((s) => {
          const li = document.createElement("li");
          li.textContent = `"${s.phrase}" → ${s.meaning}`;
          sl.appendChild(li);
        });
      }
    } catch {}
  }

  // ---- WebSocket + Chat ----
  function connectWS() {
    if (ws) { try { ws.close(); } catch {} }
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const t = tokenInput.value.trim();
    const qs = t ? `?token=${encodeURIComponent(t)}` : "";
    ws = new WebSocket(`${proto}//${location.host}/ws/client${qs}`);
    ws.onopen = () => refreshHealth();
    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "node_status" || msg.type === "welcome") {
          refreshHealth();
        } else if (msg.type === "hud_state") {
          setState(msg.state || "standby");
        } else if (msg.type === "sync_turn") {
          if (msg.user) appendMessage("user", msg.user, (msg.device || "VOICE").toUpperCase());
          if (msg.reply) appendMessage("assistant", msg.reply, (msg.device || "VOICE").toUpperCase());
          setState("standby");
          refreshHealth();
        } else if (msg.type === "reply_text") {
          appendMessage("assistant", msg.text || "Done.", "", msg.client_actions || []);
          setState("speaking", "SYNTHESIZING VOICE...");
          refreshHealth();
          refreshVault();
        } else if (msg.type === "reply_audio") {
          playBase64Audio(msg.audio_base64, msg.text || "");
        } else if (msg.type === "reply") {
          appendMessage("assistant", msg.text || "Done.", "", msg.client_actions || []);
          playBase64Audio(msg.audio_base64, msg.text || "");
          refreshHealth();
        }
      } catch {}
    };
    ws.onclose = () => {
      if (hudState === "thinking") setState("standby");
      setTimeout(connectWS, 3500);
    };
  }

  async function sendMessage(text) {
    unlockAudio();
    const clean = (text || "").trim();
    if (!clean) return;
    appendMessage("user", clean);
    setState("thinking");
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "chat", message: clean, device: "cockpit_hud", include_audio: true }));
      return;
    }
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ message: clean, device: "cockpit_hud", include_audio: true }),
      });
      if (res.status === 401) {
        appendMessage("assistant", "Auth token required — open Vault and paste VISION_AUTH_TOKEN.");
        setState("standby");
        return;
      }
      const data = await res.json();
      appendMessage("assistant", data.reply || "Done.", "", data.client_actions || []);
      playBase64Audio(data.audio_base64, data.reply || "");
      refreshHealth();
    } catch {
      appendMessage("assistant", "Unable to reach VISION Brain.");
      setState("standby");
    }
  }

  async function runVoicePreview() {
    unlockAudio();
    setState("thinking", "SYNTHESIZING VOICE...");
    try {
      const res = await fetch("/api/demo/speak", { method: "POST", headers: authHeaders() });
      const data = await res.json();
      const txt = data.text || "VISION cockpit online.";
      appendMessage("assistant", txt, "VOICE TEST");
      playBase64Audio(data.audio_base64, txt);
    } catch { setState("standby"); showToast("Open Vault & enter Auth Token first if secured."); }
  }

  async function triggerBackup() {
    showToast("Backing up memory + ML model to 5TB Google Drive...");
    try {
      const res = await fetch("/api/drive/backup", { method: "POST", headers: authHeaders() });
      const d = await res.json();
      appendMessage("assistant", d.ok ? "Backup saved to VISION_Vault/Backups." : (d.message || "Backup failed."), "DRIVE");
    } catch { showToast("Backup failed."); }
  }

  // ---- Events ----
  chatForm.addEventListener("submit", (e) => { e.preventDefault(); const v = chatInput.value; chatInput.value = ""; sendMessage(v); });
  document.querySelectorAll("[data-prompt]").forEach((b) => b.addEventListener("click", () => sendMessage(b.dataset.prompt)));
  $("testVoiceBtn").addEventListener("click", runVoicePreview);
  $("protoBackupBtn").addEventListener("click", triggerBackup);
  $("backupDriveBtn").addEventListener("click", triggerBackup);
  $("drawerToggle").addEventListener("click", () => { drawer.classList.add("open"); refreshVault(); });
  $("drawerClose").addEventListener("click", () => drawer.classList.remove("open"));
  $("refreshVaultBtn").addEventListener("click", () => { refreshHealth(); refreshVault(); showToast("Synced."); });

  $("slangForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const phrase = $("slangPhraseInput").value.trim();
    const meaning = $("slangMeaningInput").value.trim();
    if (!phrase || !meaning) return;
    try {
      const res = await fetch("/api/learning/slang", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ phrase, meaning, context: "user_taught" }),
      });
      if (res.ok) {
        $("slangPhraseInput").value = "";
        $("slangMeaningInput").value = "";
        showToast(`Learned "${phrase}" → ${meaning}`);
        refreshVault();
      }
    } catch { showToast("Failed to save slang."); }
  });

  $("setupToggleBtn").addEventListener("click", async () => {
    setupModal.classList.add("open");
    try {
      const res = await fetch("/api/config/status", { headers: authHeaders() });
      if (res.ok) {
        const s = await res.json();
        $("maskedKeyBadge").textContent = s.gemini_configured ? `Active: ${s.gemini_key_masked}` : "Not set";
        if (s.gemini_model) $("geminiModelSelect").value = s.gemini_model;
        $("userNameInput").value = s.vision_user_name || "Sakthi";
        $("projectDirsInput").value = s.indexed_project_dirs || "";
      }
      const nRes = await fetch("/api/network/info");
      if (nRes.ok) {
        const net = await nRes.json();
        if (net.public_https_url) $("phoneHttpsUrl").textContent = net.public_https_url;
        if (net.lan_url) $("phoneLanUrl").textContent = `LAN: ${net.lan_url}`;
      }
    } catch {}
  });
  $("setupCloseBtn").addEventListener("click", () => setupModal.classList.remove("open"));
  setupModal.addEventListener("click", (e) => { if (e.target === setupModal) setupModal.classList.remove("open"); });

  setupForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      gemini_model: $("geminiModelSelect").value,
      vision_user_name: $("userNameInput").value.trim() || "Sakthi",
      indexed_project_dirs: $("projectDirsInput").value.trim(),
    };
    const k = $("geminiKeyInput").value.trim();
    if (k) payload.gemini_api_key = k;
    try {
      const res = await fetch("/api/config/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify(payload),
      });
      const d = await res.json();
      $("setupFeedback").textContent = res.ok ? "Saved & active!" : (d.detail || "Save failed");
      if (res.ok) { $("geminiKeyInput").value = ""; refreshHealth(); setTimeout(() => setupModal.classList.remove("open"), 700); }
    } catch { $("setupFeedback").textContent = "Network error"; }
  });

  // Voice Mic
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  micBtn.addEventListener("click", () => {
    unlockAudio();
    if (!SpeechRec) { showToast("Use Chrome for voice input."); return; }
    if (rec) { rec.stop(); rec = null; micBtn.classList.remove("listening"); setState("standby"); return; }
    rec = new SpeechRec();
    rec.lang = "en-US";
    rec.interimResults = false;
    micBtn.classList.add("listening");
    setState("listening");
    rec.onresult = (e) => sendMessage(e.results[0][0].transcript);
    rec.onerror = () => setState("standby");
    rec.onend = () => { micBtn.classList.remove("listening"); rec = null; };
    rec.start();
  });

  coreCanvas.addEventListener("click", () => {
    if (currentSource) { try { currentSource.stop(); } catch {} setState("standby"); }
    else runVoicePreview();
  });

  // ---- High-DPI Canvas Resize ----
  let cw = 320, ch = 290;
  function resizeCore() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = coreCanvas.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      cw = rect.width;
      ch = rect.height;
      coreCanvas.width = Math.round(cw * dpr);
      coreCanvas.height = Math.round(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }
  window.addEventListener("resize", resizeCore);
  resizeCore();

  // ---- Render Precision Mechanical VISION Arc Reactor ----
  function renderReactor() {
    time += 0.016;
    if (analyser) {
      analyser.getByteFrequencyData(freqBins);
      let s = 0;
      for (let i = 0; i < freqBins.length; i++) s += freqBins[i];
      targetAmp = Math.min(1, s / freqBins.length / 110);
    } else if (hudState === "speaking") {
      targetAmp = 0.45 + 0.25 * Math.abs(Math.sin(time * 7));
    } else if (hudState === "listening") {
      targetAmp = 0.4 + 0.14 * Math.sin(time * 8);
    } else if (hudState === "thinking") {
      targetAmp = 0.3 + 0.1 * Math.sin(time * 6);
    } else {
      targetAmp = 0.08 + 0.03 * Math.sin(time * 2);
    }
    amplitude += (targetAmp - amplitude) * 0.18;

    const cx = cw / 2;
    const cy = ch / 2;
    const R = Math.min(cw, ch) * 0.43;
    const accent = hudState === "speaking" ? "#ffcb57" : (hudState === "thinking" ? "#8c9cff" : "#46d6ff");

    ctx.clearRect(0, 0, cw, ch);

    // Subtle plasma backing
    const bg = ctx.createRadialGradient(cx, cy, R * 0.2, cx, cy, R * 1.18);
    bg.addColorStop(0, "rgba(47, 128, 255, 0.28)");
    bg.addColorStop(0.55, hudState === "speaking" ? "rgba(255, 195, 70, 0.14)" : "rgba(70, 214, 255, 0.1)");
    bg.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = bg;
    ctx.beginPath();
    ctx.arc(cx, cy, R * 1.18, 0, Math.PI * 2);
    ctx.fill();

    // Outer armored electric-cyan segmented arc ring
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(time * (hudState === "thinking" ? 0.5 : 0.16));
    const outerSegs = [
      [0.12, 1.35],
      [1.62, 2.95],
      [3.22, 4.5],
      [4.78, 5.95],
    ];
    for (const [s, e] of outerSegs) {
      ctx.strokeStyle = "rgba(70, 214, 255, 0.88)";
      ctx.lineWidth = 8.5;
      ctx.beginPath();
      ctx.arc(0, 0, R * (0.97 + amplitude * 0.03), s, e);
      ctx.stroke();

      ctx.strokeStyle = "rgba(180, 240, 255, 0.65)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, R * 1.03, s + 0.1, e - 0.1);
      ctx.stroke();
    }
    ctx.restore();

    // 100 crisp radial tick marks (audio-reactive when speaking/listening!)
    ctx.save();
    ctx.translate(cx, cy);
    const ticks = 96;
    for (let i = 0; i < ticks; i++) {
      const a = (i / ticks) * Math.PI * 2 - time * 0.08;
      const bin = analyser ? freqBins[i % freqBins.length] / 255 : Math.abs(Math.sin(i * 0.5 + time * 4)) * amplitude;
      const r1 = R * 0.84;
      const r2 = r1 + (i % 6 === 0 ? 11 : 6) + bin * 14;
      ctx.strokeStyle = i % 6 === 0 ? accent : "rgba(140, 224, 255, 0.72)";
      ctx.lineWidth = i % 6 === 0 ? 2 : 1.1;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * r1, Math.sin(a) * r1);
      ctx.lineTo(Math.cos(a) * r2, Math.sin(a) * r2);
      ctx.stroke();
    }
    ctx.restore();

    // Amber-orange counter-rotating precision arc
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-time * 0.34);
    ctx.strokeStyle = "#ff9f2e";
    ctx.lineWidth = 3.2;
    ctx.beginPath();
    ctx.arc(0, 0, R * 0.79, 0.4, 1.55);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0, R * 0.79, 3.6, 4.1);
    ctx.stroke();
    ctx.restore();

    // Inner cobalt stabilizer rings
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-time * 0.22);
    ctx.strokeStyle = "rgba(62, 134, 255, 0.88)";
    ctx.lineWidth = 10;
    for (let i = 0; i < 3; i++) {
      const s = i * (Math.PI * 2 / 3) + 0.18;
      ctx.beginPath();
      ctx.arc(0, 0, R * 0.67, s, s + 1.45);
      ctx.stroke();
    }
    ctx.restore();

    // Dark-glass inner iris backing for crisp "VISION" text
    ctx.fillStyle = "rgba(6, 16, 30, 0.88)";
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.56, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    // Mini top-left rotary ring
    renderMiniRing();
    // Right radar scope
    renderRadar();

    requestAnimationFrame(renderReactor);
  }

  function renderMiniRing() {
    const w = miniCanvas.width, h = miniCanvas.height, cx = w / 2, cy = h / 2;
    mctx.clearRect(0, 0, w, h);
    mctx.save();
    mctx.translate(cx, cy);
    mctx.rotate(time * 0.4);
    mctx.strokeStyle = "rgba(70, 214, 255, 0.4)";
    mctx.lineWidth = 3;
    for (let i = 0; i < 4; i++) {
      mctx.beginPath();
      mctx.arc(0, 0, 62, i * 1.57 + 0.1, i * 1.57 + 1.15);
      mctx.stroke();
    }
    mctx.restore();
    mctx.save();
    mctx.translate(cx, cy);
    mctx.rotate(-time * 0.7);
    mctx.strokeStyle = "rgba(255, 159, 46, 0.72)";
    mctx.lineWidth = 2;
    mctx.setLineDash([4, 6]);
    mctx.beginPath();
    mctx.arc(0, 0, 48, 0, Math.PI * 2);
    mctx.stroke();
    mctx.restore();
  }

  function renderRadar() {
    const w = radarCanvas.width, h = radarCanvas.height, cx = w / 2, cy = h / 2, r = 74;
    rctx.clearRect(0, 0, w, h);

    // Concentric rings + crosshairs
    rctx.strokeStyle = "rgba(70, 214, 255, 0.35)";
    rctx.lineWidth = 1;
    [24, 48, r].forEach((rr) => {
      rctx.beginPath();
      rctx.arc(cx, cy, rr, 0, Math.PI * 2);
      rctx.stroke();
    });
    rctx.beginPath();
    rctx.moveTo(cx - r, cy); rctx.lineTo(cx + r, cy);
    rctx.moveTo(cx, cy - r); rctx.lineTo(cx, cy + r);
    rctx.stroke();

    // Rotating sonar sweep
    const sa = time * 1.25;
    rctx.save();
    rctx.translate(cx, cy);
    rctx.rotate(sa);
    const sweep = rctx.createLinearGradient(0, 0, r, -24);
    sweep.addColorStop(0, "rgba(70, 214, 255, 0.45)");
    sweep.addColorStop(1, "rgba(70, 214, 255, 0)");
    rctx.fillStyle = sweep;
    rctx.beginPath();
    rctx.moveTo(0, 0);
    rctx.arc(0, 0, r, -0.55, 0);
    rctx.closePath();
    rctx.fill();
    rctx.restore();

    // Live Node Blips
    const blips = [
      { ang: 0.7, dist: 38, on: liveNodes.laptop, col: "#34f5a8" },
      { ang: 2.3, dist: 52, on: liveNodes.drive, col: "#46d6ff" },
      { ang: 4.1, dist: 30, on: liveNodes.ml, col: "#ffcb57" },
      { ang: 5.4, dist: 58, on: liveNodes.phone, col: "#46d6ff" },
    ];
    for (const b of blips) {
      const bx = cx + Math.cos(b.ang) * b.dist;
      const by = cy + Math.sin(b.ang) * b.dist;
      rctx.fillStyle = b.on ? b.col : "rgba(255, 170, 68, 0.4)";
      rctx.beginPath();
      rctx.arc(bx, by, b.on ? 3.5 : 2.5, 0, Math.PI * 2);
      rctx.fill();
    }
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  refreshHealth();
  refreshVault();
  setInterval(refreshHealth, 6000);
  connectWS();
  renderReactor();
})();
