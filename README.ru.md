# APELSINAI — Real Estate Intelligence Platform

[English README](README.md) · [Локальный запуск](docs/07_release/Local-Startup-Guide.md) · [Ручная приёмка](docs/07_release/Manual-UAT-Guide.md)

REIP — настольная рабочая среда для локального исследования рынка недвижимости в экосистеме APELSINAI. Проект вырос из самостоятельного академического исследования в ИТМО в 2023 году. Государственные кадастровые функции находятся за границами продукта.

## Что доступно в инженерном превью

- «Обзор» и «Настройки» показывают готовность API, PostgreSQL и локального хранилища.
- «Источники данных» принимает синтетический CSV, показывает предпросмотр, сопоставляет столбцы и отслеживает импорт.
- «Наборы данных» показывает сохранённые версии, исходный файл, схему и сопоставление.
- «Реестр объявлений» поддерживает сортировку, фильтр качества, пагинацию и карточку записи с исходными и нормализованными полями.
- «Качество данных» сверяет принятые, карантинные и исключённые записи. «Аналитика рынка» вычисляет показатели и распределения по принятым строкам выбранной версии.

[Скриншоты приложения](README.md#application-screenshots) · [Сценарий UAT](docs/07_release/Manual-UAT-Guide.md) · [Архитектура](docs/03_architecture/Solution-Architecture.md)

## Исследования и планы

Локальный AI Engine, правила и гибрид с условным вызовом Qwen проверены на синтетических корпусах в отдельном исследовательском контуре. В испытании PHASE 05.1B правила подтвердили доказательствами 55 из 66 эталонных атрибутов. Гибрид подтвердил 59 атрибутов за 18 вызовов. Для подтверждения кандидатов предусмотрена ручная проверка. [Сравнительный отчёт](docs/05_ai_ml/Comparative-LLM-Benchmark-Report.md), [AI-архитектура](docs/05_ai_ml/Proposed-AI-Engine-Architecture.md).

GIS, пространственный анализ, ML, Feature Engineering Studio и Mathematical Model Builder входят в дорожную карту. Авито и ЦИАН — целевые источники с зависимостью от подтверждённых прав доступа. Исторический импорт заблокирован до подтверждения прав на данные. [Дорожная карта](docs/00_project_management/Project-Roadmap.md), [бэклог](docs/00_project_management/Product-Backlog.md), [статус исторического источника](docs/04_data_governance/Historical-Dataset-Integration-Report.md).

## Документация

| Тема | Материалы |
|---|---|
| Продукт и требования | [Статус](docs/00_project_management/Project-Status.md), [решения](docs/00_project_management/Decision-Log.md), [риски](docs/00_project_management/Risk-Register.md), [открытые вопросы](docs/00_project_management/Open-Issues-Register.md), [BRD](docs/02_requirements/BRD.md), [FRD](docs/02_requirements/FRD.md), [NFR](docs/02_requirements/NFR.md), [RTM](docs/02_requirements/RTM.md) |
| Архитектура | [Модель решения](docs/03_architecture/Solution-Architecture.md), [диаграммы](docs/03_architecture/Architecture-Diagrams.md), [ADR](docs/03_architecture/Architecture-Decision-Records.md), [API](docs/03_architecture/API-Catalogue.md) |
| Эксплуатация | [Среда](docs/07_release/Development-Environment-Guide.md), [запуск](docs/07_release/Local-Startup-Guide.md), [резервирование](docs/07_release/Backup-Recovery-Guide.md), [управление данными](docs/04_data_governance/Security-and-Data-Governance.md) |
| Проверка | [UAT](docs/07_release/Manual-UAT-Guide.md), [результаты тестов](docs/06_testing/Test-Execution-Report.md), [базовая производительность](docs/06_testing/Performance-Baseline.md), [замер 1 млн синтетических строк](docs/06_testing/Large-Dataset-Benchmark-Report.md) |
| Поставка | [Инструкции для разработки](AGENTS.md), [проект заметок к релизу](docs/07_release/Proposed-Release-Notes.md) |

Product Owner принял PHASE 05.1B как исследовательский baseline, а Product Preview PHASE 05.1C — технически. Приложение работает локально. Ручная приёмка и решение о лицензии REIP остаются открытыми. Версия `v0.1.0-alpha.1` предложена для первого инженерного превью.

PHASE 05.1D предусматривает отдельный проверяемый комплект и новую публичную историю. Публикация зависит от подтверждённой Git-идентичности, владельца назначения и прохождения проверок. [Публикационный аудит](docs/04_data_governance/Public-Publication-Audit.md), [предложение по дальнейшей разработке](docs/00_project_management/Project-Roadmap.md#предложение-по-дальнейшей-разработке).
