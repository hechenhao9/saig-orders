from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from saigkit.db import TYPE_ANNOTATIONS, make_engine, make_session_factory, utcnow


class Base(DeclarativeBase):
    type_annotation_map = TYPE_ANNOTATIONS


class Note(Base):
    __tablename__ = "test_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow)


@pytest.fixture
def factory():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[Note.__table__])
    return make_session_factory(engine)


def test_datetimes_come_back_timezone_aware_in_utc(factory) -> None:
    beijing_noon = datetime(2027, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=8)))
    with factory.begin() as session:
        session.add(Note(at=beijing_noon))

    with factory() as session:
        loaded = session.scalars(select(Note)).one().at

    assert loaded == beijing_noon
    assert loaded.tzinfo is UTC
    assert loaded.hour == 4


def test_naive_datetimes_are_rejected(factory) -> None:
    with pytest.raises(StatementError, match="必须带时区"), factory.begin() as session:
        session.add(Note(at=datetime(2027, 1, 1, 12, 0)))
