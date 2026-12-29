import asyncio
import logging
from typing import Optional

import gspread_asyncio
from google.oauth2.service_account import Credentials
from config import GOOGLE_SHEETS_CREDENTIALS_FILE, GOOGLE_SHEETS_SPREADSHEET_ID

logger = logging.getLogger(__name__)


class GoogleSheetsClient:
    def __init__(self, spreadsheet_id: Optional[str] = None):
        self.agcm = gspread_asyncio.AsyncioGspreadClientManager(self.get_creds)
        self.spreadsheet_id = spreadsheet_id or GOOGLE_SHEETS_SPREADSHEET_ID

    def get_creds(self):
        return Credentials.from_service_account_file(
            GOOGLE_SHEETS_CREDENTIALS_FILE,
            scopes=["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
        )

    async def get_students(self):
        """Возвращает список студентов, у которых есть username (для отметки)."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        rows = await worksheet.get_all_values()

        students = []
        # Пропускаем заголовок (первая строка)
        for row in rows[1:]:
            # Проверяем, что в строке есть данные и есть username в колонке C (индекс 2)
            if len(row) >= 3 and row[2].strip():
                students.append({
                    "name": row[0].strip() if len(row) > 0 else "",
                    "group": row[1].strip() if len(row) > 1 else "",
                    "username": row[2].strip().lstrip('@').lower()
                })
        return students

    async def get_identity_column(self):
        """Возвращает [(номер_строки, значение), ...] для непустых ячеек колонки C."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        rows = await worksheet.get_all_values()

        result = []
        for row_number, row in enumerate(rows[1:], start=2):
            if not row or not row[0].strip():
                continue
            value = row[2].strip() if len(row) > 2 else ""
            if value:
                result.append((row_number, value))
        return result

    async def update_identity_cells(self, updates):
        """updates: {номер_строки: новое_значение}; пишет значения в колонку C."""
        if not updates:
            return
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        batch = [
            {"range": f"C{row_number}", "values": [[str(value)]]}
            for row_number, value in updates.items()
        ]
        await worksheet.batch_update(batch)

    async def get_lesson_titles(self):
        """Непустые заголовки занятий начиная с колонки D."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        rows = await worksheet.get_all_values()
        if not rows:
            return []
        return [title.strip() for title in rows[0][3:] if title.strip()]

    async def get_all_students_count(self):
        """Возвращает общее количество студентов в таблице (включая тех, у кого нет username)."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        rows = await worksheet.get_all_values()
        return len(rows) - 1  # минус заголовок

    async def get_next_unfilled_lesson_title(self) -> Optional[str]:
        """Первое занятие (начиная с колонки D), в котором ещё нет ни одной отметки."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        rows = await worksheet.get_all_values()
        if not rows:
            return None

        header = rows[0]
        data_rows = [row for row in rows[1:] if row and row[0].strip()]

        for col_index in range(3, len(header)):
            title = header[col_index].strip()
            if not title:
                continue
            filled = any(
                col_index < len(row) and row[col_index].strip() for row in data_rows
            )
            if not filled:
                return title
        return None

    async def get_next_lesson_title(self):
        """Определяет следующее занятие на основе заголовков в первой строке (начиная с колонки D)."""
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        header = await worksheet.row_values(1)

        # Заголовки занятий начинаются с колонки D (индекс 3)
        lesson_titles = header[3:]
        max_num = 0

        for title in lesson_titles:
            title = title.strip()
            if title and title.endswith(" занятие"):
                try:
                    num = int(title.split()[0])
                    if num > max_num:
                        max_num = num
                except (ValueError, IndexError):
                    pass

        next_num = max_num + 1
        return f"{next_num} занятие"

    async def update_attendance(self, lesson_title, username_status):
        """
        lesson_title: название занятия (например, "4 занятие")
        username_status: dict {username: '+' or '-'} - только для студентов с username
        """
        agc = await self.agcm.authorize()
        ss = await agc.open_by_key(self.spreadsheet_id)
        worksheet = await ss.get_worksheet(0)
        all_rows = await worksheet.get_all_values()

        if not all_rows:
            logger.warning("Таблица пуста")
            return 0

        header = all_rows[0]

        # Ищем столбец с нужным названием занятия (начиная с колонки D)
        col_index = None
        for i, title in enumerate(header[3:], start=4):
            if title.strip() == lesson_title:
                col_index = i
                break

        if col_index is None:
            # Если такого занятия нет, добавляем новый столбец справа
            col_index = len(header) + 1
            col_letter = self._get_column_letter(col_index)
            await worksheet.update(f"{col_letter}1", lesson_title)
            logger.info("Создан новый столбец %s с названием '%s'", col_letter, lesson_title)
        else:
            col_letter = self._get_column_letter(col_index)
            logger.info("Найден существующий столбец %s с названием '%s'", col_letter, lesson_title)

        # Формируем обновления для **ВСЕХ** строк
        updates = []
        students_without_username = 0
        students_with_username = 0

        for row_idx, row in enumerate(all_rows[1:], start=2):
            # Проверяем, есть ли данные в строке (хотя бы ФИО)
            if len(row) < 1 or not row[0].strip():
                continue  # пустая строка - пропускаем

            # Определяем статус
            status = '-'

            # Если есть username, проверяем, отмечался ли он
            if len(row) >= 3 and row[2].strip():
                username = row[2].strip().lstrip('@').lower()
                if username in username_status:
                    status = username_status[username]
                students_with_username += 1
            else:
                # У студентов без username всегда минус
                status = '-'
                students_without_username += 1

            cell_range = f"{col_letter}{row_idx}"
            updates.append({
                'range': cell_range,
                'values': [[status]]
            })

        if updates:
            logger.info("Отправляем %d обновлений в Google Sheets", len(updates))
            logger.info("  - Студентов с ID: %d", students_with_username)
            logger.info("  - Студентов без ID: %d", students_without_username)

            try:
                await worksheet.batch_update(updates)
                logger.info("Успешно обновлено %d ячеек", len(updates))
            except Exception as e:
                logger.warning("Ошибка при batch_update: %s", e)
                # Пробуем обновить по одной ячейке
                logger.info("Пробуем обновить по одной ячейке...")
                success_count = 0
                for update in updates:
                    try:
                        await worksheet.update(update['range'], update['values'])
                        success_count += 1
                        await asyncio.sleep(0.1)
                    except Exception as cell_error:
                        logger.error("Ошибка при обновлении %s: %s", update['range'], cell_error)
                logger.info("Обновлено %d из %d ячеек", success_count, len(updates))
        else:
            logger.info("Нет данных для обновления")

        return students_without_username

    def _get_column_letter(self, col_index):
        letters = ""
        while col_index > 0:
            col_index -= 1
            letters = chr(col_index % 26 + 65) + letters
            col_index //= 26
        return letters