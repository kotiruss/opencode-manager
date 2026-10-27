# Настройка структуры проекта

СТАТУС: НАСТРОЕНО.

## 0. Язык
- [x] **Python**
- [ ] **Node / TypeScript**
- [ ] **C#**
- [ ] **Другой**

## 1. Тип проекта и стек
- [ ] **Python-скрипт** (одноразовый)
- [x] **CLI-утилита** (консольная команда)
- [ ] **Telegram-бот** (aiogram / telebot)
- [ ] **Discord-бот** (discord.py)
- [ ] **Twitch-бот** (twitchio)
- [ ] **Web API (FastAPI)**
- [ ] **Web API (Django/Flask)**
- [ ] **Парсер / Скрейпер** (BeautifulSoup / Playwright)
- [ ] **GUI-приложение** (PyQt / Tkinter)
- [ ] **Игровой проект** (Pygame)

## 2. Хранилище данных и БД
- [ ] **Нет хранилища**
- [ ] **SQLite**
- [ ] **PostgreSQL / MySQL**
- [ ] **MongoDB**
- [x] **JSON / YAML**
- [ ] **Redis**

## 3. Внешние интеграции и API
- [ ] **Telegram API**
- [ ] **Discord API**
- [ ] **Twitch API / WebSockets**
- [ ] **YouTube API**
- [ ] **OpenAI / LLM**
- [ ] **Платежные системы**
- [ ] **Другие внешние API**

## 4. Инструменты и Инфраструктура
(файлы конфигов и PROJECT.md защищены от записи агентом — см. docs/BOOTSTRAP.md, шаг 3)
- [ ] **Docker / Docker Compose**
- [x] **Тесты** (Pytest)
- [x] **Линтеры / Форматтеры** (Ruff, Black)
- [ ] **Pre-commit хуки**
- [ ] **CI/CD** (GitHub Actions)

## 5. Архитектура
- [ ] **MVC**
- [x] **Layered (Слоистая)**
- [ ] **Feature-based (Фичи)**
- [ ] **Flat (Плоская)**

## Итоговое решение агента
(Заполняется агентом после интервью; подробности — в docs/PROJECT.md)
- Финальный стек: Python 3.11 + stdlib; CLI; JSON в `data/state`; запуск `opencode` через `subprocess`.
- Команда запуска: `bin\opm.cmd` (после добавления `bin` в PATH — `opm`).
