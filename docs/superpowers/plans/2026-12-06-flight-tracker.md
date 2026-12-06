# Flight Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. В этой среде доступный аналог второго навыка — `executing-plans`; наличие первого необходимо проверить перед выбором исполнения.

**Goal:** Создать бесплатный персональный трекер авиабилетов из OVB и BAX с историей в SQLite, управлением через CSV и исходящими уведомлениями Telegram.

**Architecture:** Один Python-процесс выполняет сбор, нормализацию, сохранение, анализ и уведомления. GitHub Actions запускает его ежечасно и сохраняет закрытую SQLite в публичном репозитории. Два режима используют общий клиент и историю, но ошибки и результаты учитываются независимо по каждому запросу.

**Tech Stack:** Python 3.12 как исходный выбор реализации, requests, PyYAML, стандартные sqlite3 / dataclasses / decimal / zoneinfo; pytest и подменённый HTTP для тестов; GitHub Actions Linux runner. Точные версии зависимостей закрепить при реализации после этапа 0.

**Spec:** [flight-tracker-spec.md](../../../flight-tracker-spec.md), версия 1.0. На момент планирования в репозитории есть только README; кода приложения нет.

## Global Constraints

- Аэропорты вылета: OVB (Новосибирск), BAX (Барнаул).
- Целевая стоимость эксплуатации — 0 ₽ в месяц при соблюдении бесплатных лимитов и условий поставщиков.
- Весь код, конфигурация и состояние системы находятся в одном публичном GitHub-репозитории.
- Не использовать Supabase, Cloudflare, внешние БД, постоянно работающие серверы, Docker, ИИ, веб-интерфейс и интерактивного Telegram-бота.
- Telegram используется только для исходящих уведомлений.
- Горящие: `[сегодня, сегодня + 30 дней)` по `Asia/Novosibirsk`; дата возвращения может выходить за окно.
- Начальные настройки: скидка 30%, повтор при снижении 5%, история сравнения 90 дней, минимум 10 наблюдений на 7 различных днях, хранение истории 180 дней, сводка после 09:00.
- При одном дневном минимуме на группу 10 наблюдений фактически требуют 10 дней. Текущий день исключён из исторического сравнения.
- Секреты: `AVIASALES_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`; только окружение / GitHub Secrets. Не хранить их, chat ID или чувствительные URL в публичных артефактах.
- Не начинать основную разработку до получения результатов тестирования Aviasales Data API и согласования решения о его пригодности.

## Review Focus

1. Переход месяца/года и UTC-даты около местной полуночи: не терять последний допустимый день и не включать день +30; тесты задач 2 и 4.
2. Неизвестные пересадки, возвратная дата и изменённая схема API: не выдавать неизвестное за прямой рейс и не строить ложную скидку; тесты задач 3 и 5.
3. Пересечение режимов, повтор CSV-строк и разные ограничения одного маршрута: одно предложение не дублирует историю/уведомление, фильтры строк сохраняются; тесты задач 4 и 6.
4. Сбой источника, пустая успешная выдача и частичный результат пагинации: различимые статусы, отсутствие цены не равно нулю; тесты задач 3, 4 и 7.
5. Telegram принял сообщение, но Git push не удался: явная ошибка запуска и описанный риск повтора без принудительного перезаписывания ветки; тесты задач 6 и 8.

## Порядок работ и точки решения

Это единый небольшой продукт, поэтому достаточно одного плана с самостоятельными проверяемыми задачами. Этап 0 — отдельный результат, пригодный для решения об остановке проекта.

| Этап ТЗ | Задачи | Результат и условие перехода |
|---|---|---|
| 0. Проверка API | 1 | Отчёт и явное согласование GO либо GO WITH LIMITATIONS |
| 1. Сбор данных | 2–4 | Локальный сбор обоих режимов, история и статусы ошибок |
| 2. Аналитика и Telegram | 5–7 | Корректные сигналы, повторы и ежедневная сводка |
| 3. Автоматизация | 8 | Ручной и плановый запуск с сохранением состояния |
| 4. Приёмка | 9 | Проверенные сценарии и инструкция эксплуатации |

Зависимости: `1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9`. После задачи 1 пересмотреть задачи 2–9 по фактическим возможностям источника. До этого их интерфейсы — проектные решения, а не утверждение о полях API. Реальные endpoint, параметры, семантика пересадок и доступные горизонты определяются только отчётом.

