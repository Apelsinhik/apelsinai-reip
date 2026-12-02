# PostGIS Installation & Migration Guide

Дата репетиции 3 декабря 2026 года. Проверено на Windows x64, PostgreSQL EDB 16.3 (MSVC 1939, PE 0x8664) в `%ProgramFiles%\PostgreSQL\16`. В исходном экземпляре каталог показывал 99 доступных расширений. PostGIS среди них отсутствовал. Свободно 47,09 ГиБ перед подготовкой. Прикладная роль не имела SUPERUSER, CREATEDB и CREATEROLE.

## Подготовка и запуск

1. Из корня REIP запустите `.venv\Scripts\python.exe -m backend.reip.backup create` на текущем локальном профиле, затем `-m backend.reip.backup restore-drill <UUID>`. Сохраните UUID и проверьте совпадение количества версий и строк, манифестов, прав, API и контрольных сумм.
2. Получите [ZIP PostGIS 3.7.0 для PostgreSQL 16 x64](https://download.osgeo.org/postgis/windows/pg16/postgis-bundle-pg16-3.7.0x64.zip) и контрольный файл `.md5` из [каталога OSGeo](https://download.osgeo.org/postgis/windows/pg16/). Для проверенного архива размер 83 902 932 байта, SHA-256 `d7e6f505f44e8ae1668a87b79104713fe39fe8ef3dbb4cee5ece9b32874a654a`. Поместите ZIP в игнорируемый `data/gis-runtime/`.
3. Выполните `.venv\Scripts\python.exe -m scripts.gis_runtime prepare <SHA-256>`. Скрипт копирует бинарники PostgreSQL 16 и накладывает файлы PostGIS только в `data/gis-runtime/pgsql`. Первый пробный запуск показал, что libcurl из ZIP требовала две DLL, отсутствовавшие в архиве. В проверенной частной сборке сохранена libcurl от EDB. Для другой поставки Windows повторите проверки зависимостей и загрузки.
4. Выполните `.venv\Scripts\python.exe -m scripts.gis_runtime provision <UUID>`. Скрипт инициализирует одноразовым администратором PostgreSQL отдельный кластер в `data/pg-gis` на `127.0.0.1:55437`, восстанавливает базовые метаданные, включает PostGIS отдельно в рабочей и тестовой базах, проверяет SRID и применяет проверяемую по SHA-256 миграцию. Тестовая и рабочая роли имеют разные пароли и не имеют доступа в соседнюю базу. Для запуска Windows права администратора не требуются.
5. После успешной проверки остановите управляемый старый профиль через `STOP_APELSINAI.bat`, переименуйте локальный `data/gis-runtime/staged.env` в `active.env` и выполните `START_APELSINAI.bat`. Проверьте `/readyz` и `/api/v1/research/gis/v1/status` на API. Значения из локального профиля держите вне командной строки, отчётов и Git.
6. После импорта тестового слоя выполните новый снимок и восстановление с действующим GIS-профилем. Для CLI в отдельном процессе загрузите `REIP_DATABASE_URL` из локального `active.env`, как для рабочего экземпляра, без печати значения.

## Возврат к исходному профилю

Через `STOP_APELSINAI.bat` остановите действующий профиль. Переименуйте маркер `active.env` в `inactive.env` внутри `data/gis-runtime`, верните исходный профиль через `START_APELSINAI.bat` и проверьте его `/readyz`. История, появившаяся после перехода, остаётся в GIS-кластере. Снимок и проверку восстановления делайте перед переносом данных между кластерами. Миграция не требует отката схемы исходной базы.

[Руководство PostGIS для Windows](https://postgis.net/documentation/getting_started/install_windows/) · [Выпуски Windows](https://www.postgis.net/documentation/getting_started/install_windows/released_versions/) · [Руководство по восстановлению](Backup-Recovery-Guide.md).
