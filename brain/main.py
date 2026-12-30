from __future__ import annotations

import asyncio
import base64
import json
import socket
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from brain.ai_engine import VisionAI, synthesize_speech_mp3
from brain.config import Settings, get_settings
from brain.memory.drive_sync import GoogleDriveVault
from brain.memory.learning import LearningEngine
from brain.memory.ml_core import OnlineMLCore
from brain.memory.store import MemoryStore
from brain.tools.node_bridge import NodeBridge
from brain.tools.registry import ToolRegistry

DEV_DEFAULT_TOKEN = "change-me-to-a-strong-secret"


class ChatRequest(BaseModel):
    message: str
    device: str = "web_hud"
    include_audio: bool = False


class IndexFilePayload(BaseModel):
    project_name: str
    file_path: str
    chunks: List[str] = Field(default_factory=list)
    source: str = "laptop"


class IndexBatchRequest(BaseModel):
    files: List[IndexFilePayload]


class ConfigUpdateRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    indexed_project_dirs: Optional[str] = None
    vision_user_name: Optional[str] = None


class FeedbackRequest(BaseModel):
    user_msg: str = ""
    assistant_reply: str = ""
    reward: float = 1.0
    correction: str = ""
    target_dimension: Optional[str] = None
    preferred_option: Optional[str] = None


class SlangRequest(BaseModel):
    phrase: str
    meaning: str
    context: str = "general"


