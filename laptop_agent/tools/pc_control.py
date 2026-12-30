from __future__ import annotations

import os
import re
import subprocess
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

_APP_CACHE: Dict[str, str] = {}
_APP_CACHE_TS: float = 0.0
_APP_CACHE_TTL = 300.0  # 5 minutes

APP_ALIASES: Dict[str, str] = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "browser": "msedge",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "explorer": "explorer",
    "files": "explorer",
    "terminal": "wt",
    "powershell": "powershell",
    "cmd": "cmd",
    "paint": "mspaint",
    "task manager": "taskmgr",
    "settings": "ms-settings:",
    "spotify": "spotify",
}

_DANGEROUS_PATTERNS = [
    r"\bformat\s+[a-z]:",
    r"\bdel\s+/[sq]",
    r"\brmdir\s+/s",
    r"\bremove-item\b.*-recurse",
    r"\brm\s+-rf",
    r"\bshutdown\b",
    r"\brestart-computer\b",
    r"\bdiskpart\b",
    r"\breg\s+delete\b",
    r"\bcipher\s+/w",
]


def is_command_dangerous(command: str) -> bool:
    lower = command.lower()
    return any(re.search(pat, lower) for pat in _DANGEROUS_PATTERNS)


_LAST_NET: Dict[str, float] = {"ts": 0.0, "sent": 0.0, "recv": 0.0}


def get_system_stats() -> Dict[str, Any]:
    mem = psutil.virtual_memory()
    try:
        swap_pct = round(psutil.swap_memory().percent, 1)
    except Exception:
        swap_pct = 0.0
    batt = psutil.sensors_battery()
    now = time.time()

    # Live network throughput (bytes/sec)
    net_up_bps = 0.0
    net_down_bps = 0.0
    try:
        io = psutil.net_io_counters()
        if _LAST_NET["ts"] > 0.0 and now > _LAST_NET["ts"]:
            dt = now - _LAST_NET["ts"]
            net_up_bps = max(0.0, (io.bytes_sent - _LAST_NET["sent"]) / dt)
            net_down_bps = max(0.0, (io.bytes_recv - _LAST_NET["recv"]) / dt)
        _LAST_NET["ts"] = now
        _LAST_NET["sent"] = float(io.bytes_sent)
        _LAST_NET["recv"] = float(io.bytes_recv)
    except Exception:
        pass

    # Disk drives (C:\ and D:\)
    disks: List[Dict[str, Any]] = []
    for drv in ("C:\\", "D:\\"):
        try:
            du = psutil.disk_usage(drv)
            disks.append({
                "drive": drv,
                "used_gb": round(du.used / (1024 ** 3), 1),
                "total_gb": round(du.total / (1024 ** 3), 1),
                "percent": round(du.percent, 1),
            })
        except Exception:
            continue

    try:
        uptime_sec = round(max(0.0, now - psutil.boot_time()), 0)
    except Exception:
        uptime_sec = 0.0

    return {
        "ok": True,
        "cpu_percent": round(psutil.cpu_percent(interval=0.15), 1),
        "ram_percent": round(mem.percent, 1),
        "ram_used_gb": round((mem.total - mem.available) / (1024 ** 3), 2),
        "ram_total_gb": round(mem.total / (1024 ** 3), 2),
        "swap_percent": swap_pct,
        "battery_percent": round(batt.percent, 1) if batt else None,
        "power_plugged": batt.power_plugged if batt else True,
        "uptime_seconds": uptime_sec,
        "net_up_bps": round(net_up_bps, 1),
        "net_down_bps": round(net_down_bps, 1),
        "disks": disks,
    }


