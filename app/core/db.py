"""数据库引擎与会话。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlmodel import Session, SQLModel, create_engine

from app.core.config import get_settings


_settings = get_settings()
engine = create_engine(
    _settings.db_url,
    echo=False,
    connect_args={"check_same_thread": False},  # SQLite 多线程安全
)


def init_db() -> None:
    """建表。需在所有模型导入后调用。"""
    # 触发模型注册
    from app.core import models  # noqa: F401

    SQLModel.metadata.create_all(engine)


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
