from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

import httpx

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".gradle",
    "build",
    "dist",
    ".cache",
    "data",
    "tools",
    "models",
}

TEXT_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".kt", ".java", ".cs", ".cpp", ".c", ".h",
    ".m", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".sql", ".html",
    ".css", ".ps1", ".sh", ".xml", ".gradle",
}


def chunk_text(text: str, chunk_size: int = 900, overlap: int = 120) -> List[str]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: List[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        chunks.append(clean[start:end])
        if end >= len(clean):
            break
        start = max(start + 1, end - overlap)
    return chunks


class ProjectIndexer:
    """Scans laptop project directories and syncs chunks to VISION's Brain memory."""

    def __init__(self, max_file_bytes: int = 250_000, max_files_per_dir: int = 200) -> None:
        self.max_file_bytes = max_file_bytes
        self.max_files_per_dir = max_files_per_dir

    def scan_directory(self, root_dir: Path | str, project_name: str | None = None) -> List[Dict[str, Any]]:
        root = Path(root_dir)
        if not root.exists() or not root.is_dir():
            return []
        pname = project_name or root.name
        items: List[Dict[str, Any]] = []

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                path = Path(dirpath) / name
                if path.suffix.lower() not in TEXT_EXTENSIONS:
                    continue
                try:
                    if path.stat().st_size > self.max_file_bytes:
                        continue
                    content = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                chunks = chunk_text(content)
                if not chunks:
                    continue
                rel = str(path.relative_to(root))
                items.append({
                    "project_name": pname,
                    "file_path": rel,
                    "chunks": chunks[:20],
                    "source": "laptop",
                })
                if len(items) >= self.max_files_per_dir:
                    return items
        return items

    def sync_to_brain(
        self,
        directories: List[Path],
        brain_url: str,
        auth_token: str = "",
    ) -> Dict[str, Any]:
        all_files: List[Dict[str, Any]] = []
        for d in directories:
            all_files.extend(self.scan_directory(d))

        if not all_files:
            return {"ok": True, "files_indexed": 0, "chunks_indexed": 0, "message": "No indexable project files found."}

        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        url = brain_url.rstrip("/") + "/api/memory/index"
        total_chunks = 0
        with httpx.Client(timeout=30.0) as client:
            # Upload in batches of 25 files
            for i in range(0, len(all_files), 25):
                batch = all_files[i : i + 25]
                resp = client.post(url, json={"files": batch}, headers=headers)
                resp.raise_for_status()
                total_chunks += int(resp.json().get("chunks_indexed", 0))

        return {"ok": True, "files_indexed": len(all_files), "chunks_indexed": total_chunks}