def search_files(
    query: str,
    roots: Optional[List[str]] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    q_lower = query.strip().lower()
    if not q_lower:
        return {"ok": False, "matches": [], "message": "Empty search query."}

    search_roots = [Path(r) for r in roots] if roots else [Path.home() / "Documents", Path.home() / "Desktop", Path("D:\\")]
    skip_dirs = {".git", "node_modules", ".venv", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}
    matches: List[Dict[str, Any]] = []

    for root in search_roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for name in filenames:
                if q_lower in name.lower():
                    full = Path(dirpath) / name
                    try:
                        size = full.stat().st_size
                    except OSError:
                        size = 0
                    matches.append({"name": name, "path": str(full), "size_bytes": size})
                    if len(matches) >= limit:
                        return {"ok": True, "matches": matches}
    return {"ok": True, "matches": matches}


def read_file(path: str, max_chars: int = 8000) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return {"ok": False, "content": "", "message": f"File not found: {path}"}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
        return {
            "ok": True,
            "path": str(p),
            "truncated": len(text) > max_chars,
            "content": text[:max_chars],
        }
    except Exception as exc:
        return {"ok": False, "content": "", "message": f"Failed to read file: {exc}"}


def _discover_installed_apps(force_refresh: bool = False) -> Dict[str, str]:
    """Scan Windows Start Menu & Desktop shortcuts so VISION can open any installed app."""
    global _APP_CACHE, _APP_CACHE_TS
    if _APP_CACHE and not force_refresh and (time.monotonic() - _APP_CACHE_TS) < _APP_CACHE_TTL:
        return _APP_CACHE

    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path.home() / "Desktop",
    ]
    found: Dict[str, str] = {}
    for root in roots:
        try:
            if not root.exists():
                continue
            for dirpath, _, filenames in os.walk(root):
                for name in filenames:
                    if name.lower().endswith((".lnk", ".url", ".exe")):
                        stem = Path(name).stem.strip().lower()
                        if stem and stem not in found and not stem.startswith("uninstall"):
                            found[stem] = str(Path(dirpath) / name)
        except OSError:
            continue

    _APP_CACHE = found
    _APP_CACHE_TS = time.monotonic()
    return found


def open_app(app_name: str) -> Dict[str, Any]:
    key = app_name.strip().lower()
    if not key:
        return {"ok": False, "message": "No app name provided."}

    target = APP_ALIASES.get(key)
    if target:
        try:
            if target.endswith(":"):
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
            return {"ok": True, "message": f"Launching {app_name}."}
        except Exception as exc:
            return {"ok": False, "message": f"Could not launch {app_name}: {exc}"}

    # Dynamic lookup across installed Start Menu & Desktop apps
    installed = _discover_installed_apps()
    shortcut = installed.get(key)
    if not shortcut:
        for name, path in installed.items():
            if key in name:
                shortcut = path
                break

    if shortcut:
        try:
            os.startfile(shortcut)  # type: ignore[attr-defined]
            return {"ok": True, "path": shortcut, "message": f"Launching {app_name}."}
        except Exception as exc:
            return {"ok": False, "message": f"Found {app_name} but failed to launch: {exc}"}

    return {
        "ok": False,
        "message": f"App '{app_name}' was not found in quick aliases or Start Menu shortcuts.",
    }


def list_directory(path: str, limit: int = 60) -> Dict[str, Any]:
    p = Path(path or "D:\\")
    if not p.exists() or not p.is_dir():
        return {"ok": False, "entries": [], "message": f"Directory not found: {path}"}
    entries: List[Dict[str, Any]] = []
    try:
        items = sorted(p.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        for item in items[: max(1, min(limit, 200))]:
            try:
                size = 0 if item.is_dir() else item.stat().st_size
            except OSError:
                size = 0
            entries.append({
                "name": item.name,
                "path": str(item),
                "is_dir": item.is_dir(),
                "size_bytes": size,
            })
        return {"ok": True, "path": str(p), "count": len(entries), "entries": entries}
    except Exception as exc:
        return {"ok": False, "entries": [], "message": f"Cannot list directory: {exc}"}


def write_note(
    filename: str,
    content: str,
    notes_dir: Optional[str] = None,
) -> Dict[str, Any]:
    base_dir = Path(notes_dir) if notes_dir else Path(r"D:\Vision-personal companion\data\notes")
    base_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename).name).strip("._") or "note"
    if not safe_name.lower().endswith((".md", ".txt")):
        safe_name += ".md"
    target = (base_dir / safe_name).resolve()
    if base_dir.resolve() not in target.parents:
        return {"ok": False, "message": "Invalid note filename."}
    target.write_text(content, encoding="utf-8")
    return {"ok": True, "path": str(target), "filename": safe_name, "bytes": len(content.encode("utf-8"))}


