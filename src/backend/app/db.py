"""SQLite 引擎、连接 PRAGMA 与事务会话封装。

约束来源：docs/facts/database-schema.md
- 每次建立连接必须执行 `journal_mode=WAL`、`foreign_keys=ON`、`busy_timeout=5000`；
- 数据库文件固定为 `{DATA_DIR}/db/app.db`；
- 表结构由 `app.models` 的 SQLAlchemy 2.0 实体声明，启动时 `create_all` 建表建索引。
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings

# SQLite 连接级强制 PRAGMA
PRAGMA_STATEMENTS: tuple[str, ...] = (
    "PRAGMA journal_mode=WAL;",
    "PRAGMA foreign_keys=ON;",
    "PRAGMA busy_timeout=5000;",
)

# 启动时必须存在的持久化子目录（相对 DATA_DIR）
REQUIRED_DATA_SUBDIRS: tuple[str, ...] = ("db", "uploads/images", "cache/tts")


class Base(DeclarativeBase):
    """全部 ORM 实体的声明式基类。"""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def ensure_data_directories(data_dir: Path) -> dict[str, Path]:
    """创建并返回 `{DATA_DIR}/db`、`uploads/images`、`cache/tts` 三个目录。"""
    data_dir = Path(data_dir)
    created: dict[str, Path] = {}
    for subdir in REQUIRED_DATA_SUBDIRS:
        target = data_dir / subdir
        target.mkdir(parents=True, exist_ok=True)
        created[subdir] = target
    return created


def _apply_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """SQLAlchemy connect 事件：每条新连接都强制写入 SQLite PRAGMA。"""
    cursor = dbapi_connection.cursor()
    try:
        for statement in PRAGMA_STATEMENTS:
            cursor.execute(statement)
            # journal_mode / busy_timeout 会返回一行结果，消费掉以确保 PRAGMA 真正生效
            cursor.fetchall()
    finally:
        cursor.close()


def create_sqlite_engine(settings: Settings) -> Engine:
    """按配置创建 SQLite 引擎，并绑定连接级 PRAGMA 监听器。"""
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        settings.database_url,
        future=True,
        # timeout 与 busy_timeout 对齐，双保险避免 SQLITE_BUSY
        connect_args={"timeout": 5.0, "check_same_thread": False},
    )
    event.listen(engine, "connect", _apply_sqlite_pragmas)
    return engine


def init_db(settings: Settings) -> Engine:
    """初始化数据目录与数据库：建表、建索引，并登记为进程内当前引擎。"""
    global _engine, _session_factory

    ensure_data_directories(settings.data_dir)

    if _engine is not None:
        _engine.dispose()

    engine = create_sqlite_engine(settings)

    # 延迟导入，确保所有 ORM 实体已注册到 Base.metadata
    from app import models  # noqa: F401  (导入副作用：注册实体)

    Base.metadata.create_all(bind=engine)

    _engine = engine
    _session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine


def get_engine() -> Engine:
    """返回当前已初始化的引擎，未初始化时抛出明确错误。"""
    if _engine is None:
        raise RuntimeError("数据库尚未初始化，请先调用 app.db.init_db(settings)")
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        raise RuntimeError("数据库尚未初始化，请先调用 app.db.init_db(settings)")
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：请求级数据库会话。"""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """脚本/服务层事务上下文：正常提交，异常回滚。"""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def dispose_db() -> None:
    """释放当前引擎（应用关闭或测试切换临时库时调用）。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


__all__ = [
    "Base",
    "PRAGMA_STATEMENTS",
    "REQUIRED_DATA_SUBDIRS",
    "create_sqlite_engine",
    "dispose_db",
    "ensure_data_directories",
    "get_db",
    "get_engine",
    "get_session_factory",
    "init_db",
    "session_scope",
]
