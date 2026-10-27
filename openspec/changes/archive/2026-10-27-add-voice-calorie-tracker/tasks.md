# Tasks

## 1. Каркас

- [x] 1.1 pyproject.toml, .env.example, .gitignore, виртуальное окружение с зависимостями
- [x] 1.2 core: config.py, db.py (схема users/entries/ingest_log/alerts_sent, WAL, rulower)

## 2. Распознавание и разбор

- [x] 2.1 Перенести app/asr из my_finace
- [x] 2.2 parser: deepseek.py, images.py, prompts.py (текст, фото, вопросы), service.py (FoodDraft, журнал ввода)

## 3. Домен

- [x] 3.1 nutrition/targets.py: Миффлин — Сан-Жеор, активность, цель, БЖУ, ручная норма
- [x] 3.2 diary: models.py, repository.py (UserRepo, EntryRepo с правкой, пересчётом и переносом дня, недавние блюда)
- [x] 3.3 nutrition/service.py: DayStatus, вердикт, can_eat, ряды по дням
- [x] 3.4 diary/capture.py: сохранить, подтвердить, отменить; выбор даты и приёма пищи
- [x] 3.5 alerts: превышение нормы раз в день, дайджест

## 4. Интерфейсы

- [x] 4.1 api: auth.py, schemas.py, queries.py, main.py (capture/voice|photo|text|confirm|undo, diary, entries, day, report, ask, profile, settings, health)
- [x] 4.2 bot: /start, /today, уведомления, цикл дайджеста; app/main.py; run_local.py
- [x] 4.3 webapp: главный экран с переключателем дня, дневник, аналитика, профиль; PWA

## 4a. Индикатор до цели

- [x] 4a.1 Целевой и стартовый вес в профиле, расчёт прогресса и срока по фактическому питанию (targets.py, nutrition/service.py), миграция схемы, API; тесты
- [x] 4a.2 Индикатор на главном экране, быстрое обновление веса, поле цели в профиле

## 4b. Выгрузка в Excel

- [x] 4b.1 app/export/xlsx.py: три листа (Итоги, По дням, Записи); тесты
- [x] 4b.2 API: GET /api/export.xlsx, POST /api/export/send; Notifier.send_document в боте; тесты
- [x] 4b.3 Кнопка «Выгрузить в Excel» на экране аналитики (Telegram — в чат, браузер — скачивание)

## 4c. Интерфейс на Bootstrap

- [x] 4c.1 Перевести webapp на Bootstrap 5 + Icons, тема из Telegram, цветовая кодировка
- [x] 4c.2 Проверка в браузере: 320 px и 430 px, светлая и тёмная тема, все экраны и сценарии

## 4d. Без медиафайлов на сервере

- [x] 4d.1 Журнал ввода без файлов: убрать сохранение аудио и фото, MEDIA_DIR; тесты на отсутствие файлов

## 5. Проверка и поставка

- [x] 5.1 Тесты: targets, repository, capture, parser, api, alerts, auth
- [x] 5.2 Проверка интерфейса в браузере через run_local.py
- [x] 5.3 Dockerfile, docker-compose.yml, deploy/, README.md
