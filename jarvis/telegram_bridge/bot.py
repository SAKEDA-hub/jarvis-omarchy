"""24/7 Async Telegram bridge (aiogram v3): text, voice via local STT, files/screenshots, safety buttons."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from jarvis.core.safety import PendingConfirmation

if TYPE_CHECKING:
    from jarvis.core.engine import JarvisCore
    from jarvis.voice.stt import JarvisSTT
    from jarvis.voice.tts import JarvisTTS

log = logging.getLogger("jarvis.telegram")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


class TelegramBridge:
    """Runs aiogram polling alongside JarvisCore sharing memory, tools, STT, and SafetyGate."""

    def __init__(
        self,
        core: "JarvisCore",
        stt: "JarvisSTT | None" = None,
        tts: "JarvisTTS | None" = None,
    ) -> None:
        self.core = core
        self.stt = stt
        self.tts = tts
        self.settings = core.settings
        self.bot: Bot | None = None
        self.dp: Dispatcher | None = None
        self._allowed_user_id: int | None = self.settings.telegram_user_id
        self._last_chat_id: int | None = self._allowed_user_id
        self._task: asyncio.Task[Any] | None = None

    @property
    def is_enabled(self) -> bool:
        return self.settings.has_telegram

    def _is_authorized(self, user_id: int | None) -> bool:
        if user_id is None:
            return False
        if self._allowed_user_id is None:
            return False
        return user_id == self._allowed_user_id

    async def start(self) -> None:
        if not self.is_enabled:
            log.info(
                "Telegram bridge skipped: TELEGRAM_BOT_TOKEN не задан (в .env оставлен шаблон)."
            )
            return

        self.bot = Bot(token=self.settings.telegram_bot_token or "")
        self.dp = Dispatcher()
        router = Router()

        # Register safety confirmation notifier (sends inline Approve/Cancel buttons to phone)
        self.core.safety.register_notifier(self._notify_safety_confirmation)

        @router.message(Command("start"))
        async def cmd_start(message: Message) -> None:
            uid = message.from_user.id if message.from_user else None
            if self._allowed_user_id is None:
                await message.answer(
                    f"Сэр, ваш Telegram ID: `{uid}`.\n"
                    f"Укажите `TELEGRAM_USER_ID={uid}` в файле `.env` и перезапустите Джарвиса "
                    f"для безопасного доступа к ПК.",
                    parse_mode="Markdown",
                )
                return
            if not self._is_authorized(uid):
                await message.answer("Доступ запрещён.")
                return
            self._last_chat_id = message.chat.id
            await message.answer(
                "Д.Ж.А.Р.В.И.С. на связи, сэр.\n"
                "Отправьте текст или голосовое сообщение — выполню на ПК.\n"
                "Команды: /status, /screenshot, /memory"
            )

        @router.message(Command("status"))
        async def cmd_status(message: Message) -> None:
            if not self._is_authorized(message.from_user.id if message.from_user else None):
                return
            self._last_chat_id = message.chat.id
            await self._process_text_message(message, "статус системы")

        @router.message(Command("screenshot"))
        async def cmd_screenshot(message: Message) -> None:
            if not self._is_authorized(message.from_user.id if message.from_user else None):
                return
            self._last_chat_id = message.chat.id
            await self._process_text_message(message, "сделай скриншот")

        @router.message(Command("memory"))
        async def cmd_memory(message: Message) -> None:
            if not self._is_authorized(message.from_user.id if message.from_user else None):
                return
            self._last_chat_id = message.chat.id
            notes = await self.core.memory.list_notes(limit=8)
            if not notes:
                await message.answer("Заметок пока нет, сэр.")
                return
            lines = [f"• #{n['id']} {n['title']}: {n['content']}" for n in notes]
            await message.answer("Последние заметки:\n" + "\n".join(lines))

        @router.callback_query(F.data.startswith("safety:"))
        async def cb_safety(callback: CallbackQuery) -> None:
            if not self._is_authorized(callback.from_user.id if callback.from_user else None):
                await callback.answer("Нет доступа", show_alert=True)
                return
            _, action, confirm_id = (callback.data or "").split(":", 2)
            approved = action == "approve"
            resolved = self.core.safety.resolve(confirm_id, approved, by="telegram_button")
            if resolved:
                status_text = "✅ Подтверждено, выполняю, сэр." if approved else "❌ Действие отменено, сэр."
                await callback.answer(status_text)
                if callback.message:
                    await callback.message.edit_text(
                        f"{callback.message.text}\n\n{status_text}", reply_markup=None
                    )
            else:
                await callback.answer("Запрос уже завершён или истёк.", show_alert=True)

        @router.message(F.voice)
        async def handle_voice(message: Message) -> None:
            if not self._is_authorized(message.from_user.id if message.from_user else None):
                return
            self._last_chat_id = message.chat.id
            if self.bot is None or message.voice is None:
                return

            if self.settings.telegram.send_typing_action:
                await self.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

            tmp_dir = self.settings.resolve_path("data/tmp")
            tmp_dir.mkdir(parents=True, exist_ok=True)
            ogg_path = tmp_dir / f"tg_voice_{int(time.time() * 1000)}.ogg"
            try:
                file_obj = await self.bot.get_file(message.voice.file_id)
                if file_obj.file_path:
                    await self.bot.download_file(file_obj.file_path, destination=ogg_path)
                if self.stt is None:
                    await message.answer("Модуль STT не инициализирован, сэр.")
                    return

                text, stt_ms = await self.stt.transcribe_file(ogg_path)
                if not text:
                    await message.answer("Не удалось распознать речь, сэр.")
                    return
                log.info("Telegram voice transcribed in %.1fms: %s", stt_ms, text)
                await self._process_text_message(
                    message,
                    text,
                    stt_ms=stt_ms,
                    reply_voice=self.settings.telegram.reply_with_voice_to_voice,
                )
            finally:
                ogg_path.unlink(missing_ok=True)

        @router.message(F.text)
        async def handle_text(message: Message) -> None:
            if not self._is_authorized(message.from_user.id if message.from_user else None):
                if self._allowed_user_id is None and message.from_user:
                    await message.answer(
                        f"Укажите TELEGRAM_USER_ID={message.from_user.id} в .env для активации доступа."
                    )
                return
            self._last_chat_id = message.chat.id
            if message.text:
                await self._process_text_message(message, message.text)

        self.dp.include_router(router)
        self._task = asyncio.create_task(self._poll_forever(), name="telegram_bridge")
        log.info(
            "Telegram bridge started (allowed user_id=%s)",
            self._allowed_user_id if self._allowed_user_id else "NOT SET — pairing mode",
        )

    async def _poll_forever(self) -> None:
        if self.dp is None or self.bot is None:
            return
        try:
            await self.dp.start_polling(self.bot, handle_signals=False)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.error("Telegram polling stopped with error: %s", exc)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self.bot:
            await self.bot.session.close()

    async def _process_text_message(
        self,
        message: Message,
        text: str,
        *,
        stt_ms: float | None = None,
        reply_voice: bool = False,
    ) -> None:
        if self.bot and self.settings.telegram.send_typing_action:
            await self.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

        response = await self.core.handle_input(
            text,
            source="telegram",
            channel="text",
            stt_ms=stt_ms,
        )

        if response.text:
            await message.answer(response.text)

        # Send any generated screenshots or requested PC files back to phone
        for path in response.attachments:
            if not path.exists():
                continue
            inp = FSInputFile(str(path))
            if path.suffix.lower() in IMAGE_EXTS:
                await message.answer_photo(photo=inp, caption=path.name)
            else:
                await message.answer_document(document=inp, caption=path.name)

        # Optional voice reply to voice messages
        if reply_voice and response.text and self.tts is not None:
            tmp_dir = self.settings.resolve_path("data/tmp")
            tmp_dir.mkdir(parents=True, exist_ok=True)
            audio_out = tmp_dir / f"tg_reply_{int(time.time() * 1000)}.mp3"
            try:
                saved = await self.tts.synthesize_to_file(response.text, audio_out)
                if saved and saved.exists():
                    await message.answer_audio(audio=FSInputFile(str(saved)), title="J.A.R.V.I.S.")
            except Exception as exc:
                log.warning("Failed to synthesize Telegram voice reply: %s", exc)
            finally:
                audio_out.unlink(missing_ok=True)

    async def _notify_safety_confirmation(self, item: PendingConfirmation) -> None:
        if self.bot is None or self._last_chat_id is None:
            return
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Подтвердить",
                        callback_data=f"safety:approve:{item.confirm_id}",
                    ),
                    InlineKeyboardButton(
                        text="❌ Отмена",
                        callback_data=f"safety:deny:{item.confirm_id}",
                    ),
                ]
            ]
        )
        await self.bot.send_message(
            chat_id=self._last_chat_id,
            text=(
                f"⚠️ *Требуется подтверждение, сэр*\n"
                f"Действие: `{item.action}`\n"
                f"Детали: `{item.details}`\n"
                f"Источник: `{item.source}`"
            ),
            parse_mode="Markdown",
            reply_markup=kb,
        )
