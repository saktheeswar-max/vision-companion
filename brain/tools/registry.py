from __future__ import annotations

import re
import urllib.parse
from typing import Any, Awaitable, Callable, Dict, List, Optional

from brain.memory.drive_sync import GoogleDriveVault
from brain.memory.learning import LearningEngine
from brain.memory.store import MemoryStore
from brain.tools.node_bridge import NodeBridge
from brain.tools.web_search import web_read_page as _web_read_page
from brain.tools.web_search import web_search as _web_search

ToolFunc = Callable[..., Awaitable[Dict[str, Any]]]


class ToolRegistry:
    """Central registry of VISION tools with safety tiering."""

    def __init__(
        self,
        memory: MemoryStore,
        drive: GoogleDriveVault,
        node_bridge: NodeBridge,
        learning: Optional[LearningEngine] = None,
    ) -> None:
        self.memory = memory
        self.drive = drive
        self.nodes = node_bridge
        self.learning = learning
        self._tools: Dict[str, tuple[ToolFunc, str, str]] = {}
        self._register_defaults()

    def _register(self, name: str, fn: ToolFunc, safety: str, description: str) -> None:
        self._tools[name] = (fn, safety, description)

    def _register_defaults(self) -> None:
        self._register(
            "remember_fact",
            self.remember_fact,
            "safe",
            "Store a lasting personal fact or preference (category, key, value).",
        )
        self._register(
            "recall_memory",
            self.recall_memory,
            "safe",
            "Search VISION's long-term memory across facts, projects, and past conversations.",
        )
        self._register(
            "search_projects",
            self.search_projects,
            "safe",
            "Search indexed project files and documentation.",
        )
        self._register(
            "add_reminder",
            self.add_reminder,
            "safe",
            "Add a reminder (text, optional due_at string).",
        )
        self._register(
            "list_reminders",
            self.list_reminders,
            "safe",
            "List pending reminders.",
        )
        self._register(
            "drive_search",
            self.drive_search,
            "safe",
            "Search files in the user's 5TB Google Drive vault.",
        )
        self._register(
            "drive_read",
            self.drive_read,
            "safe",
            "Read text content from a Google Drive file by file_id.",
        )
        self._register(
            "drive_backup_memory",
            self.drive_backup_memory,
            "safe",
            "Upload a backup snapshot of VISION's memory database to Google Drive.",
        )
        self._register(
            "laptop_status",
            self.laptop_status,
            "safe",
            "Check if the user's Windows laptop is online and get CPU/RAM/Battery telemetry.",
        )
        self._register(
            "laptop_search_files",
            self.laptop_search_files,
            "safe",
            "Search files on the user's Windows laptop.",
        )
        self._register(
            "laptop_read_file",
            self.laptop_read_file,
            "safe",
            "Read a text file from the user's Windows laptop.",
        )
        self._register(
            "laptop_open_app",
            self.laptop_open_app,
            "safe",
            "Open any installed application on the user's Windows laptop.",
        )
        self._register(
            "laptop_list_dir",
            self.laptop_list_dir,
            "safe",
            "List files and subfolders inside a directory on the user's Windows laptop.",
        )
        self._register(
            "laptop_write_note",
            self.laptop_write_note,
            "safe",
            "Write a markdown or text note to the laptop notes folder and remember it.",
        )
        self._register(
            "laptop_running_apps",
            self.laptop_running_apps,
            "safe",
            "List the top running applications/processes by RAM usage on the laptop.",
        )
        self._register(
            "laptop_open_url",
            self.laptop_open_url,
            "safe",
            "Open an http:// or https:// URL in the laptop's default browser.",
        )
        # Web Search (24/7 cloud-capable)
        self._register("web_search", self.web_search, "safe", "Search the live web for current answers and links.")
        self._register("web_read_page", self.web_read_page, "safe", "Read readable text content from a web page URL.")
        # Learning & Macros
        self._register("learn_slang", self.learn_slang, "safe", "Learn a user slang phrase, nickname, or abbreviation permanently.")
        self._register("save_task_macro", self.save_task_macro, "safe", "Save a reusable multi-step task workflow macro.")
        # Browser, WhatsApp Web & GUI Agent (laptop)
        self._register("browser_open", self.browser_open, "safe", "Open a URL inside VISION's persistent Chrome/Edge browser.")
        self._register("browser_search", self.browser_search, "safe", "Open Google search in VISION's persistent browser.")
        self._register("browser_click", self.browser_click, "safe", "Click a button, link, or text on the active browser page.")
        self._register("browser_type", self.browser_type, "safe", "Type text into an input field on the active browser page.")
        self._register("browser_read_page", self.browser_read_page, "safe", "Read visible text from the active browser tab.")
        self._register("whatsapp_send", self.whatsapp_send, "confirm_required", "Open WhatsApp Web, draft a message to a contact, and send only when confirmed=True.")
        self._register("gui_type_text", self.gui_type_text, "safe", "Type text into the currently focused Windows app.")
        self._register("gui_hotkey", self.gui_hotkey, "safe", "Press a safe Windows keyboard shortcut.")
        self._register("gui_screen_info", self.gui_screen_info, "safe", "Get screen size and active Windows app title.")
        # Phone actions (Samsung S23 Ultra PWA action card + native APK bridge)
        self._register("phone_call", self.phone_call, "confirm_required", "Place or prepare a phone call to a contact name or number.")
        self._register("phone_whatsapp", self.phone_whatsapp, "safe", "Open WhatsApp chat on Samsung S23 Ultra with a pre-filled message.")
        self._register("phone_open_app", self.phone_open_app, "safe", "Launch an Android app on the Samsung S23 Ultra.")
        self._register(
            "laptop_run_command",
            self.laptop_run_command,
            "confirm_required",
            "Run a PowerShell command on the laptop (requires confirmed=True).",
        )

    def list_tools(self) -> List[Dict[str, str]]:
        return [
            {"name": name, "safety": safety, "description": desc}
            for name, (_, safety, desc) in self._tools.items()
        ]

    async def execute(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        entry = self._tools.get(name)
        if not entry:
            return {"ok": False, "message": f"Unknown tool: {name}"}
        fn, _, _ = entry
        try:
            return await fn(**args)
        except TypeError as exc:
            return {"ok": False, "message": f"Invalid arguments for {name}: {exc}"}
        except Exception as exc:
            return {"ok": False, "message": f"Tool {name} failed: {exc}"}

    # ---- Memory Tools ----
    async def remember_fact(self, category: str = "general", key: str = "note", value: str = "") -> Dict[str, Any]:
        if not value.strip():
            return {"ok": False, "message": "Fact value cannot be empty."}
        fid = self.memory.upsert_fact(category, key, value)
        return {"ok": True, "id": fid, "category": category, "key": key, "value": value}

    async def recall_memory(self, query: str) -> Dict[str, Any]:
        return {"ok": True, "results": self.memory.search_memory(query, top_k=6)}

    async def search_projects(self, query: str) -> Dict[str, Any]:
        matches = self.memory.search_projects(query, top_k=8)
        return {"ok": True, "matches": matches}

    async def add_reminder(self, text: str, due_at: Optional[str] = None) -> Dict[str, Any]:
        rid = self.memory.add_reminder(text, due_at=due_at)
        return {"ok": True, "id": rid, "text": text, "due_at": due_at}

    async def list_reminders(self, status: str = "pending") -> Dict[str, Any]:
        return {"ok": True, "reminders": self.memory.list_reminders(status=status)}

    # ---- Google Drive Tools ----
    async def drive_search(self, query: str, limit: int = 10) -> Dict[str, Any]:
        return self.drive.search_files(query, limit=limit)

    async def drive_read(self, file_id: str) -> Dict[str, Any]:
        return self.drive.read_file_text(file_id)

    async def drive_backup_memory(self) -> Dict[str, Any]:
        self.memory.checkpoint()
        return self.drive.backup_memory_db(self.memory.db_path)

    # ---- Laptop Node Tools ----
    async def laptop_status(self) -> Dict[str, Any]:
        if not self.nodes.is_online("laptop"):
            return {
                "ok": False,
                "offline": True,
                "message": "Laptop is currently offline. Memory and Google Drive vault remain available.",
            }
        return await self.nodes.send_command("laptop", "system_stats", {})

    async def laptop_search_files(self, query: str, roots: Optional[List[str]] = None) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "search_files", {"query": query, "roots": roots})

    async def laptop_read_file(self, path: str, max_chars: int = 8000) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "read_file", {"path": path, "max_chars": max_chars})

    async def laptop_open_app(self, app_name: str) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "open_app", {"app_name": app_name})

    async def laptop_list_dir(self, path: str = "D:\\", limit: int = 60) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "list_directory", {"path": path, "limit": limit})

    async def laptop_write_note(self, filename: str, content: str) -> Dict[str, Any]:
        # Always store in long-term memory so it stays accessible even when laptop is shut down
        self.memory.index_project_file(
            project_name="Notes",
            file_path=filename,
            chunks=[content],
            source="note",
        )
        if not self.nodes.is_online("laptop"):
            return {
                "ok": True,
                "saved_to_memory": True,
                "offline": True,
                "message": f"Laptop is offline — saved '{filename}' to cloud memory instead.",
            }
        res = await self.nodes.send_command("laptop", "write_note", {"filename": filename, "content": content})
        res["saved_to_memory"] = True
        return res

    async def laptop_running_apps(self, limit: int = 15) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "running_apps", {"limit": limit})

    async def laptop_open_url(self, url: str) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "open_url", {"url": url})

    # ---- 24/7 Web Search Tools ----
    async def web_search(self, query: str, max_results: int = 5) -> Dict[str, Any]:
        return _web_search(query=query, max_results=max_results)

    async def web_read_page(self, url: str, max_chars: int = 6000) -> Dict[str, Any]:
        return _web_read_page(url=url, max_chars=max_chars)

    # ---- RL / Slang / Macros ----
    async def learn_slang(self, phrase: str, meaning: str, context: str = "general") -> Dict[str, Any]:
        if not self.learning:
            return {"ok": False, "message": "Learning engine not initialized."}
        return self.learning.learn_slang(phrase=phrase, meaning=meaning, context=context)

    async def save_task_macro(self, trigger_phrase: str, steps: List[str]) -> Dict[str, Any]:
        if not self.learning:
            return {"ok": False, "message": "Learning engine not initialized."}
        return self.learning.save_macro(trigger_phrase=trigger_phrase, steps=steps)

    # ---- Laptop Browser / WhatsApp Web / GUI Tools ----
    async def browser_open(self, url: str) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "browser_open", {"url": url}, timeout=45.0)

    async def browser_search(self, query: str) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "browser_search", {"query": query}, timeout=45.0)

    async def browser_click(self, target: str) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "browser_click", {"target": target}, timeout=45.0)

    async def browser_type(self, target: str, text: str, press_enter: bool = False) -> Dict[str, Any]:
        return await self.nodes.send_command(
            "laptop",
            "browser_type",
            {"target": target, "text": text, "press_enter": press_enter},
            timeout=45.0,
        )

    async def browser_read_page(self, max_chars: int = 5000) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "browser_read_page", {"max_chars": max_chars}, timeout=30.0)

    async def whatsapp_send(self, contact: str, message: str, confirmed: bool = False) -> Dict[str, Any]:
        if not self.nodes.is_online("laptop"):
            # Fall back to S23 Ultra WhatsApp deep link when laptop is off
            return await self.phone_whatsapp(contact, message)
        return await self.nodes.send_command(
            "laptop",
            "whatsapp_send",
            {"contact": contact, "message": message, "confirmed": confirmed},
            timeout=55.0,
        )

    async def gui_type_text(self, text: str, press_enter: bool = False) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "gui_type_text", {"text": text, "press_enter": press_enter})

    async def gui_hotkey(self, keys: List[str]) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "gui_hotkey", {"keys": keys})

    async def gui_screen_info(self) -> Dict[str, Any]:
        return await self.nodes.send_command("laptop", "gui_screen_info", {})

    # ---- Phone Helpers & Actions (Samsung S23 Ultra) ----
    def _resolve_phone_number(self, target: str) -> Optional[str]:
        raw = target.strip()
        digits = re.sub(r"[^\d+]", "", raw)
        if len(re.sub(r"\D", "", digits)) >= 7:
            return digits

        low = raw.lower()
        # Check saved facts first
        for f in self.memory.list_facts(limit=100):
            if low in f["key"].lower() or low in f["value"].lower():
                match = re.search(r"(\+?\d[\d\s-]{6,15}\d)", f["value"])
                if match:
                    return re.sub(r"[^\d+]", "", match.group(1))
        # Check slang/nickname lexicon
        if self.learning:
            for s in self.learning.list_slang(limit=60):
                if low == s["phrase"].lower() or low in s["phrase"].lower():
                    match = re.search(r"(\+?\d[\d\s-]{6,15}\d)", s["meaning"])
                    if match:
                        return re.sub(r"[^\d+]", "", match.group(1))
        return None

    async def phone_call(self, target: str, confirmed: bool = False) -> Dict[str, Any]:
        number = self._resolve_phone_number(target)
        if not number:
            return {
                "ok": False,
                "message": (
                    f"I don't have a phone number saved for '{target}' yet. "
                    f"Tell me 'remember {target} phone number is +91...' and I'll save it permanently."
                ),
            }
        action_card = {"type": "call", "label": f"Call {target} ({number})", "href": f"tel:{number}"}
        if self.nodes.is_online("phone") and confirmed:
            res = await self.nodes.send_command("phone", "call_phone", {"number": number, "name": target})
            res["client_action"] = action_card
            return res
        return {
            "ok": True,
            "number": number,
            "target": target,
            "requires_confirmation": not confirmed,
            "client_action": action_card,
            "message": f"Ready to call {target} at {number}. Tap the Call button on your phone or confirm to dial.",
        }

    async def phone_whatsapp(self, target: str, message: str = "") -> Dict[str, Any]:
        number = self._resolve_phone_number(target)
        clean_num = re.sub(r"\D", "", number) if number else ""
        encoded_msg = urllib.parse.quote(message.strip()) if message else ""
        href = (
            f"https://wa.me/{clean_num}?text={encoded_msg}"
            if clean_num
            else f"https://wa.me/?text={encoded_msg}"
        )
        action_card = {"type": "whatsapp", "label": f"WhatsApp {target}", "href": href}
        if self.nodes.is_online("phone"):
            await self.nodes.send_command("phone", "open_whatsapp", {"number": clean_num, "message": message, "href": href})
        return {
            "ok": True,
            "target": target,
            "client_action": action_card,
            "message": (
                f"Prepared WhatsApp message for {target}: \"{message}\"."
                if message
                else f"Opened WhatsApp shortcut for {target}."
            ),
        }

    async def phone_open_app(self, app_name: str) -> Dict[str, Any]:
        if not self.nodes.is_online("phone"):
            return {
                "ok": False,
                "offline": True,
                "message": "Native S23 Ultra app bridge isn't connected right now. Install the APK from GitHub Actions for direct phone app launching.",
            }
        return await self.nodes.send_command("phone", "open_app", {"app_name": app_name})

    async def laptop_run_command(self, command: str, confirmed: bool = False) -> Dict[str, Any]:
        if not confirmed:
            return {
                "ok": False,
                "requires_confirmation": True,
                "message": (
                    f"Command '{command}' requires explicit confirmation before execution. "
                    "Please confirm if you want me to run it on your laptop."
                ),
            }
        return await self.nodes.send_command(
            "laptop",
            "run_command",
            {"command": command, "confirmed": True},
            timeout=30.0,
        )
