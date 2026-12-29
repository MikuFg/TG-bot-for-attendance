import asyncio
import logging

from vkbottle import Callback, GroupEventType, Keyboard, KeyboardButtonColor
from vkbottle.bot import Bot, Message, MessageEvent

from attendance import Session, delete_session, get_session, set_session
from config import VK_ADMIN_IDS, VK_GROUP_ID, VK_PEER_ID, VK_SPREADSHEET_ID
from google_sheets import GoogleSheetsClient
from vk_ids import update_table_vk_ids

logger = logging.getLogger(__name__)
gs_client = GoogleSheetsClient(VK_SPREADSHEET_ID)


def is_admin(user_id: int) -> bool:
    return user_id in VK_ADMIN_IDS


def _is_private_dialog(message: Message) -> bool:
    # В личном диалоге с сообществом peer_id — это id пользователя;
    # у беседы peer_id = 2000000000 + id беседы.
    return message.peer_id < 2000000000


def _mark_keyboard() -> str:
    keyboard = Keyboard(inline=True)
    keyboard.add(
        Callback("✅ Отметиться", payload={"cmd": "mark"}),
        color=KeyboardButtonColor.POSITIVE,
    )
    return keyboard.get_json()


def _extract_sent_message(response):
    """Возвращает (message_id, conversation_message_id) из ответа messages.send.

    При отправке в беседу VK возвращает message_id=0, поэтому для удаления
    и редактирования нужен conversation_message_id (cmid).
    """
    if isinstance(response, list) and response:
        item = response[0]
        if isinstance(item, dict):
            return (
                item.get("message_id") or None,
                item.get("conversation_message_id") or None,
            )
        return (
            getattr(item, "message_id", None) or None,
            getattr(item, "conversation_message_id", None) or None,
        )
    if isinstance(response, int):
        return (response or None), None
    return (
        getattr(response, "message_id", None) or None,
        getattr(response, "conversation_message_id", None) or None,
    )


async def auto_stop_session(peer_id: int, bot: Bot, delay: int):
    await asyncio.sleep(delay)
    session = get_session(peer_id)
    if session and session.active:
        await finalize_session(peer_id, bot)


async def finalize_session(peer_id: int, bot: Bot):
    session = get_session(peer_id)
    if not session:
        return

    async with session.lock:
        if not session.active:
            return
        session.active = False
        marked_ids = session.marked_users.copy()

    # Удаляем сообщение с кнопкой; если не получилось — редактируем текст
    try:
        if session.cmid:
            await bot.api.messages.delete(
                peer_id=peer_id,
                cmids=[session.cmid],
                delete_for_all=True,
            )
        else:
            await bot.api.messages.delete(
                peer_id=peer_id,
                message_ids=[session.message_id],
                delete_for_all=True,
            )
        logger.info("Сообщение с кнопкой удалено из беседы %s", peer_id)
    except Exception as e:
        logger.warning("Не удалось удалить сообщение: %s", e)
        try:
            if session.cmid:
                await bot.api.messages.edit(
                    peer_id=peer_id,
                    cmid=session.cmid,
                    message="🔒 Отметка завершена.",
                )
            else:
                await bot.api.messages.edit(
                    peer_id=peer_id,
                    message_id=session.message_id,
                    message="🔒 Отметка завершена.",
                )
        except Exception as e2:
            logger.warning("Не удалось отредактировать сообщение: %s", e2)

    try:
        total_students = await gs_client.get_all_students_count()
    except Exception as e:
        logger.error("Не удалось получить общее количество студентов: %s", e)
        total_students = 0

    try:
        students_with_id = await gs_client.get_students()
    except Exception as e:
        logger.error("Не удалось получить список студентов: %s", e)
        await bot.api.messages.send(
            peer_id=session.admin_chat_id,
            message="❌ Ошибка при получении списка студентов из таблицы.",
            random_id=0,
        )
        delete_session(peer_id)
        return

    id_status = {}
    for student in students_with_id:
        student_id = student["username"]
        id_status[student_id] = "+" if student_id in marked_ids else "-"

    try:
        students_without_id = await gs_client.update_attendance(
            session.lesson_title, id_status
        )
        present = len(marked_ids)
        total_with_id = len(students_with_id)

        await bot.api.messages.send(
            peer_id=session.admin_chat_id,
            message=(
                "📊 Итоги отметки\n"
                f"Занятие: {session.lesson_title}\n"
                f"Присутствовало: {present}\n"
                f"Всего студентов (с VK ID): {total_with_id}\n"
                f"Студентов без VK ID: {students_without_id} (автоматически отсутствуют)\n"
                f"Всего в таблице: {total_students}"
            ),
            random_id=0,
        )
    except Exception as e:
        logger.error("Не удалось обновить таблицу: %s", e)
        await bot.api.messages.send(
            peer_id=session.admin_chat_id,
            message="❌ Ошибка при обновлении таблицы.",
            random_id=0,
        )
    finally:
        delete_session(peer_id)


