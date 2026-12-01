# Локальный запуск Research Edition

Откройте PowerShell как обычный пользователь и перейдите в корень рабочей копии REIP. Первичная загрузка пакетов в `.venv` и `node_modules` требует доступа к публичным реестрам PyPI и npm.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --cache-dir .\.pip-cache -r .\backend\requirements.lock
npm.cmd --prefix .\frontend ci --ignore-scripts --no-audit --no-fund --cache .\frontend\.npm-cache
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Local-Postgres.ps1 -Action Start
.\.venv\Scripts\python.exe -m backend.reip.cli migrate
```

Первый запуск PostgreSQL создаёт `data\pg-local` и локальный `.env`. Данные в `reip` предназначены для приложения, `reip_test` для проверок. Храните `.env` локально. При настроенном существующем отдельном сервере разработчик может сам задать `REIP_DATABASE_URL` и `REIP_TEST_DATABASE_URL` в `.env` по шаблону `.env.example` и пропустить запуск локального экземпляра.

Запустите API и Vite в отдельных терминалах из той же директории.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.reip.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
npm.cmd --prefix .\frontend run dev
```

| Проверка | Локальный адрес |
|---|---|
| Research Edition | [127.0.0.1:5173](http://127.0.0.1:5173/) |
| Backend health | [127.0.0.1:8000/healthz](http://127.0.0.1:8000/healthz) |
| Backend readiness | [127.0.0.1:8000/readyz](http://127.0.0.1:8000/readyz) |
| Навигатор локального API и схема | [API](http://127.0.0.1:8000/docs), [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) |

### Ручная приёмка

Для Product Preview используйте [сценарий PHASE 05.1C](Manual-UAT-Guide.md). Шаги ниже описывают минимальный smoke из раннего вертикального среза.

1. Убедитесь, что `/readyz` показывает `ready`, `database: ok` и `storage: ok`. Откройте «Источники данных» в приложении.
2. Выберите `tests\fixtures\synthetic\small_valid.csv`, подтвердите синтетическое происхождение, проверьте превью и сопоставление «Цена» и «Площадь». Дайте набору имя, запустите импорт и дождитесь завершения. Ожидается 3 принятых записи.
3. Откройте «Наборы данных» и проверьте версию, время импорта, схему и имя исходного CSV. В «Реестре» проверьте сортировку, фильтр, происхождение и карточку записи с исходными и нормализованными полями.
4. В «Качестве данных» сверьте вход и сумму трёх статусов. В «Аналитике рынка» проверьте число записей 3, среднюю цену примерно 7 583 333 ₽, медиану 7 600 000 ₽ и распределения. В пустой базе должны быть пустые состояния.
5. Повторите тот же CSV с тем же именем и сопоставлением. Проверьте повторное использование версии. Импортируйте `duplicates.csv` и `damaged.csv` как отдельные наборы. Проверьте исключённые дубли, карантин и сохранённые исходные значения.
6. Для `load_10000.csv` на активном задании проверьте остановку и повторный запуск. Если обработка успела завершиться, подайте отдельное новое задание, либо используйте автоматическую проверку из [Performance Baseline](../06_testing/Performance-Baseline.md). Остановленная версия закрыта для реестра и аналитики до успешного полного перезапуска.

Проверки из отдельного терминала.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend tests scripts
.\.venv\Scripts\python.exe -m ruff format --check backend tests scripts
npm.cmd --prefix .\frontend run format:check
npm.cmd --prefix .\frontend run build
npm.cmd --prefix .\frontend run test:e2e
```

Остановите API и Vite клавишами `Ctrl+C` в их терминалах. Завершите выделенный PostgreSQL через `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Local-Postgres.ps1 -Action Stop`.
