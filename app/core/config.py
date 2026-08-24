"""应用配置：从环境变量读取，pydantic-settings 自动校验。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# 项目根目录：app/core/config.py -> app -> 项目根
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """全局配置，可由 .env 覆盖。"""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=(),  # 允许 model_dir / model_config 等字段名
    )

    # 数据库文件路径（SQLite 单文件）
    db_path: Path = Field(default=Path("data/sto.db"))

    # 机器学习模型权重目录
    model_dir: Path = Field(default=Path("models"))

    # 量化码表与配置编码字典目录
    mapping_dir: Path = Field(default=Path("mappings"))

    # 服务端口
    port: int = Field(default=8000, ge=1, le=65535)

    # 日志级别
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # 无真实模型时是否启用桩实现跑通链路
    allow_stub_models: bool = True

    # 上传目录（掌子面照片 / 地质素描图落盘位置）
    upload_dir: Path = Field(default=Path("data/uploads"))

    # 单张图片大小上限（5MB）
    max_image_bytes: int = 5 * 1024 * 1024

    # 允许的图片后缀
    allowed_image_suffixes: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".webp")

    @property
    def db_url(self) -> str:
        """SQLite 连接串。"""
        abs_path = self.db_path if self.db_path.is_absolute() else (PROJECT_ROOT / self.db_path)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{abs_path.as_posix()}"

    @property
    def model_dir_abs(self) -> Path:
        p = self.model_dir if self.model_dir.is_absolute() else (PROJECT_ROOT / self.model_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def mapping_dir_abs(self) -> Path:
        p = self.mapping_dir if self.mapping_dir.is_absolute() else (PROJECT_ROOT / self.mapping_dir)
        return p

    @property
    def upload_dir_abs(self) -> Path:
        """上传根目录，按访问权限创建并返回绝对路径。"""
        p = self.upload_dir if self.upload_dir.is_absolute() else (PROJECT_ROOT / self.upload_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p


_settings: Settings | None = None


def get_settings() -> Settings:
    """单例配置访问器。"""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
