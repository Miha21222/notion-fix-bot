import datetime as dt
import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import joinedload

from .models import ChangeRequest, User


class Repository:
    def __init__(self, session_factory: async_sessionmaker) -> None:
        self._session_factory = session_factory

    async def get_user(self, tg_id: int) -> User | None:
        async with self._session_factory() as session:
            return await session.scalar(select(User).where(User.tg_id == tg_id))

    async def register_user(
        self,
        tg_id: int,
        username: str | None,
        full_name: str,
        phone_number: str,
    ) -> User:
        async with self._session_factory() as session:
            user = await session.scalar(select(User).where(User.tg_id == tg_id))
            if user is None:
                user = User(
                    tg_id=tg_id,
                    username=username,
                    full_name=full_name,
                    phone_number=phone_number,
                )
                session.add(user)
            else:
                user.username = username
                user.full_name = full_name
                user.phone_number = phone_number
            await session.commit()
            return user

    async def create_request(
        self,
        user_id: int,
        urgency: int,
        importance: int,
        change_type: str,
        description: str,
        screenshot_file_ids: Sequence[str],
    ) -> ChangeRequest:
        item = ChangeRequest(
            user_id=user_id,
            urgency=urgency,
            importance=importance,
            change_type=change_type,
            description=description,
            screenshot_file_ids=json.dumps(list(screenshot_file_ids)),
        )
        async with self._session_factory() as session:
            session.add(item)
            await session.commit()
            await session.refresh(item)
            return item

    async def delete_request(self, request_id: int) -> None:
        async with self._session_factory() as session:
            await session.execute(delete(ChangeRequest).where(ChangeRequest.id == request_id))
            await session.commit()

    async def set_pending_message_ids(self, request_id: int, message_ids: Sequence[int]) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(ChangeRequest)
                .where(ChangeRequest.id == request_id)
                .values(pending_message_ids=json.dumps(list(message_ids)))
            )
            await session.commit()

    async def claim_pending_request(self, request_id: int) -> ChangeRequest | None:
        async with self._session_factory() as session:
            result = await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "pending",
                )
                .values(status="closing")
            )
            if result.rowcount != 1:
                await session.rollback()
                return None
            await session.commit()
            return await session.scalar(
                select(ChangeRequest)
                .options(joinedload(ChangeRequest.user))
                .where(ChangeRequest.id == request_id)
            )

    async def release_request(self, request_id: int) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "closing",
                )
                .values(status="pending")
            )
            await session.commit()

    async def complete_request(
        self,
        request_id: int,
        completed_by_tg_id: int,
        completed_by_name: str,
    ) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(ChangeRequest)
                .where(ChangeRequest.id == request_id)
                .values(
                    status="completed",
                    completed_at=dt.datetime.now(dt.UTC),
                    completed_by_tg_id=completed_by_tg_id,
                    completed_by_name=completed_by_name,
                )
            )
            await session.commit()


def decode_json_list(value: str | None) -> list[Any]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []
