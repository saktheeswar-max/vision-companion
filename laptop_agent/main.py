from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
import time
from typing import Optional

_WAKE_PREFIX_RE = re.compile(r"^\s*(?:hey|ok|okay|hi|yo)?\s*,?\s*vision\b[\s,.:!?-]*", re.IGNORECASE)
_STOP_PHRASES = (
    "thanks",
    "thank you",
    "that's all",
    "thats all",
    "nothing else",
    "stop listening",
    "never mind",
    "nevermind",
    "goodbye",
    "bye",
    "close",
    "sleep",
    "dismiss",
)


def _extract_inline_command(wake_text: str) -> str:
    """Strip leading wake phrase (e.g., 'Hey Vision, what time is it') and return inline command."""
    if not wake_text:
        return ""
    stripped = _WAKE_PREFIX_RE.sub("", wake_text.strip(), count=1).strip(" ,.:!?-")
    return stripped if len(stripped) >= 3 else ""


def _is_stop_phrase(text: str) -> bool:
    lower = text.strip().lower()
    if not lower:
        return True
    if lower in ("stop", "no", "nope", "done", "exit"):
        return True
    return any(p in lower for p in _STOP_PHRASES)

import httpx
import websockets
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from brain.config import Settings, get_settings
from laptop_agent.hud.stark_hud import StarkHudWindow
from laptop_agent.tools.pc_control import dispatch_node_command, get_system_stats
from laptop_agent.tools.project_indexer import ProjectIndexer
from laptop_agent.voice.speaker_verify import VoiceprintVerifier
from laptop_agent.voice.speech_io import SpeechIO
from laptop_agent.voice.wake_word import WakeWordListener


def _build_tray_icon() -> QIcon:
    px = QPixmap(64, 64)
    px.fill(QColor(0, 0, 0, 0))
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(10, 22, 38, 255))
    p.setPen(QColor(75, 227, 255, 255))
    p.drawEllipse(4, 4, 56, 56)
    p.setBrush(QColor(255, 207, 86, 255))
    p.setPen(QColor(255, 248, 214, 255))
    p.drawEllipse(20, 20, 24, 24)
    p.end()
    return QIcon(px)


