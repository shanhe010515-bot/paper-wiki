from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)


class Settings:
    def __init__(self) -> None:
        self.openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
        self.openai_api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
        # Slow/Deep model for full PDF reading & Wiki synthesis
        self.openai_model: str = os.getenv("OPENAI_MODEL", "deepseek-v4.1-flash").strip()
        self.vision_model: str = os.getenv("VISION_MODEL", "").strip() or self.openai_model
        # Fast non-reasoning model for TikTok discovery feed cards (3-5s per batch!)
        self.feed_model: str = os.getenv("FEED_MODEL", "").strip() or self.openai_model
        # Embedding model for cross-paper semantic retrieval & Ask-My-Wiki
        self.embedding_model: str = os.getenv("EMBEDDING_MODEL", "qwen3-embedding-8b").strip()
        # Optional access PIN/password to protect remote/LAN usage
        self.access_token: str = os.getenv("ACCESS_TOKEN", "").strip()

        self.enable_vision: bool = os.getenv("ENABLE_VISION", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.port: int = int(os.getenv("PORT", "8765"))

        raw_vault = os.getenv("VAULT_PATH", "./vault").strip()
        vault_path = Path(raw_vault)
        if not vault_path.is_absolute():
            vault_path = (PROJECT_ROOT / vault_path).resolve()
        self.vault_path: Path = vault_path

        self.profile: dict[str, Any] = self._load_profile()

    def _load_profile(self) -> dict[str, Any]:
        profile_file = PROJECT_ROOT / "profile.yaml"
        if not profile_file.exists():
            return {
                "reader_perspective": "科研与工程两者兼顾",
                "focus_domains": ["LLM", "Agent", "LLM 安全", "Agent 安全"],
                "default_wiki_topics": [
                    "大厂前沿与LLM核心架构",
                    "LLM-Agent架构与规划",
                    "Agent安全-攻击与防御演进",
                ],
            }
        with profile_file.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def reload(self) -> None:
        load_dotenv(PROJECT_ROOT / ".env", override=True)
        self.__init__()


settings = Settings()
