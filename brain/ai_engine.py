from __future__ import annotations

import asyncio
import base64
import io
import re
from typing import Any, Dict, List, Tuple

from brain.config import Settings
from brain.memory.learning import LearningEngine
from brain.memory.ml_core import TOOL_TO_INTENT, OnlineMLCore
from brain.memory.store import MemoryStore
from brain.tools.registry import ToolRegistry


async def synthesize_speech_mp3(text: str, voice: str = "en-GB-RyanNeural") -> bytes:
    """Generate crisp neural speech audio (MP3 bytes) using edge-tts with transient retry."""
    cleaned = re.sub(r"[*_`#>\[\]()]", "", text).strip()
    if not cleaned:
        return b""
    # Keep TTS snappy for long replies
    if len(cleaned) > 700:
        cleaned = cleaned[:700].rsplit(".", 1)[0] + "."
    import edge_tts

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            communicate = edge_tts.Communicate(cleaned, voice=voice, rate="+4%", pitch="-2Hz")
            buf = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    buf.write(chunk["data"])
            data = buf.getvalue()
            if data:
                return data
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.5)
    if last_exc:
        raise last_exc
    return b""


class VisionAI:
    """Central conversational intelligence engine for VISION."""

    def __init__(
        self,
        settings: Settings,
        memory: MemoryStore,
        tools: ToolRegistry,
        learning: LearningEngine | None = None,
        ml_core: OnlineMLCore | None = None,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.tools = tools
        self.learning = learning
        self.ml_core = ml_core
        self._client: Any = None
        self._client_key: str = ""

    def _get_client(self) -> Any:
        from google import genai

        key = self.settings.gemini_api_key.strip()
        if self._client is None or self._client_key != key:
            self._client = genai.Client(api_key=key)
            self._client_key = key
        return self._client

    @property
    def gemini_configured(self) -> bool:
        return bool(self.settings.gemini_api_key.strip())

    def _build_system_prompt(self, user_message: str, device: str) -> str:
        recalled = self.memory.search_memory(user_message, top_k=5)
        facts = self.memory.list_facts(limit=15)
        reminders = self.memory.list_reminders(status="pending", limit=10)
        laptop_online = self.tools.nodes.is_online("laptop")
        laptop_meta = {}
        for node in self.tools.nodes.list_nodes():
            if node.get("device_id") == "laptop":
                laptop_meta = node.get("meta") or {}
                break

        lines = [
            f"You are {self.settings.vision_name}, a calm, hyper-capable, witty Tony Stark-style personal AI companion.",
            f"Address the user respectfully as '{self.settings.vision_user_name}' when natural, never awkwardly.",
            "Keep spoken replies crisp and punchy — 1 to 3 concise sentences unless the user asks for full detail.",
            f"Current request originated from device: {device}.",
            f"Windows laptop node status: {'ONLINE' if laptop_online else 'OFFLINE (shut down or asleep — fall back to Memory & 5TB Google Drive vault)'}.",
        ]

        if laptop_online and laptop_meta:
            batt = laptop_meta.get("battery_percent")
            pwr = "AC plugged in" if laptop_meta.get("power_plugged") else "on battery"
            lines.append(
                "Live laptop telemetry snapshot (answer routine status questions directly from this without calling laptop_status): "
                f"CPU {laptop_meta.get('cpu_percent', '?')}%, "
                f"RAM {laptop_meta.get('ram_percent', '?')}% ({laptop_meta.get('ram_used_gb', '?')}/{laptop_meta.get('ram_total_gb', '?')} GB), "
                f"Battery {batt if batt is not None else 'AC'}% ({pwr})."
            )

        lines.extend([
            "",
            "You have persistent long-term memory, indexed project knowledge, 5TB Google Drive vault access, and remote laptop tools.",
            "Never execute destructive commands without explicit confirmation.",
        ])

        if facts:
            lines.append("\n[Known Personal Facts]")
            for f in facts:
                lines.append(f"- ({f['category']}) {f['key']}: {f['value']}")

        if reminders:
            lines.append("\n[Pending Reminders]")
            for r in reminders:
                due = f" (due: {r['due_at']})" if r.get("due_at") else ""
                lines.append(f"- #{r['id']}: {r['text']}{due}")

        if recalled["projects"]:
            lines.append("\n[Relevant Project Knowledge]")
            for p in recalled["projects"]:
                lines.append(f"- [{p['project_name']}] {p['file_path']}: {p['content'][:350]}")

        if recalled["episodes"]:
            lines.append("\n[Relevant Past Conversation Memories]")
            for ep in recalled["episodes"]:
                lines.append(f"- ({ep['device']}) {ep['role']}: {ep['content'][:220]}")

        if self.learning:
            lines.append(self.learning.build_prompt_context(user_message))
        if self.ml_core:
            lines.append(self.ml_core.build_ml_context(user_message))

        return "\n".join(lines)

    async def _run_local_fallback(
        self,
        message: str,
        device: str,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Deterministic smart router so VISION works seamlessly even before GEMINI_API_KEY is added."""
        lower = message.strip().lower()
        events: List[Dict[str, Any]] = []

        # 1. Remember fact pattern
        m_rem = re.match(r"^(?:please\s+)?remember\s+(?:that\s+)?(.+)$", message.strip(), flags=re.I)
        if m_rem:
            body = m_rem.group(1).strip()
            if " is " in body:
                key, val = body.split(" is ", 1)
            elif "=" in body:
                key, val = body.split("=", 1)
            else:
                key, val = body[:40], body
            res = await self.tools.execute(
                "remember_fact",
                {"category": "personal", "key": key.strip(" ."), "value": val.strip(" .")},
            )
            events.append({"tool": "remember_fact", "result": res})
            return f"Stored in long-term memory, {self.settings.vision_user_name}: {key.strip()} — {val.strip()}.", events

        # 2. Add reminder
        m_remind = re.match(r"^(?:remind me to|add reminder:?)\s+(.+)$", message.strip(), flags=re.I)
        if m_remind:
            text = m_remind.group(1).strip()
            res = await self.tools.execute("add_reminder", {"text": text})
            events.append({"tool": "add_reminder", "result": res})
            return f"Reminder logged: \"{text}\".", events

        # 3. List reminders
        if "reminder" in lower or "to do" in lower or "todo" in lower:
            res = await self.tools.execute("list_reminders", {})
            events.append({"tool": "list_reminders", "result": res})
            items = res.get("reminders", [])
            if not items:
                return f"You have no pending reminders, {self.settings.vision_user_name}.", events
            summary = "; ".join(f"#{r['id']} {r['text']}" for r in items[:6])
            return f"Pending reminders: {summary}.", events

        # 4. Laptop status
        if "laptop" in lower and ("status" in lower or "online" in lower or "battery" in lower or "cpu" in lower):
            res = await self.tools.execute("laptop_status", {})
            events.append({"tool": "laptop_status", "result": res})
            if res.get("ok"):
                return (
                    f"Laptop is online. CPU at {res.get('cpu_percent', '?')}%, "
                    f"RAM at {res.get('ram_percent', '?')}%, "
                    f"Battery {res.get('battery_percent', 'AC')}%.",
                    events,
                )
            return res.get("message", "Laptop is currently offline."), events

        # 5. Open app on laptop
        m_open = re.match(r"^open\s+(.+)$", message.strip(), flags=re.I)
        if m_open:
            app_name = m_open.group(1).strip()
            res = await self.tools.execute("laptop_open_app", {"app_name": app_name})
            events.append({"tool": "laptop_open_app", "result": res})
            return res.get("message", f"Attempted to open {app_name}."), events

        # 6. Project search
        if any(k in lower for k in ("project", "code", "file", "search", "find")):
            cleaned_q = re.sub(r"\b(search|find|about|my|project|projects|tell|me|the|what|is)\b", " ", message, flags=re.I).strip() or message
            res = await self.tools.execute("search_projects", {"query": cleaned_q})
            events.append({"tool": "search_projects", "result": res})
            matches = res.get("matches", [])
            if matches:
                top = matches[0]
                return (
                    f"From project {top['project_name']} ({top['file_path']}): "
                    f"{top['content'][:260]}",
                    events,
                )

        # 7. Recall memory
        recalled = self.memory.search_memory(message, top_k=4)
        events.append({"tool": "recall_memory", "result": {"facts": len(recalled["facts"]), "projects": len(recalled["projects"])}})
        if recalled["facts"]:
            best = recalled["facts"][0]
            return (
                f"From memory, {self.settings.vision_user_name}: {best['key']} is {best['value']}.",
                events,
            )
        if recalled["projects"]:
            top = recalled["projects"][0]
            return (
                f"From your indexed project {top['project_name']} ({top['file_path']}): {top['content'][:260]}",
                events,
            )

        stats = self.memory.get_stats()
        laptop_state = "online" if self.tools.nodes.is_online("laptop") else "offline"
        return (
            f"All local systems nominal, {self.settings.vision_user_name}. "
            f"I hold {stats['facts']} facts, {stats['project_chunks']} project chunks, "
            f"and {stats['episodes']} memories. Your laptop node is {laptop_state}. "
            "Add your GEMINI_API_KEY in .env to unlock full natural conversation and reasoning.",
            events,
        )

    async def _run_gemini(self, message: str, device: str) -> Tuple[str, List[Dict[str, Any]]]:
        from google.genai import types

        client = self._get_client()
        system_prompt = self._build_system_prompt(message, device)
        recent = self.memory.recent_episodes(limit=6)

        contents: List[Any] = []
        for ep in recent:
            role = "user" if ep["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=ep["content"])]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

        # Expose core VISION tools to Gemini function calling
        fn_decls = [
            types.FunctionDeclaration(
                name="remember_fact",
                description="Save a persistent personal fact or preference.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "category": types.Schema(type=types.Type.STRING),
                        "key": types.Schema(type=types.Type.STRING),
                        "value": types.Schema(type=types.Type.STRING),
                    },
                    required=["key", "value"],
                ),
            ),
            types.FunctionDeclaration(
                name="recall_memory",
                description="Search long-term memory across facts, projects, and past conversations.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"query": types.Schema(type=types.Type.STRING)},
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="search_projects",
                description="Search indexed project files and notes.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"query": types.Schema(type=types.Type.STRING)},
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="add_reminder",
                description="Create a reminder for the user.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "text": types.Schema(type=types.Type.STRING),
                        "due_at": types.Schema(type=types.Type.STRING),
                    },
                    required=["text"],
                ),
            ),
            types.FunctionDeclaration(
                name="list_reminders",
                description="List pending reminders.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="drive_search",
                description="Search the user's 5TB Google Drive vault.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"query": types.Schema(type=types.Type.STRING)},
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="drive_read",
                description="Read a Google Drive file by file_id.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"file_id": types.Schema(type=types.Type.STRING)},
                    required=["file_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="drive_backup_memory",
                description="Back up VISION memory DB to Google Drive.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="laptop_status",
                description="Check laptop online status and system stats.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="laptop_search_files",
                description="Search files on the user's Windows laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"query": types.Schema(type=types.Type.STRING)},
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_read_file",
                description="Read a file from the user's Windows laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"path": types.Schema(type=types.Type.STRING)},
                    required=["path"],
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_open_app",
                description="Open any installed application on the user's Windows laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"app_name": types.Schema(type=types.Type.STRING)},
                    required=["app_name"],
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_list_dir",
                description="List folders and files inside a directory on the user's laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "path": types.Schema(type=types.Type.STRING),
                        "limit": types.Schema(type=types.Type.INTEGER),
                    },
                    required=["path"],
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_write_note",
                description="Save a note file to the laptop and remember it in VISION memory.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "filename": types.Schema(type=types.Type.STRING),
                        "content": types.Schema(type=types.Type.STRING),
                    },
                    required=["filename", "content"],
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_running_apps",
                description="Inspect top running applications by memory usage on the laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"limit": types.Schema(type=types.Type.INTEGER)},
                ),
            ),
            types.FunctionDeclaration(
                name="laptop_open_url",
                description="Open a web URL in the laptop's default browser.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"url": types.Schema(type=types.Type.STRING)},
                    required=["url"],
                ),
            ),
            types.FunctionDeclaration(
                name="web_search",
                description="Search the live internet 24/7 for current facts, news, docs, or answers.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "query": types.Schema(type=types.Type.STRING),
                        "max_results": types.Schema(type=types.Type.INTEGER),
                    },
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="web_read_page",
                description="Read clean text content from a web page URL.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"url": types.Schema(type=types.Type.STRING)},
                    required=["url"],
                ),
            ),
            types.FunctionDeclaration(
                name="learn_slang",
                description="Permanently learn user slang, Tanglish, abbreviation, or nickname meaning.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "phrase": types.Schema(type=types.Type.STRING),
                        "meaning": types.Schema(type=types.Type.STRING),
                        "context": types.Schema(type=types.Type.STRING),
                    },
                    required=["phrase", "meaning"],
                ),
            ),
            types.FunctionDeclaration(
                name="save_task_macro",
                description="Save a reusable multi-step workflow macro learned from the user.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "trigger_phrase": types.Schema(type=types.Type.STRING),
                        "steps": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                    },
                    required=["trigger_phrase", "steps"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_open",
                description="Open a website in VISION's persistent Chrome/Edge browser on the laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"url": types.Schema(type=types.Type.STRING)},
                    required=["url"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_search",
                description="Open a Google search in the laptop's persistent browser.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"query": types.Schema(type=types.Type.STRING)},
                    required=["query"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_click",
                description="Click a button, link, or visible text in the active browser tab (never bypasses CAPTCHA/security keys).",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"target": types.Schema(type=types.Type.STRING)},
                    required=["target"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_type",
                description="Type text into a form field in the active browser tab.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "target": types.Schema(type=types.Type.STRING),
                        "text": types.Schema(type=types.Type.STRING),
                        "press_enter": types.Schema(type=types.Type.BOOLEAN),
                    },
                    required=["target", "text"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_read_page",
                description="Read visible text from the active browser tab.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="whatsapp_send",
                description="Open WhatsApp Web on laptop, draft a message to a contact, and send ONLY when confirmed=True.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "contact": types.Schema(type=types.Type.STRING),
                        "message": types.Schema(type=types.Type.STRING),
                        "confirmed": types.Schema(type=types.Type.BOOLEAN),
                    },
                    required=["contact", "message"],
                ),
            ),
            types.FunctionDeclaration(
                name="gui_type_text",
                description="Type text into the currently focused desktop window on the laptop.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "text": types.Schema(type=types.Type.STRING),
                        "press_enter": types.Schema(type=types.Type.BOOLEAN),
                    },
                    required=["text"],
                ),
            ),
            types.FunctionDeclaration(
                name="gui_hotkey",
                description="Press a keyboard shortcut on the laptop (e.g. ['ctrl', 'l']).",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"keys": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING))},
                    required=["keys"],
                ),
            ),
            types.FunctionDeclaration(
                name="gui_screen_info",
                description="Get active window title and screen dimensions on the laptop.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="phone_call",
                description="Prepare or place a phone call on Samsung S23 Ultra to a saved contact or phone number.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "target": types.Schema(type=types.Type.STRING),
                        "confirmed": types.Schema(type=types.Type.BOOLEAN),
                    },
                    required=["target"],
                ),
            ),
            types.FunctionDeclaration(
                name="phone_whatsapp",
                description="Open WhatsApp on Samsung S23 Ultra with a pre-filled message.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "target": types.Schema(type=types.Type.STRING),
                        "message": types.Schema(type=types.Type.STRING),
                    },
                    required=["target"],
                ),
            ),
            types.FunctionDeclaration(
                name="phone_open_app",
                description="Launch an Android app on the Samsung S23 Ultra.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={"app_name": types.Schema(type=types.Type.STRING)},
                    required=["app_name"],
                ),
            ),
        ]

        def _make_config(model_name: str) -> Any:
            cfg = types.GenerateContentConfig(
                system_instruction=system_prompt,
                tools=[types.Tool(function_declarations=fn_decls)],
                temperature=0.5,
                max_output_tokens=350,
            )
            ml = model_name.lower()
            # Disable heavy hidden reasoning on non-lite Gemini 3.x models for fast voice responses
            if "lite" not in ml and ("gemini-3" in ml):
                cfg.thinking_config = types.ThinkingConfig(thinking_level="MINIMAL")
            return cfg

        # Build ordered candidate list so 404/503/DNS blips seamlessly fall back to fast Gemini 3.5 models
        candidates: List[str] = []
        for name in (self.settings.gemini_model, "gemini-3.5-flash-lite", "gemini-3.5-flash"):
            clean_name = (name or "").strip()
            if clean_name and clean_name not in candidates:
                candidates.append(clean_name)

        async def _generate_with_fallback(req_contents: List[Any]) -> Any:
            last_exc: Exception | None = None
            for model_name in candidates:
                req_cfg = _make_config(model_name)
                for attempt in range(3):
                    try:
                        return await asyncio.to_thread(
                            client.models.generate_content,
                            model=model_name,
                            contents=req_contents,
                            config=req_cfg,
                        )
                    except Exception as exc:
                        msg = str(exc)
                        lower_msg = msg.lower()
                        is_transient = any(
                            tok in lower_msg
                            for tok in ("getaddrinfo", "connecterror", "connectionerror", "timeout", "503", "unavailable", "reset")
                        )
                        is_not_found = "404" in msg or "not_found" in lower_msg
                        last_exc = exc
                        if is_transient and attempt < 2:
                            await asyncio.sleep(0.8 * (attempt + 1))
                            continue
                        if is_not_found or is_transient:
                            break
                        raise
            if last_exc is not None:
                raise last_exc
            raise RuntimeError("No Gemini model candidates available.")

        pred_intent = self.ml_core.predict_intent(message)["label"] if self.ml_core else "general_chat"
        observed_intent: str | None = None
        events: List[Dict[str, Any]] = []
        for _ in range(5):
            response = await _generate_with_fallback(contents)
            calls = getattr(response, "function_calls", None) or []
            if not calls:
                if self.ml_core:
                    final_label = observed_intent or "general_chat"
                    self.ml_core.train_online(
                        message,
                        final_label,
                        was_correct=(pred_intent == final_label),
                    )
                text = (response.text or "").strip() or f"Done, {self.settings.vision_user_name}."
                return text, events

            # Execute requested tools and feed results back (with automatic self-correction hints!)
            if response.candidates and response.candidates[0].content:
                contents.append(response.candidates[0].content)
            fn_parts = []
            for call in calls:
                args = dict(call.args or {})
                result = await self.tools.execute(call.name, args)
                events.append({"tool": call.name, "args": args, "result": result})
                if observed_intent is None and call.name in TOOL_TO_INTENT:
                    observed_intent = TOOL_TO_INTENT[call.name]
                resp_payload: Dict[str, Any] = {"result": result}
                if isinstance(result, dict) and result.get("ok") is False:
                    err_msg = str(result.get("message", "Tool returned failure"))
                    if self.ml_core:
                        self.ml_core.record_mistake(message, call.name, err_msg)
                    resp_payload["self_correction_hint"] = (
                        "Tool failed or node offline. Immediately try the best alternative tool "
                        "(e.g., search_projects, drive_search, web_search, or phone_whatsapp) or clearly advise the user."
                    )
                fn_parts.append(
                    types.Part.from_function_response(
                        name=call.name,
                        response=resp_payload,
                    )
                )
            contents.append(types.Content(role="user", parts=fn_parts))

        return f"Completed your request, {self.settings.vision_user_name}.", events

    async def chat(
        self,
        message: str,
        device: str = "laptop",
        include_audio: bool = False,
    ) -> Dict[str, Any]:
        clean = message.strip()
        if not clean:
            return {"reply": "I'm listening.", "tool_events": [], "client_actions": [], "audio_base64": None}

        # Implicit RL + slang observation from natural conversation
        learning_events: List[Dict[str, Any]] = []
        if self.learning:
            recent_eps = self.memory.recent_episodes(limit=2)
            prev_reply = next((e["content"] for e in reversed(recent_eps) if e["role"] == "assistant"), "")
            learning_events = self.learning.observe_user_message(clean, prev_reply=prev_reply)

        if self.gemini_configured:
            try:
                reply, events = await self._run_gemini(clean, device)
            except Exception as exc:
                fallback_reply, fallback_events = await self._run_local_fallback(clean, device)
                reply = f"{fallback_reply} (Gemini note: {exc})"
                events = fallback_events
        else:
            reply, events = await self._run_local_fallback(clean, device)

        # Collect any client_action cards (e.g. Call / WhatsApp deep links for S23 Ultra)
        client_actions: List[Dict[str, Any]] = []
        for ev in events:
            res = ev.get("result")
            if isinstance(res, dict) and isinstance(res.get("client_action"), dict):
                client_actions.append(res["client_action"])

        # Persist conversation turn in long-term episodic memory
        self.memory.add_episode("user", clean, device=device)
        self.memory.add_episode("assistant", reply, device="vision_brain")

        audio_b64 = None
        if include_audio:
            try:
                mp3 = await synthesize_speech_mp3(reply, voice=self.settings.tts_voice)
                if mp3:
                    audio_b64 = base64.b64encode(mp3).decode("ascii")
            except Exception:
                audio_b64 = None

        return {
            "reply": reply,
            "tool_events": events,
            "learning_events": learning_events,
            "client_actions": client_actions,
            "audio_base64": audio_b64,
            "gemini_used": self.gemini_configured,
        }
