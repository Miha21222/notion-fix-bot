import datetime as dt
import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import joinedload

from .models import ChangeRequest, RequestAnswer, User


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

    async def get_request_for_answer(self, request_id: int) -> ChangeRequest | None:
        async with self._session_factory() as session:
            return await session.scalar(
                select(ChangeRequest)
                .options(joinedload(ChangeRequest.user), joinedload(ChangeRequest.answer))
                .where(ChangeRequest.id == request_id)
            )

    async def claim_request_for_answer(self, request_id: int) -> ChangeRequest | None:
        async with self._session_factory() as session:
            result = await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "pending",
                )
                .values(status="answering")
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

    async def save_answer(
        self,
        request_id: int,
        text: str,
        image_file_id: str | None,
        answered_by_tg_id: int,
        answered_by_name: str,
        reply_message_id: int,
        admin_message_ids: Sequence[int],
    ) -> RequestAnswer:
        answer = RequestAnswer(
            request_id=request_id,
            text=text,
            image_file_id=image_file_id,
            answered_by_tg_id=answered_by_tg_id,
            answered_by_name=answered_by_name,
            reply_message_id=reply_message_id,
            admin_message_ids=json.dumps(list(admin_message_ids)),
        )
        async with self._session_factory() as session:
            session.add(answer)
            result = await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "answering",
                )
                .values(status="answered")
            )
            if result.rowcount != 1:
                await session.rollback()
                raise RuntimeError("Request is not awaiting an answer")
            await session.commit()
            await session.refresh(answer)
            return answer

    async def release_answer(self, request_id: int) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "answering",
                )
                .values(status="pending")
            )
            await session.commit()

    async def claim_answered_request(self, request_id: int) -> ChangeRequest | None:
        async with self._session_factory() as session:
            result = await session.execute(
                update(ChangeRequest)
                .where(
                    ChangeRequest.id == request_id,
                    ChangeRequest.status == "answered",
                )
                .values(status="closing")
            )
            if result.rowcount != 1:
                await session.rollback()
                return None
            await session.commit()
            return await session.scalar(
                select(ChangeRequest)
                .options(joinedload(ChangeRequest.user), joinedload(ChangeRequest.answer))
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
                .values(status="answered")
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
