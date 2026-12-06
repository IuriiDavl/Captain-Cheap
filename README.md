# Captain-Cheap

Персональный трекер дешёвых авиабилетов из Новосибирска (OVB) и Барнаула (BAX).
Сейчас выполнена техническая проверка источника данных; основной трекер и Telegram ещё не реализованы.

- [Техническое задание](flight-tracker-spec.md)
- [План разработки](docs/superpowers/plans/2026-12-06-flight-tracker.md)
- [Отчёт проверки API](docs/api-test-report.md)

## Локальная проверка API

Нужен Python 3.12+; диагностический скрипт проверен на Python 3.13.12 в Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests/test_api_probe.py -q
```

В корневом `.env` задайте `AVIASALES_TOKEN=...`. Можно использовать одноимённую переменную окружения — она имеет приоритет. Не публикуйте токен и не присылайте его в сообщения. `.env` исключён из Git.

```powershell
# 4 группы: цены и спецпредложения для OVB/BAX; не более 8 HTTP-запросов.
.\.venv\Scripts\python.exe scripts/test_api.py --mode smoke --max-requests 8 --output .local/api-smoke.json

# 134 группы для даты 06.12.2026; число зависит от календаря.
.\.venv\Scripts\python.exe scripts/test_api.py --mode matrix --max-requests 180 --output .local/api-matrix.json

# Дополнительная проверка unique=true, точных дат и вторых страниц.
.\.venv\Scripts\python.exe scripts/test_api.py --mode coverage --max-requests 24 --output .local/api-coverage.json

# 120 комбинаций: все 30 дат, два аэропорта, два типа поездки.
.\.venv\Scripts\python.exe scripts/test_api.py --mode window --max-requests 150 --output .local/api-window.json
```

На Linux вместо `.\.venv\Scripts\python.exe` используйте `.venv/bin/python`.
Скрипт определяет текущую дату по UTC+7, передаёт токен только в HTTPS-заголовке `X-Access-Token`, не следует перенаправлениям и ограничивает запросы/повторы и время работы. Ошибки 401/403 останавливают прогон; сетевые ошибки, 429 и 5xx имеют ограниченные повторы. Ненулевой код завершения означает неполную или неуспешную проверку.

Диагностические JSON сохраняются только в исключённую из Git папку `.local/`: пока не подтверждены условия публикации, реальные ответы API не включаются в репозиторий. Даже успешный прогон не означает GO для эксплуатации: ограничения и нерешённые вопросы описаны в отчёте. Тесты используют синтетические данные и не обращаются в сеть.
