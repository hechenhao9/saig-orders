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
    # 单次请求的超时：即时问答要快，长文和看图可以等久一点。llm_deadline_s 是一次调用连重试在内的总时限。
    llm_timeout_fast_s: float = Field(default=30, gt=0)
    llm_timeout_s: float = Field(default=90, gt=0)
    llm_deadline_s: float = Field(default=120, gt=0)
    # 公网网址会写在公开仓库里，谁都能点。每小时调用数到这个上限就先拒绝，保住密钥额度；0 为不限。
    llm_max_calls_per_hour: int = Field(default=1000, ge=0)
    # 推理模型会先“想”再答，给的额度太小会返回空字符串（2026 年实测）。这里是下限，不是上限。
    llm_min_tokens: int = Field(default=2000, ge=1)

    # 运行
    host: str = "127.0.0.1"
    data_dir: Path | None = None
    database_url: str = ""  # 不填：每题一个 SQLite 文件 data/<题目>.db；填了则所有题共用这一个库
    root_path: str = ""  # 线上挂在子路径（/07-trace）下时由部署文件传入，接口文档页靠它找到 openapi.json

    def model_for(self, role: Role) -> str:
        """某种用途用哪个模型；writer、vision 没配就退回 fast。"""
        chosen = {
            "fast": self.llm_model_fast,
            "writer": self.llm_model_writer,
            "vision": self.llm_model_vision,
        }[role]
        return chosen or self.llm_model_fast

    def timeout_for(self, role: Role) -> float:
        return self.llm_timeout_fast_s if role == "fast" else self.llm_timeout_s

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
