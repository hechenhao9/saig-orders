"""配置：全部来自仓库根目录的 .env 或环境变量，代码里不写任何密钥。"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from saigkit.paths import repo_root

Role = Literal["fast", "writer", "vision"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # 大模型（OpenAI 兼容接口）
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model_fast: str = ""
    llm_model_writer: str = ""
    llm_model_vision: str = ""
    llm_model_fallback: str = ""
    llm_timeout_s: float = Field(default=60, gt=0)
    # 推理模型会先“想”再答，给的额度太小会返回空字符串（2026 年实测）。这里是下限，不是上限。
    llm_min_tokens: int = Field(default=2000, ge=1)

    # 运行
    host: str = "127.0.0.1"
    data_dir: Path | None = None
    database_url: str = ""  # 不填：每题一个 SQLite 文件 data/<题目>.db

    def model_for(self, role: Role) -> str:
        """某种用途用哪个模型；writer、vision 没配就退回 fast。"""
        chosen = {
            "fast": self.llm_model_fast,
            "writer": self.llm_model_writer,
            "vision": self.llm_model_vision,
        }[role]
        return chosen or self.llm_model_fast

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model_fast)

    def resolved_data_dir(self) -> Path:
        folder = self.data_dir or repo_root() / "data"
        folder.mkdir(parents=True, exist_ok=True)
        return folder


@cache
def get_settings() -> Settings:
    return Settings(_env_file=repo_root() / ".env", _env_file_encoding="utf-8-sig")