Пользовательские действия: получить токен Travelpayouts для этапа 0; согласовать отчёт; перед запуском выбрать реальные направления, создать Telegram-бота через BotFather, начать с ним диалог и настроить Secrets. Секреты не пересылать в текстовых отчётах.

## Карта файлов и общие контракты

| Файл | Ответственность |
|---|---|
| `scripts/test_api.py` | Ограниченный диагностический прогон API, без Telegram и рабочей БД |
| `docs/api-test-report.md` | Доказательства пригодности, ограничения и принятое решение |
| `src/models.py` | Небольшие общие dataclass/enum, без HTTP и SQLite |
| `src/config.py` | YAML, построчная проверка CSV и разворачивание ALL |
| `src/aviasales.py` | Запросы, страницы, нормализация и безопасные ошибки источника |
| `src/database.py` | Схема, транзакции, история, состояние отправок и запусков |
| `src/collector.py` | План запросов обоих режимов, фильтрация и объединение |
| `src/detector.py` | Сопоставимые группы, статистика и причины уведомления |
| `src/telegram.py` | Форматирование, доставка и политика повторных отправок |
| `src/summary.py` | Дневные срезы, сравнение и ключ локального дня |
| `main.py` | Один запуск, статусы и завершение процесса |
| `scripts/save_state.py` | Безопасное сохранение изменившейся БД в Git |
| `config.yaml`, `watchlist.csv` | Настройки из ТЗ; демонстрационные строки отключены |
| `.github/workflows/tracker.yml` | Schedule / dispatch, секреты и сохранение состояния |
| `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `README.md` | Зависимости, исключения и эксплуатация |
| `tests/`, `tests/fixtures/` | Синтетические и разрешённые обезличенные данные, тесты без сети |

Начальные общие типы задачи 2:

- `Offer`: `key: str`, `origin/destination: str`, `departure_date: date`, `return_date: date | None`, `trip_type: Literal['one_way','round_trip']`, `price: Decimal`, `currency: str`, `stops/return_stops: int | None`, `airline: str | None`, `booking_url: str | None`, `source: str`, `is_special: bool`, `observed_at: datetime`, `source_updated_at/expires_at: datetime | None`. Все datetime — aware UTC. В SQLite цену хранить целым числом копеек, не float.
- `WatchRule`: стабильный отпечаток нормализованной строки и её `origin`, `destination`, `name`, `max_price: Decimal | None`, `days_ahead: int`, `trip_type`, `max_stops: int | None`; после ALL одна запись на аэропорт.
- `SearchQuery`: `origin`, `destination: str | None`, `trip_type`, `start: date`, `end_exclusive: date`, `kind: Literal['prices','specials']`. Не включать целевую цену: история нужна и выше порога.
- `QueryResult`: запрос, `offers: list[Offer]`, `status: Literal['ok','partial','error']`, `requests_count: int`, `errors: list[str]`. Пустой `ok` отличается от ошибки; ошибки содержат безопасные коды/описания.
- `CollectionResult`: результаты запросов, уникальные предложения, соответствия `rule_id → offer keys`, пригодность данных каждого правила для сводки.
- `Signal`: `offer`, `reasons: set[str]`, `median: Decimal | None`, `discount_percent: Decimal | None`; причины `special`, `discount`, `historical_low`, `target`.

## Задача 1. Проверить API и принять решение — этап 0

**Files:** создать `scripts/test_api.py`, `tests/test_api_probe.py`, `docs/api-test-report.md`, минимальные `requirements.txt`, `requirements-dev.txt`, `.gitignore`.

**Interfaces:** диагностический CLI `python scripts/test_api.py --output <local-report-path>` читает только `AVIASALES_TOKEN`; не пишет рабочую БД. Сырые ответы по умолчанию не сохраняются. Результат для следующих задач — таблица подтверждённых возможностей в отчёте.

- [x] Изучить актуальные официальные документы, указанные в §2 ТЗ: условия бесплатного доступа, квоты, автоматические запросы, хранение/публикация истории и ссылок, атрибуция. В отчёте привести URL, дату проверки и подтверждаемые условия; неоднозначность условий публичного хранения требует разъяснения поставщика.
- [x] Написать тесты `test_missing_token_fails_without_network`, `test_redacts_token_in_http_error`, `test_probe_stops_at_request_budget`: отсутствие токена не делает запрос; подставленный секрет отсутствует в stdout/stderr/отчёте; лимит запросов не превышен. Выполнить `python -m pytest tests/test_api_probe.py -q`, получить ожидаемое падение до реализации.
- [x] Реализовать ограниченный по количеству запросов и времени probe для подтверждённых документацией методов. Перед каждым реальным прогоном показать план количества запросов; лимит не превышает подтверждённую квоту. Повторные запросы учитывать в бюджете. 401/403 не повторять; 429/5xx/сеть проверять подменёнными ответами без намеренной перегрузки.
- [x] Выполнить матрицу §2.2: OVB/BAX отдельно; все назначения, нужные месяцы/страницы, оба типа поездки, тестовые MOW/BKK/HKT/IST, горизонты 30/90/180. Измерить поля, заполненность, уникальность, ограничения выдачи, RUB, свежесть, пересадки и поведение повторного запроса.
- [x] Проверить до 20–30 предложений на сайте или все, если меньше; разделить результаты OVB/BAX, записать время, доступность и разницу цен. Зафиксировать способ ссылок, фактическую семантику round-trip и пересадок. Посчитать запросы в час/сутки для конкретного числа активных CSV-правил с ALL и пагинацией, включая резерв на повторы.
- [x] Заполнить отчёт: методы, очищенные примеры, таблица покрытия аэропорт × режим × тип поездки × горизонт, условия использования, расхождения, бюджет, ограничения и GO / GO WITH LIMITATIONS / NO GO. Непроверенные случаи пометить непроверенными, а не успешными.
- [x] Повторить `python -m pytest tests/test_api_probe.py -q`: PASS. Проверить все публикуемые файлы на токен, chat ID, чувствительные URL и разрешённость публикации ответов. Сделать отдельный коммит `docs: record API feasibility evidence` с явно перечисленными файлами.
- [x] **Остановиться перед задачей 2 и получить согласование отчёта.** Этого прямо требует §2 ТЗ. При недоступности specials отдельно согласовать обычную выдачу с собственным детектором; при слабом BAX зафиксировать ограничение; при запрете публичного хранения или отсутствии бесплатного доступа — NO GO и обсуждение изменения архитектуры. Не реализовывать обходные источники самостоятельно.

## Задача 2. Зафиксировать модели и конфигурацию

**Files:** создать `src/__init__.py`, `src/models.py`, `src/config.py`, `tests/test_config.py`, `tests/test_models.py`, `config.yaml`, `watchlist.csv`; обновить зависимости.

**Interfaces:** `load_config(path: Path) -> AppConfig`; `load_watchlist(path: Path, config: AppConfig, max_horizon_days: int) -> WatchlistResult`, где результат содержит правила и ошибки с номерами строк; `local_today(now: datetime, timezone: str) -> date`. Модели — по общим контрактам выше; лимит горизонта берётся из согласованного отчёта.

- [x] Написать тесты: `test_all_expands_to_ovb_and_bax`, `test_invalid_row_does_not_hide_valid_rows`, `test_blank_optional_fields_are_none`, `test_disabled_examples_do_not_create_rules`, `test_rejects_unsupported_horizon`, `test_local_today_at_utc_boundary`. Утверждения: ALL даёт ровно два правила; неверная строка даёт ошибку с номером; цена/пересадки пусто → None; например 2026-12-31 18:00 UTC → 2027-01-01 локально. Неверный YAML/заголовок CSV завершает запуск явной ошибкой конфигурации.
- [x] Запустить `python -m pytest tests/test_config.py tests/test_models.py -q`, убедиться в падении до реализации.
- [x] Реализовать контракты, значения YAML точно из §5.2 и UTF-8 CSV с заголовком из §5.1; примеры отключить. Для суммы использовать Decimal; enabled только 0/1, положительный days_ahead, допустимые trip_type, неотрицательные пересадки. Полностью одинаковые правила схлопывать; разные пороги и фильтры сохранять раздельно.
- [x] Повторить команду: PASS; закрепить зависимости и коммит `feat: add validated tracker configuration` с файлами этой задачи.

## Задача 3. Реализовать подтверждённый API-клиент

**Files:** создать `src/aviasales.py`, `tests/test_aviasales.py`, разрешённые фикстуры `tests/fixtures/aviasales/`.

**Interfaces:** `AviasalesClient(session: requests.Session, token: str, capabilities: ApiCapabilities)`; `fetch(query: SearchQuery, now: datetime) -> QueryResult`; `normalize_offer(raw: dict, query: SearchQuery, now: datetime) -> Offer | None`. `ApiCapabilities` определить в `src/models.py` строго по отчёту; не делать универсальный адаптер для будущих поставщиков.

- [x] Написать тесты `test_paginates_without_losing_offers`, `test_partial_page_failure_is_not_empty_success`, `test_rejects_nonpositive_price_wrong_currency_and_route`, `test_missing_stops_remain_unknown`, `test_round_trip_requires_confirmed_return_semantics`, `test_retry_after_is_bounded`, `test_auth_error_is_not_retried`, `test_secrets_absent_from_errors`. Проверить неизвестную схему, невалидные даты, истёкшее предложение, неизвестную дату обновления; страницы не обрываются молча при лимите.
- [x] Запустить `python -m pytest tests/test_aviasales.py -q`, получить ожидаемые падения.
- [x] Реализовать только подтверждённые методы/параметры, ограниченную пагинацию, нормализацию и проверку схемы. Предлагаемые технические значения: connect/read timeout 5/20 секунд, не более 3 попыток всего, экспоненциальная задержка с jitter; Retry-After учитывать в пределах общего бюджета запуска, иначе вернуть ошибку. Не писать полный URL/исключение requests с токеном в лог.
- [x] Создать стабильный ключ с namespace источника: ID API, только если его уникальность/стабильность подтверждены; иначе hash маршрута, дат, типа и стабильных характеристик. Цена, observed_at и tracking-параметры ссылки не входят в ключ. Объединение specials/prices не должно терять признак special.
- [x] Повторить тесты: PASS; коммит `feat: add verified Aviasales adapter`.

## Задача 4. Собрать оба режима и сохранять историю локально

**Files:** создать `src/database.py`, `src/collector.py`, `main.py`, `tests/test_database.py`, `tests/test_collector.py`, `tests/test_main.py`; обновить `.gitignore`.

**Interfaces:** `build_queries(config: AppConfig, rules: list[WatchRule], today: date) -> list[SearchQuery]`; `collect(client: AviasalesClient, queries: list[SearchQuery], rules: list[WatchRule], now: datetime) -> CollectionResult`; `Database(path: Path)` с `save_collection(run_id: str, result: CollectionResult) -> None`, `finish_run(run_id: str, status: str, finished_at: datetime) -> None`, `prune(now: datetime) -> None`, `close() -> None`; `run_once(now: datetime, dry_run: bool) -> int` в `main.py`.

- [x] Написать тесты `test_hot_window_crosses_year_and_excludes_day_30`, `test_return_may_be_outside_hot_window`, `test_watchlist_runs_without_specials`, `test_over_target_prices_are_saved`, `test_filters_apply_per_rule`, `test_duplicate_modes_save_one_observation`, `test_bax_error_does_not_stop_ovb`. Неизвестные пересадки при заданном фильтре не проходят; round-trip проверяет оба плеча по согласованной семантике. Ошибка/partial сохраняют собственный статус, а не «билетов нет».
- [x] Написать тесты SQLite: rollback не оставляет половину набора; повтор одного offer в запуске не дублируется; закрыть и открыть БД — история сохранена; хранение >180 дней очищается, ещё нужные уведомления сохраняются. Запустить `python -m pytest tests/test_database.py tests/test_collector.py tests/test_main.py -q`, получить падения.
- [x] Реализовать схему `price_history`, `special_offers`, `notifications`, `run_logs` по §7 с `PRAGMA user_version=1`, индексами маршрута/времени/ключа и уникальностью `(run_id, offer_key)`. Дополнить `query_runs` для статуса/счётчиков каждого запроса и `daily_snapshots` для будущих сводок. В первой версии хранить валидные наблюдения каждого запуска, дневные минимумы вычислять SQL; это сохраняет контекст и упрощает сравнение.
- [x] Планировать все нужные страницы/месяцы до end_exclusive, оба аэропорта и типа поездки. Совпадающие запросы объединять, соответствие предложения правилам проверять отдельно. Хранить все валидные запрошенные цены до проверки порога; сводку и target строить только по подходящим правилам.
- [x] Реализовать `python main.py --dry-run`: сбор/сохранение есть, Telegram нет; перед любым коммитом БД закрыта. Использовать обычный journal SQLite; исключить `.env`, временные отчёты, `*-wal`, `*-shm`, `*-journal`, кеши. `data/flights.db` не исключать. Логи только безопасные, timestamps UTC; подробный счётчик запросов включает retries.
- [x] Частичный источник → продолжение с degraded-статусом и подробностями; полный отказ источника, невалидная глобальная конфигурация или ошибка SQLite → ненулевой exit code. Валидная пустая выдача не ошибка. Команда тестов → PASS; локальный dry-run после GO создаёт БД. Коммит `feat: collect and persist both monitoring modes` без секретов.

## Задача 5. Вычислять сопоставимые исторические сигналы

**Files:** создать `src/detector.py`, `tests/test_detector.py`; дополнить запросы истории в `src/database.py`.

**Interfaces:** `comparison_key(offer: Offer, observation_day: date) -> ComparisonKey | None`; `Database.history_daily_minima(key: ComparisonKey, before: date, window_days: int) -> list[DailyMinimum]`; `detect(offer: Offer, rules: list[WatchRule], history: list[DailyMinimum], config: AppConfig) -> Signal | None`. Типы `ComparisonKey`, `DailyMinimum` добавить в models.

- [x] Написать тесты `test_thirty_percent_boundary`, `test_historical_low_is_strict`, `test_target_includes_equality`, `test_cold_start_has_no_history_signal`, `test_current_day_is_excluded`, `test_ten_hourly_points_are_not_ten_days`, `test_missing_comparison_fields_disable_history`. Фикстура: 10 предшествующих дневных минимумов по 10000 RUB → 7000 даёт discount, 7001 не даёт discount; цена, равная прошлому минимуму, не historical_low. Девять дневных минимумов недостаточны; special/target доступны без истории.
- [x] Добавить тест разделения OVB/BAX, валют, trip_type, пересадок, групп 0–7/8–14/15–29/30–59/60–89/90+ и длительности 1–3/4–7/8–14/15+. Для старой записи lead-time считается на её локальную дату наблюдения, а не на сегодняшний день. Выполнить `python -m pytest tests/test_detector.py -q`: ожидаемые падения.
- [x] Реализовать медиану дневных минимумов в локальных календарных днях `[today-90, today)`. Минимум и медиану брать из одной сопоставимой выборки; для round-trip использовать оба значения пересадок и диапазон ночей. Если нужных полей нет, оставить только надёжные special/target-сигналы. Объединить все причины в один Signal; target учитывает только подходящие этому предложению WatchRule.
- [x] Выполнить тесты: PASS; коммит `feat: detect comparable fare opportunities`.

## Задача 6. Отправлять Telegram и подавлять повторы

**Files:** создать `src/telegram.py`, `tests/test_telegram.py`, `tests/test_notifications.py`; дополнить database и main.

**Interfaces:** `format_offer(signal: Signal, timezone: str) -> str`; `TelegramClient.send_text(text: str) -> DeliveryResult`; `should_notify(signal: Signal, last_sent_price: Decimal | None, drop_percent: Decimal) -> bool`; `Database.last_sent_price(offer_key: str) -> Decimal | None`; `Database.record_delivery(event_key: str, offer_key: str | None, reasons: set[str], price: Decimal | None, result: DeliveryResult, now: datetime) -> None`. Тип `DeliveryResult` содержит success и безопасный код ошибки, без токена/chat ID/сырого ответа.

- [x] Написать тесты: первая отправка → да; последняя успешно отправленная цена 10000 → 9500 да, 9501 нет; обычный повтор нет; неуспех не меняет last_sent_price. `test_overlapping_modes_send_once`, `test_reasons_are_merged`, `test_special_seen_before_failed_delivery_can_retry`, `test_telegram_token_never_reaches_logs`. Новая причина при прежней цене не обходит защиту от повторов; повтор требует снижения ≥5% и текущего сигнала выгодности.
- [x] Проверить формат: цена, маршрут, обе известные даты, тип, доступные пересадки, источник, местное время, проверенная ссылка, точная фраза «Цена кешированная и может измениться.». Без даты возврата/медианы/ссылки не выдумывать значение. Запустить `python -m pytest tests/test_telegram.py tests/test_notifications.py -q`, получить падения.
- [x] Реализовать sendMessage с ограниченными повторами и проверкой HTTP и Telegram `ok`; использовать простой текст без parse_mode. Длинные тексты делить по строкам в пределах подтверждённого лимита Telegram. Спецпредложение остаётся кандидатом до успешной отправки; first_seen не служит подтверждением доставки.
- [x] После подтверждённой отправки записывать sent и цену транзакцией; ошибки записывать без чувствительных деталей. Не держать SQLite-транзакцию во время HTTP. Ошибка Telegram не отменяет сбор остальных данных; запуск завершать degraded и ненулевым кодом при неуспешной обязательной отправке, сохраняя БД.
- [x] Повторить тесты: PASS; коммит `feat: deliver and deduplicate Telegram alerts`. Зафиксировать в README допустимое окно повтора при сетевой неопределённости или потере Git-состояния.

## Задача 7. Формировать ежедневный срез и сводку

**Files:** создать `src/summary.py`, `tests/test_summary.py`; дополнить database и main.

**Interfaces:** `build_snapshots(result: CollectionResult, rules: list[WatchRule], day: date) -> list[DailySnapshot]`; `build_summary(current: list[DailySnapshot], previous: list[DailySnapshot]) -> str`; `summary_due(now: datetime, timezone: str, hour: int, sent_days: set[date]) -> bool`. Добавить `DailySnapshot` в models: rule_id, day, status, offer/price nullable. `Database.save_snapshots(...)`, `previous_snapshots(rule_id: str, before: date)`, `summary_sent(day: date)`.

- [x] Написать тесты `test_first_run_after_nine_sends_once`, `test_before_nine_does_not_send`, `test_utc_boundary_uses_local_day`, `test_failed_delivery_does_not_mark_day_sent`, `test_error_is_not_empty_inventory`, `test_changed_rule_has_no_comparable_history`, `test_multiple_chunks_mark_sent_only_after_all_succeed`. ALL даёт отдельные OVB/BAX; trip_type и отличающиеся фильтры не смешиваются. Нет прошлого среза → «нет истории»; error/partial → «данные не получены» с пояснением неполноты.
- [x] Выполнить `python -m pytest tests/test_summary.py -q`, получить падения.
- [x] Реализовать дневной минимум среди результатов, подходящих правилу, независимо от target. Предыдущий сопоставимый срез — последний предыдущий день с полным успешным результатом того же отпечатка правила; показывать его дату и изменение в RUB/процентах. Не сравнивать срезы после изменения горизонта, типа или фильтра.
- [x] Сохранять текущий дневной срез до отправки; успешный пустой результат обозначать «предложений в выдаче не найдено», без утверждения об отсутствии рейсов. Полный отказ источника не отправляет штатную сводку и не закрывает день; при частичном сбое доступные строки и ошибки можно отправить одной сводкой с явным статусом.
- [x] Ключ `summary:YYYY-MM-DD` помечать sent только после всех частей. При сбое части допустим повтор ранее доставленной части. Повторить тесты: PASS; коммит `feat: add daily watchlist summary`.

## Задача 8. Автоматизировать запуск и сохранение состояния

**Files:** создать `.github/workflows/tracker.yml`, `.github/workflows/tests.yml`, `scripts/save_state.py`, `tests/test_save_state.py`; дополнить README.

**Interfaces:** `python scripts/save_state.py` сохраняет только закрытый `data/flights.db`; exit 0 при успешном push или отсутствии изменений, ненулевой при конфликте/невозможности сохранения. Сам скрипт не вызывает трекер и Telegram.

- [x] Написать интеграционные тесты на временных локальных Git-репозиториях: `test_no_changes_no_commit`, `test_push_preserves_remote_csv_edit`, `test_diverged_database_fails_without_force`, `test_push_failure_is_reported`. При удалённом CSV-коммите собственный коммит БД допускает обычный rebase; при изменённой удалённой БД merge бинарника не выполнять. Запустить `python -m pytest tests/test_save_state.py -q`, получить падения.
- [x] Реализовать сохранение: stage только БД, commit только при изменениях, обычный push; при отказе fetch и максимум одна повторная попытка после безопасного rebase, если удалённая БД не менялась. Никакого force push и автоматического выбора ours/theirs для БД. Проверить наличие Git identity и branch protection; конфликты требуют явного восстановления.
- [x] Настроить tracker workflow: `17 * * * *` UTC и workflow_dispatch, Linux, Python 3.12, `timeout-minutes: 10`, единая concurrency-группа с `cancel-in-progress: false`, checkout актуальной default branch с полной историей для rebase. Только schedule/dispatch; секреты не выдаются PR. `permissions: contents: write` только там, где нужно сохранение.
- [x] Разделить шаг запуска и сохранения: зафиксировать exit code приложения, выполнить сохранение закрытой БД также при контролируемой ошибке приложения, затем вернуть ошибочный итог, если сбор/Telegram/push неуспешны. При hard timeout сохранение не гарантируется — отразить это в инструкции; внутренний бюджет HTTP должен оставлять время на закрытие/коммит.
- [ ] Настроить tests workflow без секретов и без write-прав: `python -m pytest -q` на push/PR. Проверить YAML и тесты save_state: PASS; коммит `ci: schedule tracker and persist SQLite safely`.
- [ ] В целевом GitHub-репозитории проверить бесплатные условия runner, Secrets, право бота писать в ветку и действующие правила остановки неактивных расписаний. Дважды выполнить workflow_dispatch: второй читает сохранённую историю и не повторяет успешные уведомления. Проверить один реальный плановый запуск; записать ссылки на runs в протокол приёмки.

## Задача 9. Принять MVP и описать эксплуатацию

**Files:** обновить `README.md`; создать `docs/acceptance.md`, `tests/test_end_to_end.py`; при необходимости исправить только найденные дефекты.

**Interfaces:** запуск `python main.py` из корня; `python main.py --dry-run` без Telegram; единая проверка `python -m pytest -q`. E2E использует временную SQLite, фиксированные часы и fake HTTP, не делает платных или массовых запросов.

- [ ] Написать `test_two_runs_preserve_history_and_suppress_duplicates` и `test_partial_source_failure_preserves_healthy_routes`: два последовательных запуска на одной БД сохраняют историю, не дублируют сообщения, ошибка BAX не уничтожает OVB. Дополнительный день после 09:00 создаёт одну сводку; десятидневная фикстура включает исторические сигналы. Запустить E2E отдельно, получить ожидаемые падения при незавершённых связях; завершить интеграцию.
- [ ] Выполнить `python -m pytest -q`: PASS. Проверить все 14 пунктов §11 ТЗ, для каждого в `docs/acceptance.md` указать тест или ручной результат/ссылку, дату и ограничение. Отдельно воспроизвести 429/5xx, пустую/частичную выдачу, плохую CSV-строку, сбой Telegram и конфликт push на подменённых ответах/временном Git, без перегрузки поставщиков.
- [ ] Проверить публикуемые файлы, БД и логи на секреты и чувствительные URL; не публиковать дампы, если это не разрешено этапом 0. Замерить размер БД и прирост за типичный запуск; описать прогноз на 180 дней, рост истории Git и ручное обслуживание без автоматической перезаписи Git-истории.
- [ ] Написать README: установка с нуля, токен, BotFather/первый диалог/chat ID, Secrets, реальные CSV-строки и примеры отключения/изменения, dry-run, workflow_dispatch, логи и статусы, холодный старт, кешированные цены, ограничения BAX/покрытия, задержки schedule, восстановление БД/push и перезапуск после ошибки. Явно описать публичность watchlist и истории.
- [ ] Проверить добавление, отключение и изменение CSV между двумя запусками; убедиться, что код не меняется. Зафиксировать приёмку и коммит `docs: complete tracker acceptance and operations guide`.

## Условия готовности и оценки

План не подтверждает работоспособность Aviasales API: авторизованные запросы в рамках планирования не выполнялись, документация поставщиков здесь не проверялась. Эти проверки входят в задачу 1. Готовность этапа 0 — отчёт с доказательствами и согласованное решение; готовность MVP — все критерии §11 с проверяемыми результатами.

Оценку сроков разработки давать после этапа 0: на неё непосредственно влияют доступность API, схема/пагинация, ограничения публичного хранения и покрытие BAX. Накопление реальной исторической базы требует минимум 10 пригодных разных дней для каждой группы и может занять больше при редкой выдаче; это не блокирует проверку алгоритмов на синтетических данных.

Самопроверка плана: разделы 1–3 ТЗ покрыты ограничениями и задачами 1–4; разделы 4–5 — задачами 2–4; раздел 6 — задачами 5–7; раздел 7 — задачами 4–8; разделы 8–9 — задачами 3, 6, 8; разделы 10–12 — порядком этапов и задачей 9. Все пять Review Focus имеют соответствующие тесты. Основная разработка этим планом не запускается.
