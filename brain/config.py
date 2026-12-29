from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    vision_name: str = "VISION"
    vision_user_name: str = "Sir"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    vision_auth_token: str = "change-me-to-a-strong-secret"

    brain_host: str = "0.0.0.0"
    brain_port: int = 8765
    brain_url: str = "http://127.0.0.1:8765"

    vision_data_dir: str = str(PROJECT_ROOT / "data")
    vision_models_dir: str = str(PROJECT_ROOT / "models")

    google_drive_credentials_file: str = str(PROJECT_ROOT / "data" / "google_credentials.json")
    google_drive_token_file: str = str(PROJECT_ROOT / "data" / "google_token.json")
    google_drive_vault_name: str = "VISION_Vault"

    voice_verify_threshold: float = 0.72
    indexed_project_dirs: str = ""
    tts_voice: str = "en-GB-RyanNeural"

    @property
    def data_dir(self) -> Path:
        p = Path(self.vision_data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def models_dir(self) -> Path:
        p = Path(self.vision_models_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def memory_db_path(self) -> Path:
        return self.data_dir / "vision_memory.db"

    @property
    def voiceprint_path(self) -> Path:
        return self.data_dir / "voiceprint.npz"

    @property
    def project_dirs_list(self) -> List[Path]:
        if not self.indexed_project_dirs.strip():
            return []
        return [
            Path(item.strip())
            for item in self.indexed_project_dirs.split(",")
            if item.strip()
        ]


def get_settings() -> Settings:
    settings = Settings()
    # Ensure directories exist immediately
    _ = settings.data_dir
    _ = settings.models_dir
    return settings
