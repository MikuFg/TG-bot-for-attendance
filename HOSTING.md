# Хостинг бота (Telegram + VK)

## Что нужно на хостинге

- **Python 3.10+** (проверено на 3.13). `vkbottle` 4.11 не работает на 3.9.
- Только **исходящий интернет**: Telegram polling и VK Long Poll не требуют домена, вебхука, SSL и входящих портов.
- Файлы проекта + `credentials.json` + `.env` в корне проекта.
- Установка зависимостей: `pip install -r requirements.txt`.
- Запуск: `python main.py` — стартуют те боты, для которых задан токен (`BOT_TOKEN` и/или `VK_TOKEN`).

## Файлы с секретами

- `credentials.json` — ключ сервисного аккаунта Google. Доступ «Редактор» к таблицам Telegram и VK уже выдан (e-mail сервисного аккаунта виден в поле `client_email`).
- `.env` — токены и ID.

Оба файла перечислены в `.gitignore` и в репозиторий не попадают. Не пересылайте их третьим лицам и не прикрепляйте к публичным сообщениям. Если токен/ключ засветился — перевыпустите: в VK удалите старый ключ и создайте новый с правами **«Управление сообществом»** + **«Сообщения сообщества»**, в Telegram перевыпустите токен у BotFather, затем обновите `.env` и перезапустите бота.

## Переменные `.env`

| Переменная | Назначение |
|---|---|
| `BOT_TOKEN` | Токен Telegram-бота (оставьте пустым, если нужен только VK-бот) |
| `GOOGLE_SHEETS_CREDENTIALS_FILE` | Путь к `credentials.json` (обычно `credentials.json`) |
| `GOOGLE_SHEETS_SPREADSHEET_ID` | ID Telegram-таблицы |
| `GROUP_CHAT_ID` | ID Telegram-группы для кнопки |
| `ADMIN_IDS` | Telegram ID администраторов через запятую |
| `VK_TOKEN` | Ключ сообщества VK |
| `VK_GROUP_ID` | ID сообщества VK |
| `VK_PEER_ID` | `peer_id` беседы VK (`2000000000 + id беседы`) |
| `VK_ADMIN_IDS` | VK ID администраторов через запятую |
| `VK_SPREADSHEET_ID` | ID отдельной таблицы для VK |

Текущие значения (без секретов):

- `VK_GROUP_ID=244663293`
- `VK_PEER_ID=2000000001` — тестовая беседа «тест»
- `VK_ADMIN_IDS=323426926`
- `VK_SPREADSHEET_ID=1BBKF2AMu-QLJQB_Bo_qMWtFDcosPBfN_7jD5e0Mk4-A`

Для боевой беседы `2000000143` нужно добавить в неё сообщество (и назначить администратором), написать в ней любое сообщение и поменять `VK_PEER_ID=2000000143`.

## Настройки сообщества VK

1. **Управление → Сообщения**: включить «Сообщения сообщества», «Возможности ботов», «Разрешать добавлять сообщество в беседы».
2. **Работа с API → Ключи доступа**: ключ с правами **«Управление сообществом»** (`manage`) и **«Сообщения сообщества»** (`messages`). Без `manage` не работает Long Poll.
3. **Работа с API → Long Poll API**: включить и отметить события `message_new` и `message_event`.
4. Добавить сообщество в нужную беседу. Желательно сделать его администратором беседы (нужно для удаления сообщения с кнопкой) и включить «Доступ ко всей переписке».
5. Администратор должен написать сообществу в личные сообщения (например, `/start`) — VK не даёт сообществу писать пользователю первым.

## Таблицы Google

- Telegram-таблица: A — ФИО, B — Группа, C — `tg username`, D+ — занятия.
- VK-таблица: A — ФИО, B — Группа, C — никнейм VK или числовой `VK ID`, D+ — занятия.

В колонке C можно указывать никнейм в любом виде (`nickname`, `@nickname`, `vk.com/nickname`, `https://vk.com/id123456`) либо уже числовой ID. После заполнения выполните в личке сообществу `/update_id` — бот через VK API заменит никнеймы на числовые VK ID (числовые не трогаются), после чего смена ника студентом не ломает отметки. Если у студента VK нет — ячейка пустая (получит `-`). Дубликаты ID не допускаются. Без аргумента `/start_session` или кнопка «▶️ Начать отметку» показывают список занятий из заголовков таблицы — нужное выбирается кнопкой. Название можно указать и явно: `/start_session 4.1` или `/start_session Выездное с СМ 15`.

## Деплой

### Bothost.ru / аналогичный хостинг из репозитория

1. Подключите GitHub-репозиторий (ветка `main`).
2. Язык/версия: Python 3.10+ (лучше 3.13).
3. Команда установки: `pip install -r requirements.txt`.
4. Команда запуска: `python main.py`.
5. Добавьте переменные из `.env` в панели управления.
6. Загрузите `credentials.json` через раздел «Файлы» в корень проекта.
7. Разверните проект и проверьте лог: должно появиться `Starting BotPolling` (VK) и/или старт aiogram.

### VPS / Linux

```bash
cd /opt/attendance-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
# положить .env и credentials.json в корень
python main.py
```

Пример systemd-юнита (`/etc/systemd/system/attendance-bot.service`):

```ini
[Unit]
Description=Attendance bot (Telegram + VK)
After=network-online.target

[Service]
WorkingDirectory=/opt/attendance-bot
ExecStart=/opt/attendance-bot/venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now attendance-bot
sudo journalctl -u attendance-bot -f
```

## Проверка после запуска

- VK: `/start` или `/menu` в личку сообществу, при никнеймах в таблице — `/update_id`; затем «▶️ Начать отметку» → выбрать занятие кнопкой (или `/start_session 1`), кнопка в беседе, `/stop_session`; в таблице в колонке занятия должен появиться `+`.
- Telegram: `/start` боту, `/start_session`, кнопка в группе, `/stop_session`.
- В логе при старте: `Запуск: telegram=..., vk=...`.

## Частые проблемы

- **VK: 927 «Chat does not exist»** — сообщество не добавлено в беседу или указан `VK_PEER_ID` другой беседы.
- **VK: «It cannot be called with current scopes»** — в ключе сообщества нет права `manage` («Управление сообществом»).
- **VK: сообщение с кнопкой не удаляется** — сообщество не администратор беседы; бот отредактирует текст на «🔒 Отметка завершена.»
- **Google: `charmap codec can't encode`** — это была ошибка вывода в консоль Windows, уже исправлена (логи вместо `print`); на хостинге с UTF-8 её быть не должно.
- **VK: «В колонке VK ID есть никнеймы вместо числовых ID»** — выполните `/update_id` в личке сообществу; команда сама заменит никнеймы на ID через VK API.
