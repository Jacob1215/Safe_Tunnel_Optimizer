"""数据库引擎与会话。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import get_settings


_settings = get_settings()
engine = create_engine(
    _settings.db_url,
    echo=False,
    connect_args={"check_same_thread": False},  # SQLite 多线程安全
)


def _add_column_fallback(table: str, column: str, type_sql: str) -> None:
    """老版 SQLite（<3.35）没有 IF NOT EXISTS：先用 PRAGMA 探测列存在再 ADD。

    被上面 init_db 异常分支兜底调用；新版 SQLite 根本走不到这里。
    """
    with engine.connect() as conn:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {row[1] for row in rows}  # 第 1 列（name）是列名
        if column in existing:
            return
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {type_sql}"))
        conn.commit()


def init_db() -> None:
    """建表 + 轻量列迁移（V0.0.2 新增列向后兼容补加）。

    注意：SQLModel.metadata.create_all 对已存在的表**不会**自动补新列，
    这里用原生 DDL 做最小迁移：只在列不存在时 ALTER ADD，保证老库升级无副作用。
    """
    # 触发模型注册
    from app.core import models  # noqa: F401

    SQLModel.metadata.create_all(engine)

    # V0.0.2: GeoParamRecord 加 geo_overview 列（SQLite 3.35+ 支持 IF NOT EXISTS）
    try:
        with engine.connect() as conn:
            # 列类型 TEXT，允许 NULL，不设默认值——老行保持 NULL，符合"允许为空"
            conn.execute(text(
                "ALTER TABLE geo_param_record ADD COLUMN IF NOT EXISTS geo_overview TEXT"
            ))
            conn.commit()
    except Exception:
        # 老版 SQLite（<3.35）不支持 IF NOT EXISTS，会抛 OperationalError；改为先探测再加
        _add_column_fallback("geo_param_record", "geo_overview", "TEXT")


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务作用域：成功提交，异常回滚。"""
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def get_session() -> Iterator[Session]:
    """FastAPI 依赖注入用。"""
    with Session(engine) as session:
        yield session
