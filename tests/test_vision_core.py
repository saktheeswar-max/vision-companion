from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from brain.config import Settings
from brain.main import create_app
from brain.memory.store import MemoryStore
from laptop_agent.tools.pc_control import is_command_dangerous, run_safe_command
from laptop_agent.tools.project_indexer import ProjectIndexer
from laptop_agent.voice.speaker_verify import VoiceprintVerifier


def _make_voice_signal(f0_hz: float, duration: float = 2.0, sr: int = 16000, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.linspace(0.0, duration, int(sr * duration), endpoint=False, dtype=np.float32)
    # Rich harmonic signal simulating vocal tract formants
    sig = (
        0.55 * np.sin(2 * np.pi * f0_hz * t)
        + 0.30 * np.sin(2 * np.pi * (2 * f0_hz) * t + 0.3)
        + 0.18 * np.sin(2 * np.pi * (3 * f0_hz) * t + 0.7)
        + 0.10 * np.sin(2 * np.pi * (5 * f0_hz) * t)
        + 0.02 * rng.standard_normal(t.size).astype(np.float32)
    )
    # Subtle amplitude envelope mimicking speech syllables
    env = 0.65 + 0.35 * np.sin(2 * np.pi * 2.3 * t)
    return (sig * env).astype(np.float32)


def test_memory_store_crud_and_hybrid_search(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem.db")
    try:
        store.upsert_fact("hardware", "phone", "Samsung S23 Ultra")
        store.upsert_fact("storage", "cloud_drive", "5TB Google Drive")
        store.add_episode("user", "Remind me about the Stark arc HUD design.", device="phone")
        store.index_project_file(
            project_name="VISION",
            file_path="hud/stark_hud.py",
            chunks=["Acrylic blurred overlay with Mind-Stone pulsing core and rotating arcs."],
            source="laptop",
        )
        rid = store.add_reminder("Buy USB-C cable", due_at="tomorrow")

        stats = store.get_stats()
        assert stats["facts"] == 2
        assert stats["episodes"] == 1
        assert stats["project_chunks"] == 1
        assert stats["pending_reminders"] == 1

        res = store.search_memory("Mind-Stone pulsing HUD")
        assert len(res["projects"]) >= 1
        assert "stark_hud.py" in res["projects"][0]["file_path"]

        fact_res = store.search_memory("Samsung phone")
        assert len(fact_res["facts"]) >= 1
        assert fact_res["facts"][0]["value"] == "Samsung S23 Ultra"

        assert store.complete_reminder(rid) is True
        assert store.get_stats()["pending_reminders"] == 0
    finally:
        store.close()


def test_voiceprint_verifier_owner_accept_impostor_reject(tmp_path: Path) -> None:
    verifier = VoiceprintVerifier(tmp_path / "voiceprint.npz", threshold=0.80)
    owner_clips = [_make_voice_signal(132.0 + i * 2.0, seed=i) for i in range(4)]
    enroll_stats = verifier.enroll(owner_clips, sample_rate=16000)
    assert enroll_stats["ok"] is True
    assert verifier.is_enrolled is True

    # Reload from disk to ensure persistence works
    reloaded = VoiceprintVerifier(tmp_path / "voiceprint.npz", threshold=0.80)
    owner_test = _make_voice_signal(134.0, seed=99)
    impostor_test = _make_voice_signal(310.0, seed=42)

    ok_owner, score_owner = reloaded.verify(owner_test, sample_rate=16000)
    ok_imp, score_imp = reloaded.verify(impostor_test, sample_rate=16000)

    assert score_owner > score_imp
    assert ok_owner is True
    assert ok_imp is False


def test_project_indexer_and_pc_safety(tmp_path: Path) -> None:
    proj = tmp_path / "demo_project"
    proj.mkdir()
    (proj / "README.md").write_text("# Demo Project\nUses quantum telemetry sensors for drone control.", encoding="utf-8")
    (proj / "ignore.bin").write_bytes(b"\x00\x01\x02")

    indexer = ProjectIndexer()
    scanned = indexer.scan_directory(proj)
    assert len(scanned) == 1
    assert scanned[0]["project_name"] == "demo_project"
    assert "quantum telemetry" in scanned[0]["chunks"][0]

    assert is_command_dangerous("Remove-Item -Recurse C:\\Temp") is True
    unconfirmed = run_safe_command("Write-Output hello", confirmed=False)
    assert unconfirmed["ok"] is False
    assert unconfirmed["requires_confirmation"] is True

    blocked = run_safe_command("shutdown /s /t 0", confirmed=True)
    assert blocked["ok"] is False
    assert blocked["blocked"] is True


def test_brain_api_chat_and_node_bridge(tmp_path: Path) -> None:
    cfg = Settings(
        gemini_api_key="",
        vision_auth_token="",
        vision_data_dir=str(tmp_path / "data"),
        vision_models_dir=str(tmp_path / "models"),
        google_drive_credentials_file=str(tmp_path / "missing_creds.json"),
        google_drive_token_file=str(tmp_path / "missing_token.json"),
    )
    app = create_app(cfg)
    client = TestClient(app)

    # 1. Health endpoint
    h = client.get("/api/health")
    assert h.status_code == 200
    hd = h.json()
    assert hd["status"] == "online"
    assert hd["name"] == "VISION"
    assert hd["laptop_online"] is False

    # 2. Web HUD & installable PWA assets served at /
    hud_html = client.get("/")
    assert hud_html.status_code == 200
    assert "VISION" in hud_html.text

    manifest = client.get("/manifest.json")
    assert manifest.status_code == 200
    mdata = manifest.json()
    assert len(mdata["icons"]) >= 2

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "fetch" in sw.text

    for icon_path in ("/icon-192.png", "/icon-512.png"):
        icon = client.get(icon_path)
        assert icon.status_code == 200
        assert icon.content[:4] == b"\x89PNG"

    # 3. Local chat remembers and recalls a fact with zero API key
    r1 = client.post("/api/chat", json={"message": "remember favorite project is VISION Mark VIII", "device": "phone_pwa"})
    assert r1.status_code == 200
    assert "Stored" in r1.json()["reply"]

    r2 = client.post("/api/chat", json={"message": "what is my favorite project", "device": "phone_pwa"})
    assert r2.status_code == 200
    assert "VISION Mark VIII" in r2.json()["reply"]

    # 4. Offline laptop graceful fallback
    r3 = client.post("/api/chat", json={"message": "laptop status", "device": "phone_pwa"})
    assert r3.status_code == 200
    assert "offline" in r3.json()["reply"].lower()

    # 5. WebSocket node bridge connects & disconnects cleanly
    with client.websocket_connect("/ws/node/laptop") as ws:
        ws.send_json({"type": "hello", "capabilities": ["system_stats"], "meta": {"cpu_percent": 12}})
        ack = ws.receive_json()
        assert ack["type"] == "hello_ack"
        h_online = client.get("/api/health").json()
        assert h_online["laptop_online"] is True

    h_after = client.get("/api/health").json()
    assert h_after["laptop_online"] is False


def test_config_keys_endpoint_masks_and_persists(tmp_path: Path) -> None:
    cfg = Settings(
        gemini_api_key="",
        vision_auth_token="",
        vision_data_dir=str(tmp_path / "data"),
        vision_models_dir=str(tmp_path / "models"),
        google_drive_credentials_file=str(tmp_path / "missing_creds.json"),
        google_drive_token_file=str(tmp_path / "missing_token.json"),
    )
    app = create_app(cfg)
    client = TestClient(app)

    s0 = client.get("/api/config/status")
    assert s0.status_code == 200
    assert s0.json()["gemini_configured"] is False

    upd = client.post(
        "/api/config/keys",
        json={
            "gemini_api_key": "AIzaSyTestKeyValue9876",
            "gemini_model": "gemini-3.5-flash",
            "vision_user_name": "Boss",
            "indexed_project_dirs": "D:\\DemoProj",
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["ok"] is True
    assert body["gemini_configured"] is True
    assert body["gemini_key_masked"] == "AIza••••9876"
    assert "AIzaSyTestKeyValue9876" not in str(body)

    env_file = tmp_path / ".env"
    assert env_file.exists()
    content = env_file.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=AIzaSyTestKeyValue9876" in content
    assert "VISION_USER_NAME=Boss" in content


def test_inline_wake_command_extraction() -> None:
    from laptop_agent.main import _extract_inline_command, _is_stop_phrase

    assert _extract_inline_command("Hey Vision, what is my battery status?") == "what is my battery status"
    assert _extract_inline_command("ok vision open calculator") == "open calculator"
    assert _extract_inline_command("Hey Vision") == ""
    assert _extract_inline_command("vision.") == ""
    assert _is_stop_phrase("thank you vision") is True
    assert _is_stop_phrase("stop") is True
    assert _is_stop_phrase("check my project") is False


def test_extended_laptop_control_and_network_info(tmp_path: Path) -> None:
    from laptop_agent.tools.pc_control import (
        _discover_installed_apps,
        get_running_apps,
        list_directory,
        write_note,
    )

    # list_directory
    (tmp_path / "alpha.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    ld = list_directory(str(tmp_path))
    assert ld["ok"] is True
    assert ld["entries"][0]["name"] == "sub"
    assert ld["entries"][0]["is_dir"] is True

    # write_note (sanitizes traversal attempts)
    wn = write_note("../secret_note.md", "Project update", notes_dir=str(tmp_path / "notes"))
    assert wn["ok"] is True
    assert Path(wn["path"]).parent == (tmp_path / "notes").resolve()
    assert Path(wn["path"]).read_text(encoding="utf-8") == "Project update"

    # get_running_apps
    ra = get_running_apps(limit=5)
    assert ra["ok"] is True
    assert len(ra["apps"]) >= 1

    # _discover_installed_apps returns dict safely
    apps = _discover_installed_apps()
    assert isinstance(apps, dict)

    # /api/network/info returns tunnel URL when present
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "tunnel_url.txt").write_text("https://demo-vision.trycloudflare.com", encoding="utf-8")
    cfg = Settings(
        gemini_api_key="",
        vision_auth_token="",
        vision_data_dir=str(data_dir),
        vision_models_dir=str(tmp_path / "models"),
        google_drive_credentials_file=str(tmp_path / "missing.json"),
        google_drive_token_file=str(tmp_path / "missing_tok.json"),
    )
    client = TestClient(create_app(cfg))
    net = client.get("/api/network/info")
    assert net.status_code == 200
    assert net.json()["public_https_url"] == "https://demo-vision.trycloudflare.com"


def test_learning_engine_slang_rl_and_macros(tmp_path: Path) -> None:
    from brain.memory.learning import LearningEngine

    store = MemoryStore(tmp_path / "learn.db")
    try:
        le = LearningEngine(store)
        assert le.get_active_policy()["tone"] == "balanced_stark"

        # Implicit slang learning
        evs = le.observe_user_message("When I say macha I mean my close friend")
        assert any(e["event"] == "slang_learned" for e in evs)
        assert le.list_slang()[0]["phrase"] == "macha"

        # Implicit RL style update -> casual_slang & ultra_brief
        le.observe_user_message("talk casual bro style")
        le.observe_user_message("too long, keep it short")
        policy = le.get_active_policy()
        assert policy["tone"] == "casual_slang"
        assert policy["length"] == "ultra_brief"

        # Explicit positive reward & macro tracking
        fb = le.record_feedback("hey", "yo", 1.0)
        assert fb["ok"] is True
        le.save_macro("morning", ["check battery", "list reminders"])
        assert le.record_macro_outcome("morning", True) is True
        assert le.list_macros()[0]["success_count"] == 2

        ctx = le.build_prompt_context("hey macha")
        assert "macha" in ctx
        assert "casual_slang" in ctx
        assert "morning" in ctx
    finally:
        store.close()


def test_web_search_parser_and_phone_actions_api(tmp_path: Path) -> None:
    from brain.tools.web_search import _parse_ddg_html
    from laptop_agent.tools.browser_agent import _is_blocked_target

    sample_html = """
    <div class="result">
      <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fai">Example AI</a>
      <div class="result__snippet">Fast personal companion docs.</div>
    </div>
    """
    parsed = _parse_ddg_html(sample_html, max_results=5)
    assert len(parsed) == 1
    assert parsed[0]["url"] == "https://example.com/ai"
    assert "companion" in parsed[0]["snippet"]

    # Security guardrail refuses CAPTCHA / security key bypass clicks
    assert _is_blocked_target("Verify you are human") is True
    assert _is_blocked_target("Submit security key") is True
    assert _is_blocked_target("Send message") is False

    # Learning API + phone contact resolution
    cfg = Settings(
        gemini_api_key="",
        vision_auth_token="",
        vision_data_dir=str(tmp_path / "data"),
        vision_models_dir=str(tmp_path / "models"),
        google_drive_credentials_file=str(tmp_path / "missing.json"),
        google_drive_token_file=str(tmp_path / "missing_tok.json"),
    )
    app = create_app(cfg)
    client = TestClient(app)

    r_slang = client.post("/api/learning/slang", json={"phrase": "da", "meaning": "friendly casual suffix"})
    assert r_slang.status_code == 200
    assert r_slang.json()["ok"] is True

    r_fb = client.post("/api/learning/feedback", json={"user_msg": "hi", "assistant_reply": "yo", "reward": 1.0})
    assert r_fb.status_code == 200
    assert r_fb.json()["ok"] is True

    r_sum = client.get("/api/learning/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["feedback_count"] == 1
    assert len(r_sum.json()["slang"]) == 1

    # Save contact number and confirm phone_call resolves it cleanly into tel: action card
    app.state.memory.upsert_fact("contacts", "Arun phone number", "+919876543210")
    import asyncio
    call_res = asyncio.run(app.state.tools.phone_call("Arun", confirmed=False))
    assert call_res["ok"] is True
    assert call_res["client_action"]["href"] == "tel:+919876543210"
    assert call_res["requires_confirmation"] is True

    wa_res = asyncio.run(app.state.tools.phone_whatsapp("Arun", "Hey macha"))
    assert wa_res["ok"] is True
    assert "wa.me/919876543210" in wa_res["client_action"]["href"]


def test_online_ml_core_and_extended_telemetry(tmp_path: Path) -> None:
    from brain.memory.ml_core import OnlineMLCore
    from laptop_agent.tools.pc_control import get_system_stats

    store = MemoryStore(tmp_path / "ml.db")
    try:
        ml = OnlineMLCore(store)
        p1 = ml.predict_intent("check my laptop cpu ram battery")
        assert p1["label"] == "system_status"
        assert p1["confidence"] > 0.2

        # Online weight training updates metrics & accuracy
        ml.train_online("tell me weather online", "web_search", was_correct=True)
        ml.record_mistake("call friend", "phone_call", "number missing", "asked user to save contact")
        corr = ml.learn_from_correction("open mail", "wrong app", "search the web for gmail")
        assert corr["ok"] is True

        metrics = ml.get_metrics()
        assert metrics["training_steps"] == 2
        assert metrics["self_corrections"] == 2
        assert metrics["mistakes_logged"] == 2

        ctx = ml.build_ml_context("check battery")
        assert "Online ML Intent Prediction" in ctx
        assert "ML Self-Correction Memory" in ctx
    finally:
        store.close()

    # Check live telemetry schema
    stats = get_system_stats()
    assert stats["ok"] is True
    assert "swap_percent" in stats
    assert "uptime_seconds" in stats
    assert "net_up_bps" in stats
    assert "net_down_bps" in stats
    assert isinstance(stats["disks"], list)

    # /api/health exposes ml_metrics
    cfg = Settings(
        gemini_api_key="",
        vision_auth_token="",
        vision_data_dir=str(tmp_path / "data"),
        vision_models_dir=str(tmp_path / "models"),
        google_drive_credentials_file=str(tmp_path / "missing.json"),
        google_drive_token_file=str(tmp_path / "missing_tok.json"),
    )
    client = TestClient(create_app(cfg))
    h = client.get("/api/health").json()
    assert "ml_metrics" in h
    assert h["ml_metrics"]["accuracy_pct"] == 100.0


def test_stark_hud_window_offscreen() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from laptop_agent.hud.stark_hud import StarkHudWindow

    qt_app = QApplication.instance() or QApplication([])
    hud = StarkHudWindow()
    hud.set_state("SPEAKING", "VISION systems nominal.")
    hud.set_amplitude(0.65)
    assert hud.width() == 760
    assert hud.height() == 440
    # Actually execute paintEvent() end-to-end to catch any QPainter/gradient errors
    pixmap = hud.grab()
    assert not pixmap.isNull()
    assert pixmap.width() == 760
    hud.close()
    assert qt_app is not None
