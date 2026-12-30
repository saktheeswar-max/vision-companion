(() => {
  const $ = (id) => document.getElementById(id);

  const ambientCanvas = $("ambientCanvas");
  const actx = ambientCanvas.getContext("2d");
  const coreCanvas = $("coreCanvas");
  const ctx = coreCanvas.getContext("2d");
  const waveCanvas = $("waveCanvas");
  const wctx = waveCanvas.getContext("2d");

  const brainBadge = $("brainBadge");
  const laptopBadge = $("laptopBadge");
  const driveBadge = $("driveBadge");
  const memBadge = $("memBadge");
  const liveClock = $("liveClock");
  const uptimeLabel = $("uptimeLabel");
  const cpuRing = $("cpuRing");
  const ramRing = $("ramRing");
  const battRing = $("battRing");
  const cpuVal = $("cpuVal");
  const ramVal = $("ramVal");
  const battVal = $("battVal");
  const ramDetail = $("ramDetail");
  const nodeLaptop = $("nodeLaptop");
  const nodeDrive = $("nodeDrive");
  const nodeVoice = $("nodeVoice");
  const freqLabel = $("freqLabel");
  const stateLabel = $("stateLabel");
  const subStateLabel = $("subStateLabel");
  const transcriptStream = $("transcriptStream");
  const micBtn = $("micBtn");
  const chatForm = $("chatForm");
  const chatInput = $("chatInput");
  const drawer = $("drawer");
  const factsList = $("factsList");
  const remindersList = $("remindersList");
  const previewFactsList = $("previewFactsList");
  const logList = $("logList");
  const tokenInput = $("tokenInput");
  const checkGemini = $("checkGemini");
  const checkDrive = $("checkDrive");
  const checkVoice = $("checkVoice");
  const checkGeminiSub = $("checkGeminiSub");
  const checkDriveSub = $("checkDriveSub");
  const checkVoiceSub = $("checkVoiceSub");
  const readinessScore = $("readinessScore");
  const openSetupCta = $("openSetupCta");
  const setupModal = $("setupModal");
  const setupForm = $("setupForm");
  const geminiKeyInput = $("geminiKeyInput");
  const geminiModelSelect = $("geminiModelSelect");
  const userNameInput = $("userNameInput");
  const projectDirsInput = $("projectDirsInput");
  const maskedKeyBadge = $("maskedKeyBadge");
  const setupFeedback = $("setupFeedback");
  const toastEl = $("toast");

  const RING_CIRC = 2 * Math.PI * 38;
  let hudState = "standby";
  let amplitude = 0.08;
  let targetAmp = 0.08;
  let rotY = 0;
  let rotX = 0.25;
  let mouseX = 0;
  let mouseY = 0;
  let time = 0;
  let audioCtx = null;
  let analyser = null;
  let freqBins = new Uint8Array(64);
  let currentSource = null;
  let ws = null;
  let toastTimer = null;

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
      listening: "VOICE CAPTURE ACTIVE · ANALYZING",
      thinking: "NEURAL SYNTHESIS · QUERYING CONTEXT",
      speaking: "AUDIO OUTPUT · SYNCHRONIZED HUD",
    };
    subStateLabel.textContent = subText || defaults[next] || "";
    freqLabel.textContent = next.toUpperCase();
  }

  let lastUserMsg = "";

  async function sendFeedback(userMsg, replyText, reward, correction = "", btnEl = null) {
    try {
      const res = await fetch("/api/learning/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ user_msg: userMsg, assistant_reply: replyText, reward, correction }),
      });
      if (res.ok) {
        if (btnEl) btnEl.classList.add("active");
        showToast(reward > 0 ? "RL Policy Reinforced (+1)" : "RL Correction Saved (-1)");
        refreshVault();
      }
    } catch {
      showToast("Failed to save feedback.");
    }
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

    // Clickable Phone Action Cards (Call / WhatsApp deep links for S23 Ultra)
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
        a.textContent = (act.type === "call" ? "📞 " : "💬 ") + (act.label || "Open Action");
        actRow.appendChild(a);
      });
      bubble.appendChild(actRow);
    }

    // RL 👍 / 👎 / Teach feedback buttons under every VISION message
    if (role === "assistant" && tag !== "SYSTEM INIT") {
      const fbRow = document.createElement("div");
      fbRow.className = "msg-feedback";
      const uCopy = lastUserMsg;

      const upBtn = document.createElement("button");
      upBtn.className = "fb-btn";
      upBtn.type = "button";
      upBtn.textContent = "👍";
      upBtn.title = "Good answer (reward +1)";
      upBtn.addEventListener("click", () => sendFeedback(uCopy, text, 1.0, "", upBtn));

      const downBtn = document.createElement("button");
      downBtn.className = "fb-btn";
      downBtn.type = "button";
      downBtn.textContent = "👎";
      downBtn.title = "Needs improvement (reward -1)";
      downBtn.addEventListener("click", () => sendFeedback(uCopy, text, -1.0, "", downBtn));

      const teachBtn = document.createElement("button");
      teachBtn.className = "fb-btn";
      teachBtn.type = "button";
      teachBtn.textContent = "Teach";
      teachBtn.title = "Tell VISION how to improve next time";
      teachBtn.addEventListener("click", () => {
        const corr = window.prompt("How should VISION respond next time?");
        if (corr && corr.trim()) sendFeedback(uCopy, text, -0.8, corr.trim(), teachBtn);
      });

      fbRow.appendChild(upBtn);
      fbRow.appendChild(downBtn);
      fbRow.appendChild(teachBtn);
      bubble.appendChild(fbRow);
    }

    transcriptStream.appendChild(bubble);
    while (transcriptStream.children.length > 24) {
      transcriptStream.removeChild(transcriptStream.firstChild);
    }
    transcriptStream.scrollTop = transcriptStream.scrollHeight;

    const li = document.createElement("li");
    li.textContent = `${role === "user" ? "YOU" : "VISION"}: ${text}`;
    logList.prepend(li);
    while (logList.children.length > 20) logList.removeChild(logList.lastChild);
  }

  function setGauge(ringEl, valEl, pct) {
    if (typeof pct !== "number" || Number.isNaN(pct)) {
      ringEl.style.strokeDashoffset = String(RING_CIRC);
      valEl.textContent = "--";
      return;
    }
    const clamped = Math.max(0, Math.min(100, pct));
    ringEl.style.strokeDashoffset = String(RING_CIRC * (1 - clamped / 100));
    valEl.textContent = `${Math.round(clamped)}%`;
  }

  function setPill(el, label, mode) {
    el.className = `status-pill ${mode || ""}`;
    el.innerHTML = `<span class="dot"></span><span>${label}</span>`;
  }

  function updateNodeRow(el, online, label) {
    el.classList.toggle("online", !!online);
    const badge = el.querySelector(".node-state");
    if (badge) badge.textContent = label;
  }

  function formatUptime(sec) {
    if (sec < 60) return `${Math.round(sec)}s`;
    if (sec < 3600) return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
    return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
  }

  async function refreshHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) throw new Error("health failed");
      const d = await res.json();

      setPill(
        brainBadge,
        d.gemini_configured ? `BRAIN: ${d.gemini_model.replace("gemini-", "G").toUpperCase()}` : "BRAIN: LOCAL",
        d.gemini_configured ? "ok" : "warn"
      );
      setPill(laptopBadge, d.laptop_online ? "LAPTOP: ONLINE" : "LAPTOP: OFFLINE", d.laptop_online ? "ok" : "warn");
      const driveOk = !!(d.drive_status && d.drive_status.authenticated);
      setPill(driveBadge, driveOk ? "DRIVE: LINKED" : "DRIVE: SETUP", driveOk ? "ok" : "warn");

      const mem = d.memory_stats || {};
      memBadge.textContent = `MEM ${(mem.facts || 0) + (mem.project_chunks || 0) + (mem.episodes || 0)}`;
      uptimeLabel.textContent = formatUptime(d.uptime_seconds || 0);

      // Telemetry gauges from laptop node meta
      const laptopNode = (d.connected_nodes || []).find((n) => n.device_id === "laptop");
      if (laptopNode && laptopNode.meta) {
        const m = laptopNode.meta;
        setGauge(cpuRing, cpuVal, m.cpu_percent);
        setGauge(ramRing, ramVal, m.ram_percent);
        setGauge(battRing, battVal, m.battery_percent);
        ramDetail.textContent = `${m.ram_used_gb ?? "--"} / ${m.ram_total_gb ?? "--"} GB RAM · ${m.power_plugged ? "AC" : "BAT"}`;
        updateNodeRow(nodeLaptop, true, "ONLINE");
      } else {
        setGauge(cpuRing, cpuVal, null);
        setGauge(ramRing, ramVal, null);
        setGauge(battRing, battVal, null);
        ramDetail.textContent = "Laptop offline — Drive & Memory stay live.";
        updateNodeRow(nodeLaptop, false, "OFFLINE");
      }

      updateNodeRow(nodeDrive, driveOk, driveOk ? "LINKED" : "SETUP");
      updateNodeRow(nodeVoice, !!d.voiceprint_enrolled, d.voiceprint_enrolled ? "LOCKED" : "PENDING");

      // Readiness checklist
      let readyCount = 0;
      checkGemini.classList.toggle("done", !!d.gemini_configured);
      if (d.gemini_configured) {
        readyCount++;
        checkGeminiSub.textContent = `Active (${d.gemini_model})`;
        openSetupCta.textContent = "Manage API Keys & Settings";
      } else {
        checkGeminiSub.textContent = "Add free key for full reasoning";
        openSetupCta.textContent = "Configure Gemini API Key →";
      }

      checkDrive.classList.toggle("done", driveOk);
      if (driveOk) {
        readyCount++;
        checkDriveSub.textContent = "5TB VISION_Vault linked";
      }

      checkVoice.classList.toggle("done", !!d.voiceprint_enrolled);
      if (d.voiceprint_enrolled) {
        readyCount++;
        checkVoiceSub.textContent = "Locked to your voiceprint";
      }
      readinessScore.textContent = `${readyCount} / 3`;
    } catch {
      setPill(brainBadge, "BRAIN: OFFLINE", "warn");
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
        factsList.innerHTML = "";
        previewFactsList.innerHTML = "";
        if (!facts.length) {
          const empty = '<li class="muted">No stored facts yet. Say "remember ..." to save permanently.</li>';
          factsList.innerHTML = empty;
          previewFactsList.innerHTML = empty;
        } else {
          facts.slice(0, 20).forEach((f, idx) => {
            const li = document.createElement("li");
            li.textContent = `${f.key}: ${f.value}`;
            factsList.appendChild(li);
            if (idx < 4) previewFactsList.appendChild(li.cloneNode(true));
          });
        }
      }
      if (rRes.ok) {
        const { reminders } = await rRes.json();
        remindersList.innerHTML = "";
        if (!reminders.length) {
          remindersList.innerHTML = '<li class="muted">No pending reminders.</li>';
        } else {
          reminders.forEach((r) => {
            const li = document.createElement("li");
            li.textContent = `#${r.id} ${r.text}`;
            remindersList.appendChild(li);
          });
        }
      }
      if (lRes && lRes.ok) {
        const ls = await lRes.json();
        const rlBox = $("rlPolicyBox");
        const slangEl = $("slangList");
        if (rlBox && ls.active_policy) {
          const p = ls.active_policy;
          rlBox.innerHTML = `<li>Tone: <strong>${p.tone}</strong> &middot; Length: <strong>${p.length}</strong><br><span class="muted">Feedback: ${ls.feedback_count || 0} &middot; Avg Reward: ${ls.avg_reward || 0}</span></li>`;
        }
        if (slangEl) {
          slangEl.innerHTML = "";
          if (!ls.slang || !ls.slang.length) {
            slangEl.innerHTML = '<li class="muted">No slang learned yet. Add one above or say "when I say X I mean Y".</li>';
          } else {
            ls.slang.slice(0, 15).forEach((s) => {
              const li = document.createElement("li");
              li.textContent = `"${s.phrase}" → ${s.meaning}`;
              slangEl.appendChild(li);
            });
          }
        }
      }
    } catch {}
  }

  const slangForm = $("slangForm");
  if (slangForm) {
    slangForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const phrase = ($("slangPhraseInput").value || "").trim();
      const meaning = ($("slangMeaningInput").value || "").trim();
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
          showToast(`Learned slang: "${phrase}"`);
          refreshVault();
        }
      } catch {
        showToast("Failed to save slang.");
      }
    });
  }

  // Unlock Web Audio synchronously inside user gestures (Chrome/Edge/S23 Ultra autoplay policy)
  function unlockAudio() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === "suspended") {
        audioCtx.resume().catch(() => {});
      }
      // Play 1-sample silent buffer to fully unlock hardware audio output
      const silent = audioCtx.createBuffer(1, 1, 22050);
      const src = audioCtx.createBufferSource();
      src.buffer = silent;
      src.connect(audioCtx.destination);
      src.start(0);
      if (lRes && lRes.ok) {
        const ls = await lRes.json();
        const rlBox = $("rlPolicyBox");
        const slangEl = $("slangList");
        if (rlBox && ls.active_policy) {
          const p = ls.active_policy;
          rlBox.innerHTML = `<li>Tone: <strong>${p.tone}</strong> &middot; Length: <strong>${p.length}</strong><br><span class="muted">Feedback: ${ls.feedback_count || 0} &middot; Avg Reward: ${ls.avg_reward || 0}</span></li>`;
        }
        if (slangEl) {
          slangEl.innerHTML = "";
          if (!ls.slang || !ls.slang.length) {
            slangEl.innerHTML = '<li class="muted">No slang learned yet. Add one above or say "when I say X I mean Y".</li>';
          } else {
            ls.slang.slice(0, 15).forEach((s) => {
              const li = document.createElement("li");
              li.textContent = `"${s.phrase}" → ${s.meaning}`;
              slangEl.appendChild(li);
            });
          }
        }
      }
    } catch {}
  }

  const slangForm = $("slangForm");
  if (slangForm) {
    slangForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const phrase = ($("slangPhraseInput").value || "").trim();
      const meaning = ($("slangMeaningInput").value || "").trim();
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
          showToast(`Learned slang: "${phrase}"`);
          refreshVault();
        }
      } catch {
        showToast("Failed to save slang.");
      }
    });
  }
  window.addEventListener("pointerdown", unlockAudio, { once: true, passive: true });
  window.addEventListener("keydown", unlockAudio, { once: true, passive: true });

  function speakBrowserFallback(text) {
    const clean = (text || "").replace(/[*_`#>]/g, "").trim();
    if (!clean || !window.speechSynthesis) {
      setState("standby");
      return;
    }
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(clean.slice(0, 600));
      const voices = window.speechSynthesis.getVoices() || [];
      const pick =
        voices.find((v) => /ryan|uk english male|george|daniel|en-gb/i.test(v.name + " " + v.lang)) ||
        voices.find((v) => /^en/i.test(v.lang));
      if (pick) utter.voice = pick;
      utter.rate = 1.02;
      utter.pitch = 0.94;
      setState("speaking", "BROWSER VOICE FALLBACK");
      utter.onend = () => setState("standby");
      utter.onerror = () => setState("standby");
      window.speechSynthesis.speak(utter);
    } catch {
      setState("standby");
    }
  }

  // Audio playback with live AnalyserNode + <audio> fallback + browser SpeechSynthesis fallback
  let fallbackAudioEl = null;
  function playBase64Audio(b64, fallbackText = "") {
    if (!b64) {
      if (fallbackText) speakBrowserFallback(fallbackText);
      else setState("standby");
      return;
    }
    try {
      if (fallbackAudioEl) {
        try { fallbackAudioEl.pause(); } catch {}
        fallbackAudioEl = null;
      }
      if (window.speechSynthesis) {
        try { window.speechSynthesis.cancel(); } catch {}
      }
      if (currentSource) {
        try { currentSource.stop(); } catch {}
        currentSource = null;
      }

      const AC = window.AudioContext || window.webkitAudioContext;
      if (!audioCtx && AC) audioCtx = new AC();
      if (audioCtx && audioCtx.state === "suspended") {
        audioCtx.resume().catch(() => {});
      }

      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);

      if (audioCtx) {
        audioCtx.decodeAudioData(
          bytes.buffer.slice(0),
          (buffer) => {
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
            src.onended = () => {
              analyser = null;
              currentSource = null;
              setState("standby");
            };
            try {
              if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
              src.start(0);
            } catch {
              speakBrowserFallback(fallbackText);
            }
          },
          () => {
            // Fallback to HTML5 <audio> element
            try {
              const el = new Audio(`data:audio/mpeg;base64,${b64}`);
              fallbackAudioEl = el;
              setState("speaking");
              el.onended = () => { fallbackAudioEl = null; setState("standby"); };
              el.onerror = () => { fallbackAudioEl = null; speakBrowserFallback(fallbackText); };
              el.play().catch(() => speakBrowserFallback(fallbackText));
            } catch {
              speakBrowserFallback(fallbackText);
            }
          }
        );
      } else {
        const el = new Audio(`data:audio/mpeg;base64,${b64}`);
        fallbackAudioEl = el;
        setState("speaking");
        el.onended = () => { fallbackAudioEl = null; setState("standby"); };
        el.onerror = () => { fallbackAudioEl = null; speakBrowserFallback(fallbackText); };
        el.play().catch(() => speakBrowserFallback(fallbackText));
      }
    } catch {
      speakBrowserFallback(fallbackText);
    }
  }

  async function runVoicePreview() {
    unlockAudio();
    setState("thinking", "SYNTHESIZING NEURAL VOICE...");
    try {
      const res = await fetch("/api/demo/speak", { method: "POST", headers: authHeaders() });
      const data = await res.json();
      const text = data.text || "VISION online.";
      appendMessage("assistant", text, "VOICE TEST");
      playBase64Audio(data.audio_base64, text);
    } catch {
      setState("standby");
      showToast("Could not synthesize voice preview.");
    }
  }

  function connectWS() {
    if (ws) {
      try { ws.close(); } catch {}
    }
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
          refreshVault();
        } else if (msg.type === "reply_text") {
          const replyText = msg.text || "Done.";
          appendMessage("assistant", replyText, "", msg.client_actions || []);
          setState("speaking", "SYNTHESIZING VOICE...");
          refreshHealth();
          refreshVault();
        } else if (msg.type === "reply_audio") {
          playBase64Audio(msg.audio_base64, msg.text || "");
        } else if (msg.type === "reply") {
          const replyText = msg.text || "Done.";
          appendMessage("assistant", replyText);
          playBase64Audio(msg.audio_base64, replyText);
          refreshHealth();
          refreshVault();
        }
      } catch {}
    };
    ws.onclose = () => {
      if (hudState === "thinking") {
        setState("standby");
        showToast("Reconnecting to VISION Brain...");
      }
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
      ws.send(JSON.stringify({ type: "chat", message: clean, device: "web_hud", include_audio: true }));
      return;
    }
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ message: clean, device: "web_hud", include_audio: true }),
      });
      const data = await res.json();
      const replyText = data.reply || "Done.";
      appendMessage("assistant", replyText, "", data.client_actions || []);
      playBase64Audio(data.audio_base64, replyText);
      refreshHealth();
      refreshVault();
    } catch {
      appendMessage("assistant", "Unable to reach VISION Brain.");
      setState("standby");
    }
  }

  // Setup modal logic
  async function openSetupModal() {
    setupModal.classList.add("open");
    setupFeedback.textContent = "";
    try {
      const res = await fetch("/api/config/status", { headers: authHeaders() });
      if (res.ok) {
        const s = await res.json();
        maskedKeyBadge.textContent = s.gemini_configured ? `Active: ${s.gemini_key_masked}` : "Not set";
        if (s.gemini_model) geminiModelSelect.value = s.gemini_model;
        userNameInput.value = s.vision_user_name || "Sir";
        projectDirsInput.value = s.indexed_project_dirs || "";
      }
      const nRes = await fetch("/api/network/info");
      if (nRes.ok) {
        const net = await nRes.json();
        const httpsEl = $("phoneHttpsUrl");
        const lanEl = $("phoneLanUrl");
        if (httpsEl) httpsEl.textContent = net.public_https_url || "No HTTPS tunnel active (run scripts/start_phone_tunnel.ps1)";
        if (lanEl) lanEl.textContent = net.lan_url ? `Same Wi-Fi: ${net.lan_url}` : "";
      }
      if (lRes && lRes.ok) {
        const ls = await lRes.json();
        const rlBox = $("rlPolicyBox");
        const slangEl = $("slangList");
        if (rlBox && ls.active_policy) {
          const p = ls.active_policy;
          rlBox.innerHTML = `<li>Tone: <strong>${p.tone}</strong> &middot; Length: <strong>${p.length}</strong><br><span class="muted">Feedback: ${ls.feedback_count || 0} &middot; Avg Reward: ${ls.avg_reward || 0}</span></li>`;
        }
        if (slangEl) {
          slangEl.innerHTML = "";
          if (!ls.slang || !ls.slang.length) {
            slangEl.innerHTML = '<li class="muted">No slang learned yet. Add one above or say "when I say X I mean Y".</li>';
          } else {
            ls.slang.slice(0, 15).forEach((s) => {
              const li = document.createElement("li");
              li.textContent = `"${s.phrase}" → ${s.meaning}`;
              slangEl.appendChild(li);
            });
          }
        }
      }
    } catch {}
  }

  const slangForm = $("slangForm");
  if (slangForm) {
    slangForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const phrase = ($("slangPhraseInput").value || "").trim();
      const meaning = ($("slangMeaningInput").value || "").trim();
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
          showToast(`Learned slang: "${phrase}"`);
          refreshVault();
        }
      } catch {
        showToast("Failed to save slang.");
      }
    });
  }

  function closeSetupModal() {
    setupModal.classList.remove("open");
  }

  setupForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    setupFeedback.textContent = "Saving...";
    const payload = {
      gemini_model: geminiModelSelect.value,
      vision_user_name: userNameInput.value.trim() || "Sir",
      indexed_project_dirs: projectDirsInput.value.trim(),
    };
    if (geminiKeyInput.value.trim()) {
      payload.gemini_api_key = geminiKeyInput.value.trim();
    }
    try {
      const res = await fetch("/api/config/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        setupFeedback.textContent = data.detail || "Save failed.";
        return;
      }
      geminiKeyInput.value = "";
      maskedKeyBadge.textContent = data.gemini_configured ? `Active: ${data.gemini_key_masked}` : "Not set";
      setupFeedback.textContent = data.gemini_configured ? "Gemini activated live!" : "Settings saved.";
      showToast(data.gemini_configured ? "Gemini 3.5 Neural Core Activated!" : "Settings updated.");
      refreshHealth();
      setTimeout(closeSetupModal, 900);
    } catch {
      setupFeedback.textContent = "Network error saving config.";
    }
  });

  // Event bindings
  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const v = chatInput.value;
    chatInput.value = "";
    sendMessage(v);
  });

  document.querySelectorAll("[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => sendMessage(btn.dataset.prompt));
  });

  $("testVoiceBtn").addEventListener("click", runVoicePreview);
  $("protoVoiceBtn").addEventListener("click", runVoicePreview);
  $("setupToggleBtn").addEventListener("click", openSetupModal);
  openSetupCta.addEventListener("click", openSetupModal);
  $("setupCloseBtn").addEventListener("click", closeSetupModal);
  setupModal.addEventListener("click", (e) => {
    if (e.target === setupModal) closeSetupModal();
  });

  $("drawerToggle").addEventListener("click", () => {
    drawer.classList.add("open");
    refreshVault();
  });
  $("openVaultLink").addEventListener("click", () => {
    drawer.classList.add("open");
    refreshVault();
  });
  $("drawerClose").addEventListener("click", () => drawer.classList.remove("open"));
  $("refreshVaultBtn").addEventListener("click", () => {
    refreshHealth();
    refreshVault();
    showToast("Telemetry refreshed.");
  });

  async function triggerDriveBackup() {
    showToast("Backing up memory to 5TB Google Drive...");
    try {
      const res = await fetch("/api/drive/backup", { method: "POST", headers: authHeaders() });
      const data = await res.json();
      appendMessage("assistant", data.ok ? "Memory backup uploaded to VISION_Vault/Backups." : (data.message || "Google Drive not linked yet."), "DRIVE");
    } catch {
      showToast("Backup request failed.");
    }
  }
  $("backupDriveBtn").addEventListener("click", triggerDriveBackup);
  $("protoBackupBtn").addEventListener("click", triggerDriveBackup);

  // Voice mic button (Web Speech API)
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  micBtn.addEventListener("click", () => {
    if (!SpeechRec) {
      showToast("Voice input not supported in this browser — type below.");
      return;
    }
    if (rec) {
      rec.stop();
      rec = null;
      micBtn.classList.remove("listening");
      setState("standby");
      return;
    }
    rec = new SpeechRec();
    rec.lang = "en-US";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    micBtn.classList.add("listening");
    setState("listening");
    rec.onresult = (e) => sendMessage(e.results[0][0].transcript);
    rec.onerror = () => setState("standby");
    rec.onend = () => {
      micBtn.classList.remove("listening");
      rec = null;
    };
    rec.start();
  });

  // Clicking the 3D core triggers voice preview or stops speaking
  coreCanvas.addEventListener("click", () => {
    if (currentSource) {
      try { currentSource.stop(); } catch {}
      setState("standby");
    } else {
      runVoicePreview();
    }
  });

  // Parallax mouse/touch tracking
  window.addEventListener("pointermove", (e) => {
    mouseX = (e.clientX / window.innerWidth - 0.5) * 2;
    mouseY = (e.clientY / window.innerHeight - 0.5) * 2;
  });

  // Live clock
  function tickClock() {
    liveClock.textContent = new Date().toLocaleTimeString([], { hour12: false });
  }
  tickClock();
  setInterval(tickClock, 1000);

  // High-DPI Canvas resizing
  let coreW = 420;
  let coreH = 360;
  function resizeCanvases() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    ambientCanvas.width = window.innerWidth * dpr;
    ambientCanvas.height = window.innerHeight * dpr;
    actx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const rect = coreCanvas.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      coreW = rect.width;
      coreH = rect.height;
      coreCanvas.width = Math.round(coreW * dpr);
      coreCanvas.height = Math.round(coreH * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }
  window.addEventListener("resize", resizeCanvases);
  resizeCanvases();

  // Ambient floating bokeh particles
  const bokeh = Array.from({ length: 46 }, () => ({
    x: Math.random() * window.innerWidth,
    y: Math.random() * window.innerHeight,
    r: 0.8 + Math.random() * 2.2,
    vx: (Math.random() - 0.5) * 0.22,
    vy: -0.08 - Math.random() * 0.18,
    alpha: 0.1 + Math.random() * 0.3,
    gold: Math.random() > 0.65,
  }));

  // 3D Fibonacci Neural Sphere Points
  const NODE_COUNT = 138;
  const spherePts = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < NODE_COUNT; i++) {
    const y = 1 - (i / (NODE_COUNT - 1)) * 2;
    const radius = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = golden * i;
    spherePts.push({
      x: Math.cos(theta) * radius,
      y,
      z: Math.sin(theta) * radius,
      phase: Math.random() * Math.PI * 2,
    });
  }

  // Precompute nearest neighbor synaptic connections
  const edges = [];
  for (let i = 0; i < NODE_COUNT; i++) {
    for (let j = i + 1; j < NODE_COUNT; j++) {
      const dx = spherePts[i].x - spherePts[j].x;
      const dy = spherePts[i].y - spherePts[j].y;
      const dz = spherePts[i].z - spherePts[j].z;
      const d2 = dx * dx + dy * dy + dz * dz;
      if (d2 < 0.145) edges.push([i, j]);
    }
  }

  function project3D(x, y, z, rx, ry, rz, radius, cx, cy) {
    // Rotate X
    let y1 = y * Math.cos(rx) - z * Math.sin(rx);
    let z1 = y * Math.sin(rx) + z * Math.cos(rx);
    // Rotate Y
    let x2 = x * Math.cos(ry) + z1 * Math.sin(ry);
    let z2 = -x * Math.sin(ry) + z1 * Math.cos(ry);
    // Rotate Z
    let x3 = x2 * Math.cos(rz) - y1 * Math.sin(rz);
    let y3 = x2 * Math.sin(rz) + y1 * Math.cos(rz);

    const fov = 3.2;
    const scale = fov / (fov + z2 * 0.85);
    return {
      x: cx + x3 * radius * scale,
      y: cy + y3 * radius * scale,
      z: z2,
      scale,
    };
  }

  function draw3DGimbal(cx, cy, r, rx, ry, rz, color, lineWidth, dashed) {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    if (dashed) ctx.setLineDash([6, 8]);
    ctx.beginPath();
    const steps = 84;
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const p = project3D(Math.cos(a), 0, Math.sin(a), rx, ry, rz, r, cx, cy);
      if (i === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    }
    ctx.stroke();
    ctx.restore();

    // Orbiting light packet
    const pa = time * (dashed ? -1.1 : 1.45) + rx * 2;
    const pk = project3D(Math.cos(pa), 0, Math.sin(pa), rx, ry, rz, r, cx, cy);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(pk.x, pk.y, 3.0 * pk.scale, 0, Math.PI * 2);
    ctx.fill();
  }

  function renderAmbient() {
    const w = window.innerWidth;
    const h = window.innerHeight;
    actx.clearRect(0, 0, w, h);
    for (const p of bokeh) {
      p.x += p.vx;
      p.y += p.vy;
      if (p.y < -8) { p.y = h + 8; p.x = Math.random() * w; }
      if (p.x < -8) p.x = w + 8;
      if (p.x > w + 8) p.x = -8;
      actx.fillStyle = p.gold
        ? `rgba(255, 203, 87, ${p.alpha})`
        : `rgba(56, 226, 255, ${p.alpha})`;
      actx.beginPath();
      actx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      actx.fill();
    }
  }

  function renderWaveRibbon() {
    const w = waveCanvas.width;
    const h = waveCanvas.height;
    wctx.clearRect(0, 0, w, h);
    const bars = 40;
    const gap = w / bars;
    for (let i = 0; i < bars; i++) {
      let val;
      if (analyser) {
        val = freqBins[i % freqBins.length] / 255;
      } else {
        val = (0.14 + amplitude * 0.72) * Math.abs(Math.sin(time * 4.5 + i * 0.34));
      }
      const bh = Math.max(4, val * (h - 10));
      const x = i * gap + gap * 0.25;
      const y = (h - bh) / 2;
      const grad = wctx.createLinearGradient(0, y, 0, y + bh);
      grad.addColorStop(0, hudState === "speaking" ? "#ffcb57" : "#38e2ff");
      grad.addColorStop(1, "rgba(56, 226, 255, 0.22)");
      wctx.fillStyle = grad;
      wctx.fillRect(x, y, Math.max(2, gap * 0.5), bh);
    }
  }

  function renderCore() {
    time += 0.016;

    if (analyser) {
      analyser.getByteFrequencyData(freqBins);
      let sum = 0;
      for (let i = 0; i < freqBins.length; i++) sum += freqBins[i];
      targetAmp = Math.min(1, sum / freqBins.length / 115);
    } else if (hudState === "listening") {
      targetAmp = 0.45 + 0.16 * Math.sin(time * 8);
    } else if (hudState === "thinking") {
      targetAmp = 0.34 + 0.12 * Math.sin(time * 6);
    } else if (hudState === "speaking") {
      targetAmp = 0.42 + 0.24 * Math.abs(Math.sin(time * 7));
    } else {
      targetAmp = 0.11 + 0.04 * Math.sin(time * 1.9);
    }
    amplitude += (targetAmp - amplitude) * 0.16;

    const speed = hudState === "thinking" ? 0.022 : hudState === "speaking" ? 0.014 : 0.0065;
    rotY += speed;
    rotX = 0.26 + mouseY * 0.18 + Math.sin(time * 0.7) * 0.06;
    const parallaxY = rotY + mouseX * 0.24;

    const cx = coreW / 2;
    const cy = coreH / 2;
    const baseR = Math.min(coreW, coreH) * 0.33;
    const pulseR = baseR * (1 + amplitude * 0.16);

    ctx.clearRect(0, 0, coreW, coreH);

    // 1. Volumetric multi-layer atmospheric glow
    const halo = ctx.createRadialGradient(cx, cy, baseR * 0.08, cx, cy, baseR * 1.55);
    if (hudState === "speaking") {
      halo.addColorStop(0, `rgba(255, 224, 130, ${0.42 + amplitude * 0.25})`);
      halo.addColorStop(0.38, `rgba(255, 190, 64, ${0.18 + amplitude * 0.12})`);
      halo.addColorStop(0.7, "rgba(56, 226, 255, 0.09)");
      halo.addColorStop(1, "rgba(0,0,0,0)");
    } else if (hudState === "thinking") {
      halo.addColorStop(0, "rgba(138, 155, 255, 0.42)");
      halo.addColorStop(0.45, "rgba(56, 226, 255, 0.18)");
      halo.addColorStop(1, "rgba(0,0,0,0)");
    } else {
      halo.addColorStop(0, `rgba(56, 226, 255, ${0.28 + amplitude * 0.18})`);
      halo.addColorStop(0.42, "rgba(255, 203, 87, 0.12)");
      halo.addColorStop(1, "rgba(0,0,0,0)");
    }
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(cx, cy, baseR * 1.55, 0, Math.PI * 2);
    ctx.fill();

    // 2. Three tilted 3D gyroscopic gimbal rings
    draw3DGimbal(cx, cy, pulseR * 1.32, 0.95 + time * 0.25, time * 0.4, 0.3, "rgba(56, 226, 255, 0.34)", 1.3, true);
    draw3DGimbal(cx, cy, pulseR * 1.2, 0.38, -time * 0.55, 0.85, "rgba(255, 203, 87, 0.46)", 1.5, false);
    draw3DGimbal(cx, cy, pulseR * 1.08, 1.4, time * 0.32, -0.45, "rgba(56, 226, 255, 0.52)", 1.1, false);

    // 3. Radial 72-bar FFT equalizer ring
    const ticks = 72;
    for (let i = 0; i < ticks; i++) {
      const a = (i / ticks) * Math.PI * 2 + rotY * 0.35;
      const bin = analyser ? freqBins[i % freqBins.length] / 255 : Math.abs(Math.sin(i * 0.55 + time * 5.0)) * amplitude;
      const inner = baseR * 1.02;
      const outer = inner + 4 + bin * (baseR * 0.26);
      ctx.strokeStyle =
        hudState === "speaking" && i % 2 === 0
          ? `rgba(255, 208, 92, ${0.4 + bin * 0.6})`
          : `rgba(56, 226, 255, ${0.26 + bin * 0.65})`;
      ctx.lineWidth = i % 6 === 0 ? 2.2 : 1.2;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
      ctx.lineTo(cx + Math.cos(a) * outer, cy + Math.sin(a) * outer);
      ctx.stroke();
    }

    // 4. Project 3D Fibonacci neural sphere points
    const proj = spherePts.map((p) => {
      const breathe = 1 + 0.06 * Math.sin(time * 3 + p.phase) + amplitude * 0.14;
      return project3D(p.x * breathe, p.y * breathe, p.z * breathe, rotX, parallaxY, 0.12, pulseR * 0.86, cx, cy);
    });

    // Draw synaptic web edges
    ctx.lineWidth = 0.85;
    for (const [i, j] of edges) {
      const a = proj[i];
      const b = proj[j];
      const depth = (a.z + b.z) * 0.5;
      const alpha = Math.max(0.03, Math.min(0.42, (1 - (depth + 1) * 0.45) * (0.28 + amplitude * 0.38)));
      ctx.strokeStyle =
        hudState === "speaking"
          ? `rgba(255, 208, 96, ${alpha})`
          : `rgba(74, 226, 255, ${alpha})`;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }

    // Draw depth-sorted glowing neural nodes
    const sorted = proj.slice().sort((a, b) => b.z - a.z);
    for (const p of sorted) {
      const front = Math.max(0.15, Math.min(1, 0.72 - p.z * 0.5));
      const nr = (1.1 + front * 1.9) * (1 + amplitude * 0.25);
      ctx.fillStyle =
        p.z < -0.15
          ? `rgba(255, 232, 162, ${front * 0.92})`
          : `rgba(74, 226, 255, ${front * 0.72})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, nr, 0, Math.PI * 2);
      ctx.fill();
    }

    // 5. Inner Mind-Stone Plasma Core
    const coreR = baseR * (0.24 + amplitude * 0.11);
    const coreGrad = ctx.createRadialGradient(cx - coreR * 0.18, cy - coreR * 0.18, 2, cx, cy, coreR);
    coreGrad.addColorStop(0, "#fffdf2");
    coreGrad.addColorStop(0.35, hudState === "thinking" ? "#aab6ff" : "#ffcf57");
    coreGrad.addColorStop(0.75, "rgba(56, 226, 255, 0.55)");
    coreGrad.addColorStop(1, "rgba(56, 226, 255, 0)");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, coreR, 0, Math.PI * 2);
    ctx.fill();

    renderAmbient();
    renderWaveRibbon();
    requestAnimationFrame(renderCore);
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  refreshHealth();
  refreshVault();
  setInterval(refreshHealth, 8000);
  connectWS();
  renderCore();
})();
