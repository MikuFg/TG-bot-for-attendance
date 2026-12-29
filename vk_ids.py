import asyncio
import logging

logger = logging.getLogger(__name__)

_VK_URL_PREFIXES = (
    "https://m.vk.com/",
    "https://m.vk.ru/",
    "https://vk.com/",
    "https://vk.ru/",
    "http://m.vk.com/",
    "http://m.vk.ru/",
    "http://vk.com/",
    "http://vk.ru/",
    "m.vk.com/",
    "m.vk.ru/",
    "vk.com/",
    "vk.ru/",
)


def normalize_vk_reference(value: str) -> str:
    """Приводит «vk.com/nick», «@nick», ссылку или просто nick к короткому имени/ID."""
    value = (value or "").strip()
    if not value:
        return ""

    lower = value.lower()
    for prefix in _VK_URL_PREFIXES:
        if lower.startswith(prefix):
            value = value[len(prefix):]
            break

    value = value.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
    value = value.lstrip("@")
    return value.strip()


def reference_to_numeric_id(reference: str):
    """Если ссылка уже является числовым ID или ссылкой vk.com/id123 — вернуть число."""
    if reference.isdigit():
        return int(reference)
    lower = reference.lower()
    if lower.startswith("id") and lower[2:].isdigit():
        return int(lower[2:])
    return None


async def update_table_vk_ids(api, sheets_client):
    """Заменяет в колонке C никнеймы на числовые VK ID через users.get.

    Возвращает словарь со списками:
      converted  — [(строка, старое_значение, новый_id), ...]
      already    — [(строка, значение), ...] (уже числовые ID)
      not_found  — [(строка, старое_значение), ...]
      errors     — [(строка, старое_значение, текст_ошибки), ...]
    """
    rows = await sheets_client.get_identity_column()
    updates = {}
    converted = []
    already = []
    not_found = []
    errors = []

    for row_number, raw_value in rows:
        reference = normalize_vk_reference(raw_value)
        if not reference:
            continue

        numeric_id = reference_to_numeric_id(reference)
        if numeric_id is not None:
            new_value = str(numeric_id)
            if new_value != str(raw_value).strip():
                updates[row_number] = new_value
                converted.append((row_number, raw_value, new_value))
            else:
                already.append((row_number, raw_value))
            continue

        try:
            users = await api.users.get(user_ids=reference.lower())
        except Exception as e:
            logger.warning("VK users.get(%s) error: %s", reference, e)
            errors.append((row_number, raw_value, str(e)))
            await asyncio.sleep(0.15)
            continue

        if users:
            new_value = str(users[0].id)
            updates[row_number] = new_value
            converted.append((row_number, raw_value, new_value))
        else:
            not_found.append((row_number, raw_value))

        await asyncio.sleep(0.15)

    if updates:
        await sheets_client.update_identity_cells(updates)

    return {
        "converted": converted,
        "already": already,
        "not_found": not_found,
        "errors": errors,
    }
