"""Confirmation gate for destructive actions (voice 'подтверждаю' + Telegram inline buttons)."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from jarvis.config import SafetyConfig

log = logging.getLogger("jarvis.safety")

NotifyHandler = Callable[["PendingConfirmation"], Awaitable[None]]


@dataclass
class PendingConfirmation:
    confirm_id: str
    action: str
    details: str
    source: str
    future: asyncio.Future[bool] = field(repr=False)


class SafetyGate:
    """Coordinates fast confirmation for destructive commands across voice, CLI, and Telegram."""

    def __init__(self, config: SafetyConfig) -> None:
        self.config = config
        self._pending: dict[str, PendingConfirmation] = {}
        self._latest_id: str | None = None
        self._notifiers: list[NotifyHandler] = []

    def register_notifier(self, handler: NotifyHandler) -> None:
        self._notifiers.append(handler)

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    def resolve(self, confirm_id: str | None, approved: bool, by: str = "user") -> bool:
        target_id = confirm_id or self._latest_id
        if not target_id or target_id not in self._pending:
            return False
        item = self._pending.pop(target_id)
        if self._latest_id == target_id:
            self._latest_id = next(reversed(self._pending), None)
        if not item.future.done():
            item.future.set_result(approved)
            log.info(
                "Safety action %s (%s) %s by %s",
                item.confirm_id,
                item.action,
                "APPROVED" if approved else "DENIED",
                by,
            )
            return True
        return False

    def try_resolve_text(self, text: str, by: str = "voice") -> tuple[bool, bool | None]:
        """Inspect incoming speech/text while a confirmation is pending.

        Returns (was_handled, approved_or_none).
        """
        if not self._pending:
            return False, None

        cleaned = re.sub(r"[^\wа-яА-ЯёЁ\s]+", " ", text.lower()).strip()
        words = set(cleaned.split())

        if any(w in words or cleaned == w for w in self.config.confirm_words):
            self.resolve(self._latest_id, True, by=by)
            return True, True
        if any(w in words or cleaned == w for w in self.config.cancel_words):
            self.resolve(self._latest_id, False, by=by)
            return True, False
        return False, None

    async def request_confirmation(
        self,
        action: str,
        details: str,
        *,
        source: str = "pc_voice",
        timeout_sec: int | None = None,
    ) -> bool:
        loop = asyncio.get_running_loop()
        confirm_id = uuid.uuid4().hex[:8]
        fut: asyncio.Future[bool] = loop.create_future()
        item = PendingConfirmation(
            confirm_id=confirm_id,
            action=action,
            details=details,
            source=source,
            future=fut,
        )
        self._pending[confirm_id] = item
        self._latest_id = confirm_id

        log.warning("Confirmation requested [%s]: %s — %s", confirm_id, action, details)
        for notifier in self._notifiers:
            try:
                await notifier(item)
            except Exception as exc:
                log.error("Safety notifier error: %s", exc)

        timeout = timeout_sec or self.config.confirmation_timeout_sec
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(confirm_id, None)
            if self._latest_id == confirm_id:
                self._latest_id = next(reversed(self._pending), None)
            log.warning("Confirmation [%s] timed out after %ss — denied.", confirm_id, timeout)
            return False
