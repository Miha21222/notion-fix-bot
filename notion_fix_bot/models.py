import datetime as dt

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.ext.asyncio import AsyncAttrs, AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(AsyncAttrs, DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(150))
    phone_number: Mapped[str] = mapped_column(String(32))
    registered_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.UTC)
    )
    requests: Mapped[list["ChangeRequest"]] = relationship(back_populates="user")


class ChangeRequest(Base):
    __tablename__ = "change_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    urgency: Mapped[int] = mapped_column(Integer)
    importance: Mapped[int] = mapped_column(Integer)
    change_type: Mapped[str] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(Text)
    screenshot_file_ids: Mapped[str] = mapped_column(Text)
    pending_message_ids: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.UTC)
    )
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    completed_by_tg_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    completed_by_name: Mapped[str | None] = mapped_column(String(150), nullable=True)

    user: Mapped[User] = relationship(back_populates="requests")
    answer: Mapped["RequestAnswer | None"] = relationship(
        back_populates="request",
        uselist=False,
    )


class RequestAnswer(Base):
    __tablename__ = "request_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("change_requests.id"),
        unique=True,
        index=True,
    )
    text: Mapped[str] = mapped_column(Text)
    image_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    answered_by_tg_id: Mapped[int] = mapped_column(BigInteger)
    answered_by_name: Mapped[str] = mapped_column(String(150))
    reply_message_id: Mapped[int] = mapped_column(BigInteger)
    admin_message_ids: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.UTC)
    )

    request: Mapped[ChangeRequest] = relationship(back_populates="answer")


def create_engine_and_session(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker]:
    engine = create_async_engine(database_url)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def init_models(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        columns = (
            (await connection.exec_driver_sql("PRAGMA table_info(request_answers)"))
            .mappings()
            .all()
        )
        if "admin_message_ids" not in {column["name"] for column in columns}:
            await connection.exec_driver_sql(
                "ALTER TABLE request_answers "
                "ADD COLUMN admin_message_ids TEXT NOT NULL DEFAULT '[]'"
            )
