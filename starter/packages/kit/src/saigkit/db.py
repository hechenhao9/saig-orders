"""数据库：SQLAlchemy 2，每题一个 SQLite 文件。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import (
    Column,
    DateTime,
    Dialect,
    Engine,
    MetaData,
    TypeDecorator,
    create_engine,
    event,
    inspect,
)
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

log = logging.getLogger("saigkit.db")


class UTCDateTime(TypeDecorator[datetime]):
    """时间一律按 UTC 存取，读出来带时区。

    SQLite 不保存时区，直接用 DateTime 读出来是“裸”时间，前端会把它当成本地时间，差出 8 小时。
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("时间必须带时区：用 saigkit.db.utcnow()，不要用 datetime.now()")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


# 每道题在自己的 models.py 里这样建基类（见示例题）：
#
#     class Base(DeclarativeBase):
#         type_annotation_map = TYPE_ANNOTATIONS
#
# 每题一个独立的基类，各有各的表清单和类名登记：每题只建自己的表，
# 几道题的表名、类名重了也互不影响（同一个进程里跑所有题的测试时尤其要紧）。
# TYPE_ANNOTATIONS 让 datetime 字段自动使用 UTCDateTime。
TYPE_ANNOTATIONS: dict[Any, Any] = {datetime: UTCDateTime}


def utcnow() -> datetime:
    return datetime.now(UTC)


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)

    in_memory = url in ("sqlite://", "sqlite:///:memory:")
    kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
    if in_memory:  # 测试用：所有连接共用同一个内存库
        kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        if not in_memory:
            cur.execute("PRAGMA journal_mode=WAL")  # 读写互不阻塞，手机和电脑同时操作不卡
            cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def sync_schema(engine: Engine, metadata: MetaData) -> None:
    """建表；表已存在但模型里多了字段时，把缺的列补上。

    线上的数据库文件跨版本保留，只建表不补列的话，加一个字段就会让所有接口报“没有这一列”。
    只处理“加列”：可以为空或带默认值的列直接补；其余情况（改类型、加必填列）明确报错，
    不带病启动。比赛用不上完整的迁移工具，这一种情况覆盖了绝大多数改动。
    """
    metadata.create_all(engine)
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in metadata.sorted_tables:
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                default = _scalar_default(column)
                if not column.nullable and default is None:
                    raise RuntimeError(
                        f"表 {table.name} 缺少必填列 {column.name}，无法自动补上。"
                        f"给它一个默认值，或者删掉 data/ 下这道题的数据库文件后重启。"
                    )
                ddl = (
                    f"ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(engine.dialect)}"
                )
                conn.exec_driver_sql(ddl)
                if default is not None:
                    conn.execute(table.update().values({column.name: default}))
                log.warning("数据库已补列：%s.%s", table.name, column.name)


def _scalar_default(column: Column[Any]) -> Any:
    default = column.default
    return getattr(default, "arg", None) if default is not None and default.is_scalar else None


def get_session(request: Request) -> Iterator[Session]:
    """一次请求一个会话：正常结束提交，出错回滚。"""
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def get_session_factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    return factory


# scope="function"：接口函数一返回就提交，然后才回包。
# 否则浏览器先收到“成功”，紧接着的下一个请求可能还查不到刚写的数据。
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
# 流式接口答完之后还要写库（那时请求的会话已经关了），用它另开一个会话。
SessionFactoryDep = Annotated[sessionmaker[Session], Depends(get_session_factory)]