def get_running_apps(limit: int = 20) -> Dict[str, Any]:
    procs: List[Dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            mem = proc.info.get("memory_info")
            rss_mb = round((mem.rss / (1024 * 1024)), 1) if mem else 0.0
            procs.append({
                "pid": proc.info["pid"],
                "name": proc.info.get("name") or "unknown",
                "memory_mb": rss_mb,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda p: p["memory_mb"], reverse=True)
    return {"ok": True, "apps": procs[: max(1, min(limit, 50))]}


def open_url(url: str) -> Dict[str, Any]:
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        return {"ok": False, "message": "Only http:// and https:// URLs are allowed."}
    try:
        webbrowser.open(clean)
        return {"ok": True, "url": clean, "message": f"Opened {clean}."}
    except Exception as exc:
        return {"ok": False, "message": f"Failed to open URL: {exc}"}


def run_safe_command(command: str, confirmed: bool = False, timeout: float = 20.0) -> Dict[str, Any]:
    if not confirmed:
        return {
            "ok": False,
            "requires_confirmation": True,
            "message": f"Refused unconfirmed command: {command}",
        }
    if is_command_dangerous(command):
        return {
            "ok": False,
            "blocked": True,
            "message": f"Safety policy blocked potentially destructive command: {command}",
        }
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:4000],
            "stderr": proc.stderr[:2000],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "timeout": True, "message": f"Command timed out after {timeout}s."}
    except Exception as exc:
        return {"ok": False, "message": f"Command failed: {exc}"}


def dispatch_node_command(action: str, params: Dict[str, Any]) -> Dict[str, Any]:
    if action == "system_stats":
        return get_system_stats()
    if action == "search_files":
        return search_files(query=str(params.get("query", "")), roots=params.get("roots"))
    if action == "read_file":
        return read_file(path=str(params.get("path", "")), max_chars=int(params.get("max_chars", 8000)))
    if action == "open_app":
        return open_app(app_name=str(params.get("app_name", "")))
    if action == "list_directory":
        return list_directory(path=str(params.get("path", "D:\\")), limit=int(params.get("limit", 60)))
    if action == "write_note":
        return write_note(
            filename=str(params.get("filename", "note.md")),
            content=str(params.get("content", "")),
            notes_dir=params.get("notes_dir"),
        )
    if action == "running_apps":
        return get_running_apps(limit=int(params.get("limit", 20)))
    if action == "open_url":
        return open_url(url=str(params.get("url", "")))
    if action == "browser_open":
        from laptop_agent.tools.browser_agent import browser_open

        return browser_open(url=str(params.get("url", "")))
    if action == "browser_search":
        from laptop_agent.tools.browser_agent import browser_search

        return browser_search(query=str(params.get("query", "")))
    if action == "browser_click":
        from laptop_agent.tools.browser_agent import browser_click

        return browser_click(target=str(params.get("target", "")))
    if action == "browser_type":
        from laptop_agent.tools.browser_agent import browser_type

        return browser_type(
            target=str(params.get("target", "")),
            text=str(params.get("text", "")),
            press_enter=bool(params.get("press_enter", False)),
        )
    if action == "browser_read_page":
        from laptop_agent.tools.browser_agent import browser_read_page

        return browser_read_page(max_chars=int(params.get("max_chars", 5000)))
    if action == "whatsapp_send":
        from laptop_agent.tools.browser_agent import whatsapp_send

        return whatsapp_send(
            contact=str(params.get("contact", "")),
            message=str(params.get("message", "")),
            confirmed=bool(params.get("confirmed", False)),
        )
    if action == "gui_type_text":
        from laptop_agent.tools.gui_agent import gui_type_text

        return gui_type_text(text=str(params.get("text", "")), press_enter=bool(params.get("press_enter", False)))
    if action == "gui_hotkey":
        from laptop_agent.tools.gui_agent import gui_hotkey

        return gui_hotkey(keys=list(params.get("keys") or []))
    if action == "gui_screen_info":
        from laptop_agent.tools.gui_agent import gui_screen_info

        return gui_screen_info()
    if action == "run_command":
        return run_safe_command(
            command=str(params.get("command", "")),
            confirmed=bool(params.get("confirmed", False)),
        )
    return {"ok": False, "message": f"Unknown laptop node action: {action}"}
