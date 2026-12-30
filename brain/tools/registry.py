from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Optional

from brain.memory.drive_sync import GoogleDriveVault
from brain.memory.store import MemoryStore
from brain.tools.node_bridge import NodeBridge


ToolFunc = Callable[..., Awaitable[Dict[str, Any]]]


class ToolRegistry:
    """Central registry of VISION tools with safety tiering."""

    def __init__(
        self,
        memory: MemoryStore,
        drive: GoogleDriveVault,
        node_bridge: NodeBridge,
    ) -> None:
        self.memory = memory
        self.drive = drive
        self.nodes = node_bridge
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
