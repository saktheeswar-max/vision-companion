from __future__ import annotations

import datetime as dt
import io
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

SCOPES = ["https://www.googleapis.com/auth/drive.file", "https://www.googleapis.com/auth/drive.readonly"]
SUBFOLDERS = ("Projects", "Backups", "Notes", "VoiceLogs")


class GoogleDriveVault:
    """Google Drive API v3 connector for VISION's 5TB cloud vault."""

    def __init__(
        self,
        credentials_file: str | Path,
        token_file: str | Path,
        vault_name: str = "VISION_Vault",
    ) -> None:
        self.credentials_file = Path(credentials_file)
        self.token_file = Path(token_file)
        self.vault_name = vault_name
        self._service: Any = None
        self._folder_cache: Dict[str, str] = {}

    def is_configured(self) -> bool:
        return self.credentials_file.exists()

    def is_authenticated(self) -> bool:
        return self.token_file.exists() or bool(os.environ.get("GOOGLE_DRIVE_TOKEN_JSON", "").strip())

    def status(self) -> Dict[str, Any]:
        return {
            "configured": self.is_configured() or bool(os.environ.get("GOOGLE_DRIVE_TOKEN_JSON", "").strip()),
            "authenticated": self.is_authenticated(),
            "vault_name": self.vault_name,
            "credentials_file": str(self.credentials_file),
            "message": (
                "Connected to Google Drive vault."
                if self.is_authenticated()
                else (
                    "Credentials found — run authenticate() once to link your 5TB Google Drive."
                    if self.is_configured()
                    else "Place google_credentials.json in data/ to connect your 5TB Google Drive."
                )
            ),
        }

    def authenticate(self, interactive: bool = True) -> bool:
        """Load cached OAuth token (file or GOOGLE_DRIVE_TOKEN_JSON env var) or run one-time browser OAuth flow."""
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        creds: Optional[Credentials] = None
        env_token = os.environ.get("GOOGLE_DRIVE_TOKEN_JSON", "").strip()
        if env_token:
            creds = Credentials.from_authorized_user_info(json.loads(env_token), SCOPES)
        elif self.token_file.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif interactive and self.is_configured():
                flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), SCOPES)
                creds = flow.run_local_server(port=0)
            else:
                return False
            if not env_token:
                self.token_file.parent.mkdir(parents=True, exist_ok=True)
                self.token_file.write_text(creds.to_json(), encoding="utf-8")

        self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self.ensure_vault_structure()
        return True

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service
        if not self.is_authenticated():
            raise RuntimeError(self.status()["message"])
        ok = self.authenticate(interactive=False)
        if not ok:
            raise RuntimeError("Google Drive token expired or invalid. Re-authenticate locally.")
        return self._service

    def _find_or_create_folder(self, name: str, parent_id: Optional[str] = None) -> str:
        cache_key = f"{parent_id or 'root'}/{name}"
        if cache_key in self._folder_cache:
            return self._folder_cache[cache_key]

        svc = self._get_service()
        safe_name = name.replace("'", "\\'")
        q = f"mimeType = 'application/vnd.google-apps.folder' and name = '{safe_name}' and trashed = false"
        if parent_id:
            q += f" and '{parent_id}' in parents"

        resp = svc.files().list(q=q, fields="files(id, name)", pageSize=1).execute()
        files = resp.get("files", [])
        if files:
            fid = str(files[0]["id"])
        else:
            meta: Dict[str, Any] = {
                "name": name,
                "mimeType": "application/vnd.google-apps.folder",
            }
            if parent_id:
                meta["parents"] = [parent_id]
            created = svc.files().create(body=meta, fields="id").execute()
            fid = str(created["id"])

        self._folder_cache[cache_key] = fid
        return fid

    def ensure_vault_structure(self) -> Dict[str, str]:
        root_id = self._find_or_create_folder(self.vault_name)
        result = {"root": root_id}
        for sub in SUBFOLDERS:
            result[sub] = self._find_or_create_folder(sub, parent_id=root_id)
        return result

    def search_files(self, query: str, limit: int = 15) -> Dict[str, Any]:
        if not self.is_authenticated():
            return {"ok": False, "files": [], "message": self.status()["message"]}
        try:
            svc = self._get_service()
            safe = query.replace("'", "\\'")
            q = f"trashed = false and (name contains '{safe}' or fullText contains '{safe}')" if safe else "trashed = false"
            resp = (
                svc.files()
                .list(
                    q=q,
                    pageSize=min(max(limit, 1), 50),
                    fields="files(id, name, mimeType, size, modifiedTime, webViewLink)",
                    orderBy="modifiedTime desc",
                )
                .execute()
            )
            return {"ok": True, "files": resp.get("files", [])}
        except Exception as exc:
            return {"ok": False, "files": [], "message": f"Drive search error: {exc}"}

    def read_file_text(self, file_id: str, max_chars: int = 12000) -> Dict[str, Any]:
        if not self.is_authenticated():
            return {"ok": False, "content": "", "message": self.status()["message"]}
        try:
            from googleapiclient.http import MediaIoBaseDownload

            svc = self._get_service()
            meta = svc.files().get(fileId=file_id, fields="id, name, mimeType").execute()
            mime = meta.get("mimeType", "")
            name = meta.get("name", file_id)

            buf = io.BytesIO()
            if mime == "application/vnd.google-apps.document":
                req = svc.files().export_media(fileId=file_id, mimeType="text/plain")
            elif mime == "application/vnd.google-apps.spreadsheet":
                req = svc.files().export_media(fileId=file_id, mimeType="text/csv")
            else:
                req = svc.files().get_media(fileId=file_id)

            downloader = MediaIoBaseDownload(buf, req)
            done = False
            while not done:
                _, done = downloader.next_chunk()

            raw = buf.getvalue()
            if mime == "application/pdf" or name.lower().endswith(".pdf"):
                from pypdf import PdfReader

                reader = PdfReader(io.BytesIO(raw))
                text = "\n".join((page.extract_text() or "") for page in reader.pages)
            else:
                text = raw.decode("utf-8", errors="replace")

            return {"ok": True, "name": name, "mimeType": mime, "content": text[:max_chars]}
        except Exception as exc:
            return {"ok": False, "content": "", "message": f"Drive read error: {exc}"}

    def upload_file(self, local_path: str | Path, subfolder: str = "Projects", remote_name: Optional[str] = None) -> Dict[str, Any]:
        if not self.is_authenticated():
            return {"ok": False, "message": self.status()["message"]}
        path = Path(local_path)
        if not path.exists():
            return {"ok": False, "message": f"Local file not found: {path}"}
        try:
            from googleapiclient.http import MediaFileUpload

            svc = self._get_service()
            folders = self.ensure_vault_structure()
            parent_id = folders.get(subfolder, folders["root"])
            mime, _ = mimetypes.guess_type(str(path))
            media = MediaFileUpload(str(path), mimetype=mime or "application/octet-stream", resumable=True)
            meta = {"name": remote_name or path.name, "parents": [parent_id]}
            created = svc.files().create(body=meta, media_body=media, fields="id, name, webViewLink").execute()
            return {"ok": True, "file": created}
        except Exception as exc:
            return {"ok": False, "message": f"Drive upload error: {exc}"}

    def backup_memory_db(self, db_path: str | Path) -> Dict[str, Any]:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        return self.upload_file(db_path, subfolder="Backups", remote_name=f"vision_memory_{stamp}.db")

    def restore_latest_memory_db(self, db_path: str | Path) -> Dict[str, Any]:
        """Download newest vision_memory_*.db snapshot from VISION_Vault/Backups."""
        if not self.is_authenticated():
            return {"ok": False, "message": self.status()["message"]}
        try:
            from googleapiclient.http import MediaIoBaseDownload

            svc = self._get_service()
            folders = self.ensure_vault_structure()
            backups_id = folders["Backups"]
            q = (
                f"'{backups_id}' in parents and name contains 'vision_memory_' "
                "and trashed = false"
            )
            resp = (
                svc.files()
                .list(q=q, pageSize=1, fields="files(id, name, modifiedTime)", orderBy="name desc")
                .execute()
            )
            files = resp.get("files", [])
            if not files:
                return {"ok": False, "message": "No backup snapshots found in VISION_Vault/Backups."}

            latest = files[0]
            target = Path(db_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            req = svc.files().get_media(fileId=latest["id"])
            buf = io.BytesIO()
            downloader = MediaIoBaseDownload(buf, req)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            target.write_bytes(buf.getvalue())
            return {"ok": True, "restored_from": latest["name"], "bytes": len(buf.getvalue())}
        except Exception as exc:
            return {"ok": False, "message": f"Drive restore error: {exc}"}