def create_vk_bot(token: str) -> Bot:
    bot = Bot(token=token)

    @bot.on.message()
    async def handle_message(message: Message):
        text = (message.text or "").strip()
        if not text:
            return

        if not _is_private_dialog(message):
            logger.info(
                "Сообщение в беседе peer_id=%s от user_id=%s: %s",
                message.peer_id,
                message.from_id,
                text[:80],
            )
            return

        parts = text.split()
        command = parts[0].lower()

        if command == "/start":
            await message.answer(
                "👋 Привет! Я бот для отметки посещаемости.\n\n"
                "Команды (в личных сообщениях сообществу):\n"
                "/start_session [название] [минут] — начать отметку\n"
                "/stop_session — завершить досрочно\n"
                "/status — количество отметившихся\n"
                "/update_id — заменить никнеймы в колонке VK ID на числовые ID\n"
                "/id — показать ваш VK ID"
            )
            return

        if command == "/id":
            await message.answer(
                f"Ваш VK ID: {message.from_id}\n"
                f"peer_id этого диалога: {message.peer_id}"
            )
            return

        if command not in ("/start_session", "/stop_session", "/status", "/update_id"):
            await message.answer(
                "Неизвестная команда. Список команд: /start.\n"
                f"Ваш VK ID: {message.from_id}"
            )
            return

        if not is_admin(message.from_id):
            await message.answer("⛔ У вас нет прав администратора.")
            return

        if command == "/update_id":
            session = get_session(VK_PEER_ID) if VK_PEER_ID else None
            if session and session.active:
                await message.answer(
                    "⚠️ Сейчас идёт активная сессия отметки. "
                    "Завершите её перед обновлением VK ID."
                )
                return

            await message.answer("🔄 Обновляю VK ID в таблице…")
            try:
                result = await update_table_vk_ids(bot.api, gs_client)
            except Exception as e:
                logger.exception("Ошибка при обновлении VK ID")
                await message.answer(f"❌ Не удалось обновить VK ID: {e}")
                return

            lines = [
                "✅ Обновление VK ID завершено",
                f"Конвертировано: {len(result['converted'])}",
                f"Уже были VK ID: {len(result['already'])}",
                f"Не найдено: {len(result['not_found'])}",
                f"Ошибок: {len(result['errors'])}",
            ]
            if result["converted"]:
                pairs = ", ".join(
                    f"{old} → {new}" for _, old, new in result["converted"][:10]
                )
                lines.append(f"Примеры: {pairs}")
            if result["not_found"]:
                missing = ", ".join(
                    f"стр. {row}: {old}" for row, old in result["not_found"][:10]
                )
                lines.append(f"Не найдены: {missing}")
            if result["errors"]:
                faulty = ", ".join(
                    f"стр. {row}: {old}" for row, old, _ in result["errors"][:10]
                )
                lines.append(f"Ошибки API: {faulty}")
            await message.answer("\n".join(lines))
            return

        if VK_PEER_ID == 0:
            await message.answer("❌ Ошибка: не указан VK_PEER_ID в конфигурации.")
            return

        if command == "/status":
            session = get_session(VK_PEER_ID)
            if not session or not session.active:
                await message.answer("⚠️ В беседе нет активной сессии.")
                return
            async with session.lock:
                count = len(session.marked_users)
            await message.answer(f"👥 В беседе отметилось: {count} человек.")
            return

        if command == "/stop_session":
            session = get_session(VK_PEER_ID)
            if not session or not session.active:
                await message.answer("⚠️ В беседе нет активной сессии.")
                return
            await finalize_session(VK_PEER_ID, bot)
            return

        # /start_session
        session = get_session(VK_PEER_ID)
        if session and session.active:
            await message.answer("⚠️ В беседе уже активна сессия отметки.")
            return

        rest = parts[1:]
        timeout_minutes = None
        if len(rest) >= 2 and rest[-1].isdigit():
            timeout_minutes = int(rest[-1])
            rest = rest[:-1]
        lesson_title = " ".join(rest).strip() or None

        if lesson_title is None:
            try:
                lesson_title = await gs_client.get_next_unfilled_lesson_title()
            except Exception as e:
                logger.error("Не удалось определить следующее занятие: %s", e)
                await message.answer(
                    "❌ Ошибка при определении следующего занятия. "
                    "Укажите название вручную."
                )
                return
            if not lesson_title:
                await message.answer(
                    "❌ В таблице нет свободных занятий. Укажите название вручную."
                )
                return
            await message.answer(f"🆕 Автоматически определено занятие: {lesson_title}")

        try:
            students = await gs_client.get_students()
        except Exception as e:
            logger.error("Не удалось загрузить студентов: %s", e)
            await message.answer("❌ Не удалось загрузить список студентов из таблицы.")
            return

        students_set = {s["username"] for s in students if s["username"]}
        if not students_set:
            await message.answer("❌ В таблице нет студентов с заполненным VK ID.")
            return

        if any(not student_id.isdigit() for student_id in students_set):
            await message.answer(
                "⚠️ В колонке VK ID есть никнеймы вместо числовых ID. "
                "Выполните /update_id и повторите запуск."
            )
            return

        try:
            response = await bot.api.messages.send(
                peer_ids=[VK_PEER_ID],
                group_id=VK_GROUP_ID,
                message=(
                    f"📢 Отметка на занятие {lesson_title} началась!\n"
                    "Нажмите кнопку, чтобы подтвердить присутствие."
                ),
                keyboard=_mark_keyboard(),
                random_id=0,
            )
        except Exception as e:
            logger.error("Не удалось отправить сообщение в беседу: %s", e)
            await message.answer(
                "❌ Ошибка при отправке сообщения в беседу. "
                "Проверьте, что сообщество добавлено в беседу."
            )
            return

        message_id, cmid = _extract_sent_message(response)
        new_session = Session(
            group_chat_id=VK_PEER_ID,
            message_id=message_id,
            lesson_title=lesson_title,
            admin_chat_id=message.peer_id,
            cmid=cmid,
        )
        new_session.students_set = students_set
        set_session(VK_PEER_ID, new_session)

        answer = f"✅ Сессия для занятия {lesson_title} запущена в беседе."
        if timeout_minutes:
            answer += f" Отметка продлится {timeout_minutes} мин."
            asyncio.create_task(auto_stop_session(VK_PEER_ID, bot, timeout_minutes * 60))
        else:
            answer += " Остановите вручную командой /stop_session."
        await message.answer(answer)

    @bot.on.raw_event(GroupEventType.MESSAGE_EVENT, dataclass=MessageEvent)
    async def handle_message_event(event: MessageEvent):
        payload = event.payload if isinstance(event.payload, dict) else {}
        if payload.get("cmd") != "mark":
            await event.send_empty_answer()
            return

        session = get_session(event.peer_id)
        if not session or not session.active:
            await event.show_snackbar("❌ Отметка не активна.")
            return

        user_id = str(event.user_id)

        if session.students_set is None:
            await event.show_snackbar("❌ Список студентов ещё не загружен.")
            return

        if user_id not in session.students_set:
            await event.show_snackbar("❌ Вы не найдены в списке студентов.")
            return

        async with session.lock:
            already_marked = user_id in session.marked_users
            if not already_marked:
                session.marked_users.add(user_id)

        if already_marked:
            await event.show_snackbar("✅ Вы уже отмечены.")
        else:
            await event.show_snackbar("✅ Вы отмечены!")

    return bot
