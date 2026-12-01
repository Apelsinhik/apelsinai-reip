# Среда разработки REIP

Срез локальной рабочей копии REIP от 1 декабря 2026 года. Нативная среда согласована по [DEC-18](../00_project_management/Decision-Log.md).

| Компонент | Проверенное окружение |
|---|---|
| Windows / PowerShell | Windows x64 и Windows PowerShell 5.1. Команды рассчитаны на нативный запуск без установки служб. |
| CPU / RAM | Контрольный профиль с 4 ядрами, 8 потоками и около 16 ГиБ RAM. |
| Диск | Перед запуском проверить резерв под зависимости, рабочие файлы и результаты. [Проектный бюджет](../03_architecture/Deployment-Architecture.md#диск-рост-версии). |
| CPython / pip | CPython 3.12.7 и pip 24.2 в `.venv`. `py -3.12` выбрал установленный локально Python. |
| Node.js / npm | Node 24.17.0, npm 11.13.0 через `npm.cmd`. |
| Git | 2.53.0.windows.1, самостоятельный репозиторий REIP. Глобальная конфигурация не менялась. |
| PostgreSQL | 16.3 из стандартного каталога установки PostgreSQL. Выделенный экземпляр REIP слушает 127.0.0.1:55432, прикладная и тестовая базы разделены. |
| PostGIS | `postgis.control` в доступной установке не найден. Добавление расширения предусмотрено перед этапом GIS. |
| Браузер | Microsoft Edge для прогона Playwright и ручной приёмки. |
| Порты | Vite 5173, FastAPI 8000, отдельный PostgreSQL 55432. Во время запуска привязаны к 127.0.0.1. |

Используйте [`backend/requirements.lock`](../../backend/requirements.lock) и [`frontend/package-lock.json`](../../frontend/package-lock.json). Базовые Python версии в проверенном lock-файле включают FastAPI 0.165.0, Pydantic 2.14.4, Psycopg 3.3.9, DuckDB 1.5.6, Polars 1.44.2, Pytest 9.2.0 и Ruff 0.17.6. Для интерфейса применены React 19.3.1, Vite 8.4.0, TypeScript 7.0.2, ECharts 6.1.0 и Playwright 1.65.1. Копии пакетов, `node_modules`, `.venv` и базы исключены из Git. [Vite](https://vite.dev/guide/), [Ruff](https://docs.astral.sh/ruff/formatter/), [браузеры Playwright](https://playwright.dev/docs/browsers).

## Если отсутствует PostgreSQL или PostGIS

Для PostgreSQL требуется x64-дистрибутив 16 с `initdb.exe`, `pg_ctl.exe` и `psql.exe`. После согласования локальной установки используйте официальный установщик и передайте путь к `bin` в параметр `-PgBin` скрипта `Local-Postgres.ps1`. Скрипт создаёт отдельный кластер в `data\pg-local` и запускает процесс без регистрации службы. Выделенное применение миграций описано в [руководстве запуска](Local-Startup-Guide.md). [PostgreSQL для Windows](https://www.postgresql.org/download/windows/), [initdb 16](https://www.postgresql.org/docs/16/app-initdb.html).

Для GIS отдельно согласуйте установку PostGIS под PostgreSQL 16 x64. Используйте официальный Windows-пакет или Stack Builder → Spatial Extensions. После установки проверьте наличие `postgis` в `pg_available_extensions` и согласуйте включение через управляемую миграцию в выделенной базе REIP. [PostGIS для Windows](https://postgis.net/documentation/getting_started/install_windows/).