class VisionLaptopAgent:
    """Connects the Windows laptop (HUD, Voice Lock, PC Control, Project Indexer) to VISION Brain."""

    def __init__(self, settings: Settings, hud: StarkHudWindow) -> None:
        self.settings = settings
        self.hud = hud
        self.verifier = VoiceprintVerifier(
            settings.voiceprint_path,
            threshold=settings.voice_verify_threshold,
        )
        self.speech = SpeechIO(voice=settings.tts_voice)
        self.indexer = ProjectIndexer()
        self.listener = WakeWordListener(
            verifier=self.verifier,
            on_wake=self._on_wake_triggered,
            on_rejected=self._on_voice_rejected,
        )
        self._busy = threading.Lock()
        self._stop = False

    def _ws_node_url(self) -> str:
        base = self.settings.brain_url.rstrip("/")
        if base.startswith("https://"):
            ws_base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            ws_base = "ws://" + base[len("http://") :]
        else:
            ws_base = "ws://" + base
        tok = self.settings.vision_auth_token
        return f"{ws_base}/ws/node/laptop?token={tok}"

    def _auth_headers(self) -> dict:
        t = self.settings.vision_auth_token
        return {"Authorization": f"Bearer {t}"} if t else {}

    def _on_voice_rejected(self, score: float) -> None:
        self.hud.sig_set_telemetry.emit(f"VOICE LOCK REJECTED ({score:.2f} < {self.settings.voice_verify_threshold:.2f})")

    def _on_wake_triggered(self, transcript: str, score: float) -> None:
        if not self._busy.acquire(blocking=False):
            return
        threading.Thread(target=self._run_voice_turn, args=(transcript, score), daemon=True).start()

    def trigger_manual_wake(self) -> None:
        if not self._busy.acquire(blocking=False):
            return
        threading.Thread(target=self._run_voice_turn, args=("", -1.0), daemon=True).start()

    def _run_voice_turn(self, wake_text: str, score: float) -> None:
        self.listener.pause()
        try:
            lock_msg = f"VOICE VERIFIED ({score:.2f})" if score >= 0 else "VOICE LOCK: UNENROLLED"
            self.hud.sig_set_telemetry.emit(f"{lock_msg}  |  NODE: LAPTOP")
            self.hud.sig_show_hud.emit()

            inline_query = _extract_inline_command(wake_text)
            for turn_idx in range(6):
                if turn_idx == 0 and inline_query:
                    query = inline_query
                else:
                    prompt_label = "Listening, Sir..." if turn_idx == 0 else "Listening for follow-up..."
                    self.hud.sig_set_state.emit("LISTENING", prompt_label)
                    audio = self.speech.record_command(
                        max_seconds=8.0,
                        silence_seconds=1.1,
                        initial_silence_timeout=4.5,
                        on_amplitude=lambda a: self.hud.sig_set_amplitude.emit(a),
                    )
                    if audio.size == 0:
                        if turn_idx == 0:
                            self.hud.sig_set_state.emit("STANDBY", "No command detected.")
                            time.sleep(0.6)
                        break
                    query = self.speech.transcribe(audio).strip()
                    if not query:
                        if turn_idx == 0:
                            self.hud.sig_set_state.emit("STANDBY", "Didn't catch that.")
                            time.sleep(0.6)
                        break
                    if _is_stop_phrase(query):
                        self.hud.sig_set_state.emit("STANDBY", "Standing by, Sir.")
                        time.sleep(0.6)
                        break

                self.hud.sig_set_state.emit("THINKING", f"\"{query}\"")
                resp = httpx.post(
                    self.settings.brain_url.rstrip("/") + "/api/chat",
                    json={"message": query, "device": "laptop", "include_audio": True},
                    headers=self._auth_headers(),
                    timeout=45.0,
                )
                data = resp.json()
                reply = str(data.get("reply", "Done."))
                audio_b64 = data.get("audio_base64")

                self.hud.sig_set_state.emit("SPEAKING", reply)
                if audio_b64:
                    self.speech.play_base64_mp3(
                        audio_b64,
                        on_amplitude=lambda a: self.hud.sig_set_amplitude.emit(a),
                    )
                else:
                    time.sleep(min(4.0, max(1.6, len(reply) * 0.04)))

                # Small pause before re-opening mic so speaker tail fades out
                time.sleep(0.25)

            self.hud.sig_set_state.emit("STANDBY", "Standing by, Sir.")
            self.hud.sig_hide_hud.emit()
        except Exception as exc:
            self.hud.sig_set_state.emit("STANDBY", f"Brain unreachable: {exc}")
            time.sleep(1.5)
            self.hud.sig_hide_hud.emit()
        finally:
            self.listener.resume(cooldown=1.4)
            self._busy.release()

    def index_projects_async(self) -> None:
        dirs = self.settings.project_dirs_list
        if not dirs:
            self.hud.sig_set_telemetry.emit("Set INDEXED_PROJECT_DIRS in .env to sync projects")
            return

        def worker() -> None:
            try:
                res = self.indexer.sync_to_brain(
                    dirs,
                    brain_url=self.settings.brain_url,
                    auth_token=self.settings.vision_auth_token,
                )
                self.hud.sig_set_telemetry.emit(
                    f"INDEXED {res['files_indexed']} FILES ({res['chunks_indexed']} CHUNKS)"
                )
            except Exception as exc:
                self.hud.sig_set_telemetry.emit(f"INDEX ERROR: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    async def _node_ws_loop(self) -> None:
        url = self._ws_node_url()
        while not self._stop:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                    await ws.send(json.dumps({
                        "type": "hello",
                        "capabilities": [
                            "system_stats",
                            "search_files",
                            "read_file",
                            "open_app",
                            "list_directory",
                            "write_note",
                            "running_apps",
                            "open_url",
                            "browser_open",
                            "browser_search",
                            "browser_click",
                            "browser_type",
                            "browser_read_page",
                            "whatsapp_send",
                            "gui_type_text",
                            "gui_hotkey",
                            "gui_screen_info",
                            "run_command",
                        ],
                        "meta": get_system_stats(),
                    }))
                    self.hud.sig_set_telemetry.emit("LINKED TO BRAIN  |  NODE: LAPTOP ONLINE")

                    async def heartbeat() -> None:
                        while not self._stop:
                            await asyncio.sleep(25)
                            await ws.send(json.dumps({"type": "heartbeat", "meta": get_system_stats()}))

                    hb_task = asyncio.create_task(heartbeat())
                    try:
                        async for raw in ws:
                            msg = json.loads(raw)
                            if msg.get("type") == "command":
                                req_id = msg.get("request_id")
                                action = str(msg.get("action", ""))
                                params = msg.get("params") or {}
                                result = await asyncio.to_thread(dispatch_node_command, action, params)
                                await ws.send(json.dumps({
                                    "type": "command_result",
                                    "request_id": req_id,
                                    "result": result,
                                }))
                    finally:
                        hb_task.cancel()
            except Exception:
                self.hud.sig_set_telemetry.emit("BRAIN OFFLINE — RETRYING...")
                await asyncio.sleep(4.0)

    def start_background(self) -> None:
        self.listener.start()
        threading.Thread(target=lambda: asyncio.run(self._node_ws_loop()), daemon=True, name="vision-node-ws").start()
        if self.settings.project_dirs_list:
            self.index_projects_async()

    def stop(self) -> None:
        self._stop = True
        self.listener.stop()


def main() -> None:
    cfg = get_settings()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    hud = StarkHudWindow()
    agent = VisionLaptopAgent(cfg, hud)

    tray = QSystemTrayIcon(_build_tray_icon(), parent=app)
    tray.setToolTip("VISION — Personal Companion")
    menu = QMenu()

    act_wake = QAction("Wake VISION", menu)
    act_wake.triggered.connect(agent.trigger_manual_wake)
    menu.addAction(act_wake)

    act_demo = QAction("Preview Stark HUD", menu)
    act_demo.triggered.connect(lambda: (
        hud.set_state("SPEAKING", "VISION Mark VIII holographic interface standing by, Sir."),
        hud.show_hud(),
    ))
    menu.addAction(act_demo)

    act_hide = QAction("Hide HUD", menu)
    act_hide.triggered.connect(hud.hide_hud)
    menu.addAction(act_hide)

    mic_paused = {"value": False}
    act_mic = QAction("Pause Wake Mic", menu)

    def toggle_mic() -> None:
        if mic_paused["value"]:
            agent.listener.resume(cooldown=0.4)
            mic_paused["value"] = False
            act_mic.setText("Pause Wake Mic")
            hud.sig_set_telemetry.emit("WAKE MIC: ACTIVE  |  NODE: LAPTOP")
        else:
            agent.listener.pause()
            mic_paused["value"] = True
            act_mic.setText("Resume Wake Mic")
            hud.sig_set_telemetry.emit("WAKE MIC: PAUSED  |  NODE: LAPTOP")

    act_mic.triggered.connect(toggle_mic)
    menu.addAction(act_mic)

    act_index = QAction("Sync Project Index", menu)
    act_index.triggered.connect(agent.index_projects_async)
    menu.addAction(act_index)

    menu.addSeparator()
    act_quit = QAction("Quit VISION", menu)
    act_quit.triggered.connect(lambda: (agent.stop(), app.quit()))
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.show()

    agent.start_background()
    hud.set_state("STANDBY", "VISION online. Say 'Hey Vision' or use the tray menu.")
    hud.show_hud()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(2800, hud.hide_hud)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