def _mask_secret(value: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "•" * len(clean)
    return f"{clean[:4]}••••{clean[-4:]}"


def _update_env_file(env_path: Path, updates: Dict[str, str]) -> None:
    """Safely update or append KEY=VALUE entries in a .env file without removing comments."""
    existing_lines: List[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: List[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or get_settings()
    started_at = time.time()

    memory = MemoryStore(cfg.memory_db_path)
    drive = GoogleDriveVault(
        credentials_file=cfg.google_drive_credentials_file,
        token_file=cfg.google_drive_token_file,
        vault_name=cfg.google_drive_vault_name,
    )
    # Cloud container auto-restore from 5TB Google Drive vault when local DB starts empty
    try:
        mstats = memory.get_stats()
        if drive.is_authenticated() and mstats["episodes"] == 0 and mstats["facts"] == 0:
            restored = drive.restore_latest_memory_db(cfg.memory_db_path)
            if restored.get("ok"):
                memory.close()
                memory = MemoryStore(cfg.memory_db_path)
    except Exception:
        pass
    node_bridge = NodeBridge()
    learning = LearningEngine(memory)
    ml_core = OnlineMLCore(memory)
    tools = ToolRegistry(memory=memory, drive=drive, node_bridge=node_bridge, learning=learning)
    ai = VisionAI(settings=cfg, memory=memory, tools=tools, learning=learning, ml_core=ml_core)

    client_sockets: Set[WebSocket] = set()

    app = FastAPI(title="VISION Personal Companion Brain", version="3.0.0")
    app.state.settings = cfg
    app.state.memory = memory
    app.state.learning = learning
    app.state.ml_core = ml_core
    app.state.drive = drive
    app.state.node_bridge = node_bridge
    app.state.tools = tools
    app.state.ai = ai

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _is_token_valid(token: Optional[str]) -> bool:
        if not cfg.vision_auth_token or cfg.vision_auth_token == DEV_DEFAULT_TOKEN:
            return True
        return token == cfg.vision_auth_token

    async def verify_auth(
        authorization: Optional[str] = Header(default=None),
        token: Optional[str] = Query(default=None),
    ) -> None:
        bearer = None
        if authorization and authorization.lower().startswith("bearer "):
            bearer = authorization.split(" ", 1)[1].strip()
        if not _is_token_valid(bearer or token):
            raise HTTPException(status_code=401, detail="Invalid or missing VISION auth token.")

    async def broadcast_clients(payload: Dict[str, Any]) -> None:
        dead = []
        for ws in list(client_sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            client_sockets.discard(ws)

    @app.get("/api/network/info")
    async def network_info() -> Dict[str, Any]:
        lan_ip = "127.0.0.1"
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            lan_ip = sock.getsockname()[0]
            sock.close()
        except Exception:
            pass
        tunnel_file = cfg.data_dir / "tunnel_url.txt"
        public_url = ""
        if tunnel_file.exists():
            candidate = tunnel_file.read_text(encoding="utf-8", errors="ignore").strip()
            if candidate.startswith("https://"):
                public_url = candidate
        return {
            "local_url": f"http://127.0.0.1:{cfg.brain_port}",
            "lan_url": f"http://{lan_ip}:{cfg.brain_port}",
            "public_https_url": public_url,
        }

    @app.get("/api/health")
    async def health() -> Dict[str, Any]:
        return {
            "status": "online",
            "name": cfg.vision_name,
            "user_name": cfg.vision_user_name,
            "gemini_model": cfg.gemini_model,
            "uptime_seconds": round(time.time() - started_at, 1),
            "gemini_configured": ai.gemini_configured,
            "voiceprint_enrolled": cfg.voiceprint_path.exists(),
            "drive_status": drive.status(),
            "connected_nodes": node_bridge.list_nodes(),
            "laptop_online": node_bridge.is_online("laptop"),
            "memory_stats": memory.get_stats(),
            "ml_metrics": ml_core.get_metrics(),
        }

    def _build_config_status() -> Dict[str, Any]:
        return {
            "gemini_configured": ai.gemini_configured,
            "gemini_key_masked": _mask_secret(cfg.gemini_api_key),
            "gemini_model": cfg.gemini_model,
            "indexed_project_dirs": cfg.indexed_project_dirs,
            "vision_user_name": cfg.vision_user_name,
            "tts_voice": cfg.tts_voice,
            "voiceprint_enrolled": cfg.voiceprint_path.exists(),
            "drive_status": drive.status(),
        }

    @app.get("/api/config/status", dependencies=[Depends(verify_auth)])
    async def config_status() -> Dict[str, Any]:
        return _build_config_status()

    @app.post("/api/config/keys", dependencies=[Depends(verify_auth)])
    async def update_config_keys(req: ConfigUpdateRequest, request: Request) -> Dict[str, Any]:
        # Allow direct edits from localhost OR authenticated remote clients
        client_host = request.client.host if request.client else ""
        is_local = client_host in ("127.0.0.1", "::1", "localhost", "testclient")
        if not is_local and cfg.vision_auth_token == DEV_DEFAULT_TOKEN:
            raise HTTPException(
                status_code=403,
                detail="Remote config changes require a custom VISION_AUTH_TOKEN.",
            )

        updates: Dict[str, str] = {}
        if req.gemini_api_key is not None and req.gemini_api_key.strip():
            clean_key = req.gemini_api_key.strip()
            cfg.gemini_api_key = clean_key
            updates["GEMINI_API_KEY"] = clean_key
        if req.gemini_model is not None and req.gemini_model.strip():
            clean_model = req.gemini_model.strip()
            cfg.gemini_model = clean_model
            updates["GEMINI_MODEL"] = clean_model
        if req.indexed_project_dirs is not None:
            clean_dirs = req.indexed_project_dirs.strip()
            cfg.indexed_project_dirs = clean_dirs
            updates["INDEXED_PROJECT_DIRS"] = clean_dirs
        if req.vision_user_name is not None and req.vision_user_name.strip():
            clean_name = req.vision_user_name.strip()
            cfg.vision_user_name = clean_name
            updates["VISION_USER_NAME"] = clean_name

        if updates:
            env_path = cfg.data_dir.parent / ".env"
            _update_env_file(env_path, updates)

        status = _build_config_status()
        status["ok"] = True
        status["updated_keys"] = sorted(updates.keys())
        return status

    @app.post("/api/demo/speak", dependencies=[Depends(verify_auth)])
    async def demo_speak() -> Dict[str, Any]:
        name = cfg.vision_user_name or "Sir"
        mode = f"{cfg.gemini_model} neural core" if ai.gemini_configured else "local neural standby core"
        text = (
            f"Good evening, {name}. VISION holographic interface online on {mode}. "
            "All telemetry gauges and voice subsystems are nominal."
        )
        audio_b64 = None
        try:
            mp3 = await synthesize_speech_mp3(text, voice=cfg.tts_voice)
            if mp3:
                audio_b64 = base64.b64encode(mp3).decode("ascii")
        except Exception:
            audio_b64 = None
        return {"ok": True, "text": text, "audio_base64": audio_b64}

    @app.post("/api/chat", dependencies=[Depends(verify_auth)])
    async def chat_endpoint(req: ChatRequest) -> Dict[str, Any]:
        await broadcast_clients({"type": "hud_state", "state": "thinking", "text": req.message})
        result = await ai.chat(
            message=req.message,
            device=req.device,
            include_audio=req.include_audio,
        )
        await broadcast_clients({
            "type": "sync_turn",
            "device": req.device,
            "user": req.message,
            "reply": result["reply"],
        })
        await broadcast_clients({"type": "hud_state", "state": "standby"})
        return result

    @app.get("/api/memory/stats", dependencies=[Depends(verify_auth)])
    async def memory_stats() -> Dict[str, Any]:
        return memory.get_stats()

    @app.get("/api/memory/facts", dependencies=[Depends(verify_auth)])
    async def memory_facts(category: Optional[str] = None) -> Dict[str, Any]:
        return {"facts": memory.list_facts(category=category)}

    @app.get("/api/memory/reminders", dependencies=[Depends(verify_auth)])
    async def memory_reminders(status: str = "pending") -> Dict[str, Any]:
        return {"reminders": memory.list_reminders(status=status)}

    @app.post("/api/memory/index", dependencies=[Depends(verify_auth)])
    async def memory_index(batch: IndexBatchRequest) -> Dict[str, Any]:
        total_chunks = 0
        for f in batch.files:
            total_chunks += memory.index_project_file(
                project_name=f.project_name,
                file_path=f.file_path,
                chunks=f.chunks,
                source=f.source,
            )
        return {
            "ok": True,
            "files_indexed": len(batch.files),
            "chunks_indexed": total_chunks,
        }

    @app.get("/api/drive/search", dependencies=[Depends(verify_auth)])
    async def drive_search(q: str = "", limit: int = 15) -> Dict[str, Any]:
        return drive.search_files(q, limit=limit)

    @app.post("/api/drive/backup", dependencies=[Depends(verify_auth)])
    async def drive_backup() -> Dict[str, Any]:
        memory.checkpoint()
        return drive.backup_memory_db(memory.db_path)

    @app.get("/api/learning/summary", dependencies=[Depends(verify_auth)])
    async def learning_summary() -> Dict[str, Any]:
        summary = learning.get_summary()
        summary["ml_metrics"] = ml_core.get_metrics()
        return summary

    @app.post("/api/learning/feedback", dependencies=[Depends(verify_auth)])
    async def learning_feedback(req: FeedbackRequest) -> Dict[str, Any]:
        res = learning.record_feedback(
            user_msg=req.user_msg,
            assistant_reply=req.assistant_reply,
            reward=req.reward,
            correction=req.correction,
            target_dimension=req.target_dimension,
            preferred_option=req.preferred_option,
        )
        if req.reward < 0 or req.correction.strip():
            res["ml_update"] = ml_core.learn_from_correction(
                user_msg=req.user_msg,
                wrong_reply=req.assistant_reply,
                correction=req.correction,
            )
        elif req.reward > 0 and req.user_msg.strip():
            pred = ml_core.predict_intent(req.user_msg)["label"]
            res["ml_update"] = ml_core.train_online(req.user_msg, pred, was_correct=True)
        res["ml_metrics"] = ml_core.get_metrics()
        return res

    @app.post("/api/learning/slang", dependencies=[Depends(verify_auth)])
    async def learning_slang(req: SlangRequest) -> Dict[str, Any]:
        return learning.learn_slang(phrase=req.phrase, meaning=req.meaning, context=req.context)

    @app.websocket("/ws/client")
    async def ws_client(websocket: WebSocket, token: Optional[str] = Query(default=None)) -> None:
        if not _is_token_valid(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        client_sockets.add(websocket)
        try:
            await websocket.send_json({
                "type": "welcome",
                "name": cfg.vision_name,
                "laptop_online": node_bridge.is_online("laptop"),
                "gemini_configured": ai.gemini_configured,
                "memory_stats": memory.get_stats(),
            })
            while True:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                msg_type = data.get("type")
                if msg_type == "ping":
                    await websocket.send_json({
                        "type": "pong",
                        "laptop_online": node_bridge.is_online("laptop"),
                        "memory_stats": memory.get_stats(),
                    })
                elif msg_type == "chat":
                    text = str(data.get("message", "")).strip()
                    device = str(data.get("device", "web_hud"))
                    include_audio = bool(data.get("include_audio", True))
                    await websocket.send_json({"type": "hud_state", "state": "thinking", "text": text})
                    # Step 1: deliver text answer immediately before TTS synthesis completes
                    res = await ai.chat(text, device=device, include_audio=False)
                    await websocket.send_json({
                        "type": "reply_text",
                        "text": res["reply"],
                        "tool_events": res["tool_events"],
                        "client_actions": res.get("client_actions", []),
                        "learning_events": res.get("learning_events", []),
                        "laptop_online": node_bridge.is_online("laptop"),
                        "memory_stats": memory.get_stats(),
                    })
                    # Step 2: stream neural voice audio right after
                    if include_audio:
                        audio_b64 = None
                        try:
                            mp3 = await synthesize_speech_mp3(res["reply"], voice=cfg.tts_voice)
                            if mp3:
                                audio_b64 = base64.b64encode(mp3).decode("ascii")
                        except Exception:
                            audio_b64 = None
                        await websocket.send_json({
                            "type": "reply_audio",
                            "text": res["reply"],
                            "audio_base64": audio_b64,
                        })
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            client_sockets.discard(websocket)

    @app.websocket("/ws/node/{device_id}")
    async def ws_node(
        websocket: WebSocket,
        device_id: str,
        token: Optional[str] = Query(default=None),
    ) -> None:
        if not _is_token_valid(token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        await node_bridge.register(device_id, websocket)
        await broadcast_clients({"type": "node_status", "device_id": device_id, "online": True})
        try:
            while True:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                msg_type = data.get("type")
                if msg_type == "hello":
                    await node_bridge.register(
                        device_id,
                        websocket,
                        capabilities=data.get("capabilities", []),
                        meta=data.get("meta", {}),
                    )
                    await websocket.send_json({"type": "hello_ack", "device_id": device_id})
                elif msg_type == "heartbeat":
                    node_bridge.touch(device_id, data.get("meta"))
                    await websocket.send_json({"type": "heartbeat_ack"})
                elif msg_type == "command_result":
                    req_id = data.get("request_id")
                    if req_id:
                        node_bridge.resolve_response(req_id, data.get("result", {"ok": False}))
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            node_bridge.unregister(device_id)
            await broadcast_clients({"type": "node_status", "device_id": device_id, "online": False})

    # Serve Stark Web HUD PWA at /
    hud_dir = Path(__file__).resolve().parent / "web_hud"
    if hud_dir.exists():
        app.mount("/", StaticFiles(directory=str(hud_dir), html=True), name="web_hud")

    return app


app = create_app()
