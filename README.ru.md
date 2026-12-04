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

**Семантический поиск** выполняется локально с E5 на CPU. Индекс охватывает до 200 допущенных синтетических описаний выбранной версии. Доступны естественный запрос, похожие объявления и отбор потенциальных аналогов со строгими фильтрами. [Установка E5](docs/07_release/Embedding-Installation-Guide.md), [руководство](docs/07_release/Semantic-Search-User-Guide.md), [замеры](docs/05_ai_ml/Embedding-Benchmark-Report.md).

При проверке AI Enrichment отдельно отображаются доказательство, конфликт, выбор оператора, ручное уточнение и зафиксированная оператором внешняя сверка. [Проверка 05.3](docs/07_release/AI-Hardening-Report.md), [скриншот проверки](docs/assets/screenshots/ai-hardening-review.png).

**AI Enrichment** обрабатывает до пяти синтетических записей квартир за запуск. Доступны правила, адресный вызов локальной Qwen и ручная проверка доказательств. Решения хранятся рядом с исходными полями. [Инструкция](docs/07_release/AI-User-Guide.md), [API](docs/03_architecture/AI-Enrichment-API.md), [результаты испытаний](docs/07_release/Hybrid-AI-Integration-Report.md).

Локальный AI Engine, правила и гибрид с условным вызовом Qwen проверены на синтетических корпусах в отдельном исследовательском контуре. В испытании PHASE 05.1B правила подтвердили доказательствами 55 из 66 эталонных атрибутов. Гибрид подтвердил 59 атрибутов за 18 вызовов. Для подтверждения кандидатов предусмотрена ручная проверка. [Сравнительный отчёт](docs/05_ai_ml/Comparative-LLM-Benchmark-Report.md), [AI-архитектура](docs/05_ai_ml/Proposed-AI-Engine-Architecture.md).

Mathematical Model Builder доступен на рабочем стенде. Согласование реальных кадастровых источников входит в дорожную карту. Авито и ЦИАН — целевые источники с зависимостью от подтверждённых прав доступа. Исторический импорт заблокирован до подтверждения прав на данные. [Дорожная карта](docs/00_project_management/Project-Roadmap.md), [бэклог](docs/00_project_management/Product-Backlog.md), [статус исторического источника](docs/04_data_governance/Historical-Dataset-Integration-Report.md).

## Документация

После установки зависимостей [START_APELSINAI.bat](START_APELSINAI.bat) открывает приложение на `http://127.0.0.1:5174/`. [STATUS_APELSINAI.bat](STATUS_APELSINAI.bat) проверяет сервисы, [STOP_APELSINAI.bat](STOP_APELSINAI.bat) останавливает экземпляр из этой рабочей копии. [Руководство запуска](docs/07_release/One-Click-Startup-Guide.md).

| Тема | Материалы |
|---|---|
| Продукт и требования | [Статус](docs/00_project_management/Project-Status.md), [решения](docs/00_project_management/Decision-Log.md), [риски](docs/00_project_management/Risk-Register.md), [открытые вопросы](docs/00_project_management/Open-Issues-Register.md), [BRD](docs/02_requirements/BRD.md), [FRD](docs/02_requirements/FRD.md), [NFR](docs/02_requirements/NFR.md), [RTM](docs/02_requirements/RTM.md) |
| Архитектура | [Модель решения](docs/03_architecture/Solution-Architecture.md), [диаграммы](docs/03_architecture/Architecture-Diagrams.md), [ADR](docs/03_architecture/Architecture-Decision-Records.md), [API](docs/03_architecture/API-Catalogue.md) |
| Эксплуатация | [Среда](docs/07_release/Development-Environment-Guide.md), [запуск](docs/07_release/Local-Startup-Guide.md), [резервирование](docs/07_release/Backup-Recovery-Guide.md), [управление данными](docs/04_data_governance/Security-and-Data-Governance.md) |
| Проверка | [UAT](docs/07_release/Manual-UAT-Guide.md), [результаты тестов](docs/06_testing/Test-Execution-Report.md), [базовая производительность](docs/06_testing/Performance-Baseline.md), [замер 1 млн синтетических строк](docs/06_testing/Large-Dataset-Benchmark-Report.md) |
| Поставка | [Инструкции для разработки](AGENTS.md), [проект заметок к релизу](docs/07_release/Proposed-Release-Notes.md) |

Product Owner принял PHASE 05.1B как исследовательский baseline, а Product Preview PHASE 05.1C — технически. Приложение работает локально. Ручная приёмка и решение о лицензии REIP остаются открытыми. Версия `v0.1.0-alpha.1` предложена для первого инженерного превью.

Публичный baseline PHASE 05.1D опубликован и принят владельцем проекта. Разработка продолжается в публичной рабочей копии через отдельные ветки. [Публикационный аудит](docs/04_data_governance/Public-Publication-Audit.md), [дальнейшая разработка](docs/00_project_management/Project-Roadmap.md#дальнейшая-разработка).

## PHASE 06 · Квартиры, дома и участки

Единый импорт принимает однородные и смешанные CSV. В реестре и аналитике можно выбрать тип объекта. Площадь земли хранится в м² с исходной единицей. Паспорт пользовательского файла фиксирует разрешение на локальную обработку. [Руководство](docs/07_release/Multi-Property-User-Guide.md) · [Модель](docs/04_data_governance/Universal-Real-Estate-Data-Model.md) · [Допуск](docs/04_data_governance/Real-Data-Import-Governance.md) · [Результаты и скриншоты](docs/07_release/Multi-Property-Implementation-Report.md).

## GIS Studio · PHASE 07.0–07.1

Локальная Research Edition показывает квартиры, жилые дома и участки из допущенной версии набора. Изолированный профиль PostgreSQL 16 и PostGIS отдаёт MapLibre ограниченный GeoJSON в пределах области. Точки объявлений и импортированные синтетические контуры сохраняют отдельное происхождение и статус проверки. Стиль и ресурсы карты поставляются локально. [Установка и восстановление](docs/07_release/PostGIS-Installation-and-Migration-Guide.md) · [Руководство](docs/07_release/GIS-User-Guide.md) · [Замеры и скриншоты](docs/07_release/Interactive-Property-Map-Report.md).

### GIS-слои, кадастровая сверка и Heatmap Studio

GIS Studio управляет локальными GeoJSON-слоями, показывает объяснимых кандидатов на кадастровое сопоставление, хранит решения оператора и рассчитывает карты плотности и цен в PostGIS. Демонстрация использует авторские синтетические геометрии. [Руководство](docs/07_release/GIS-Analysis-User-Guide.md) · [Методика](docs/07_release/Spatial-Aggregation-Methodology.md) · [Замеры](docs/07_release/GIS-Performance-Report.md).

### Офлайн-подложка и Spatial Analytics Studio

Пилот Санкт-Петербурга использует локальную вырезку OpenStreetMap / Protomaps PMTiles с кириллицей и атрибуцией. В существующей GIS Studio работают пространственный отбор, геодезические буферы, анализ инфраструктуры и сохранение версионированных признаков. [Настройка](docs/07_release/Offline-Basemap-Guide.md) · [Отчёт и замеры](docs/07_release/Spatial-Analytics-Report.md).

## Feature Engineering Studio и Machine Learning Lab

Студия рассчитывает признаки, валидирует формулы, показывает качество и сохраняет аналитический набор в локальном Parquet. Лаборатория выполняет K-Means, Dummy, Linear и Ridge на допущенной синтетике квартир, домов и участков. Приложение сохраняет метрики, манифесты и историю сравнений. [Руководство](docs/07_release/ML-User-Guide.md) · [Каталог в приложении](docs/assets/screenshots/phase081-feature-catalogue.png) · [Кластеры](docs/assets/screenshots/phase082-kmeans.png)

## Конструктор математических моделей

Версионируемые формулы, взвешенные индексы, корректировки, сценарии и чувствительность доступны на допущенных Feature Dataset. Результаты хранятся локально и открываются из реестра. [Руководство](docs/07_release/Mathematical-Model-Builder-User-Guide.md) · [Инженерный отчёт](docs/07_release/Mathematical-Model-Builder-Report.md)

## PHASE 08.3H · Рабочий стенд

Основное приложение на [127.0.0.1:5174](http://127.0.0.1:5174/) использует схему 0010. Изолированное восстановление проверило 20 версий и 13 027 строк. Сквозной тест одного синтетического корпуса использовал сохранённые ML-эксперименты и дал результат сценария 1,00 → 1,20. Ручная приёмка, оценка рыночного качества и решение о выпуске открыты. [Проверка стенда](docs/07_release/Unified-Workspace-Acceptance-Report.md) · [Golden Path](docs/07_release/Full-System-Golden-Path-Report.md) · [План пилота](docs/07_release/Real-Data-Pilot-Plan.md)

## PHASE 09.0–09.1 · Мониторинг, отчётность и паспорт

В изолированном контуре доступны история наблюдений, описательный индекс цен предложения, пространственное сравнение периодов, сохранённые отчёты и аналитические паспорта квартир, домов и участков. Демонстрация использует авторские синтетические данные. До консолидации основной профиль использовал схему 0010. [Мониторинг](docs/07_release/Market-Monitoring-User-Guide.md) · [Паспорт](docs/07_release/Analytical-Property-Passport-User-Guide.md)

## PHASE 09H · Единый рабочий стенд

На [5174](http://127.0.0.1:5174/) работают мониторинг, отчёты и паспорта на схеме 0012. Сохранены предыдущие версии, слои и расчёты. Сквозная проверка связала авторские наблюдения и фактические документы. Ручная UAT и независимая проверка качества остаются открытыми. [Консолидация](docs/07_release/Phase-09-Engineering-Consolidation-Report.md) · [Extended Golden Path](docs/07_release/Extended-Golden-Path-Report.md)

## PHASE 10.0–10.1 · Аудит APELSINAI

Зафиксирован текущий интерфейс REIP на desktop, tablet и mobile. Для будущего внедрения BM-01 определены изменения, проверки совместимости и права на активы. PHASE 10.2 требует отдельного решения.

- [Аудит комплекта](docs/03_architecture/APELSINAI-Starter-Kit-Audit.md)
- [Матрица расхождений](docs/03_architecture/Brownfield-Integration-Gap-Analysis.md)
- [Снимки Before](docs/06_testing/Visual-Regression-Baseline.md)
- [План внедрения](docs/07_release/Phase-10-Implementation-Plan.md)

## PHASE 10.2–10.4 · Локальное приложение Native

Один frontend React/Vite поддерживает нейтральную публичную сборку и разрешённый локальный профиль BM-01. В Native работают оригинальная идентичность, локальный Manrope, закреплённые токены и адаптированная оболочка. Рабочие маршруты, результаты и схема 0012 сохраняются.

- [Отчёт о реализации Native](docs/07_release/Native-Brand-Integration-Report.md)
- [Публичная и локальная сборки](docs/03_architecture/Public-Private-Build-Architecture.md)
- [Визуальная регрессия и ручная приёмка](docs/06_testing/Phase-10-Visual-Regression-Report.md)

## Интеграция компонентов и аналитических представлений

PHASE 10.5–10.6 подключает разрешённые Native-компоненты, тему ECharts и MapLibre и шаблон печати `reip-native-2`. Краткий, полный и пользовательский паспорта ссылаются на одну сохранённую версию и её SHA-256. Публичное издание собирается самостоятельно. Локальный профиль остаётся BM-01 Level 2 до ручной приёмки и полного аудита.

[Матрица интеграции](docs/03_architecture/Component-Integration-Matrix.md) · [План приёмки](docs/07_release/Phase-10.7-10.9-Acceptance-Plan.md)

## Инженерная проверка бренда

PHASE 10.7–10.9 добавляет Public Gate в CI и локальную проверку Native по контрольной сумме сборки. Документы reip-native-3 сохраняют исходный SHA-256 и уточняют подписи технических полей. Статус пакета READY WITH REMARKS, BM-01 Level 2. [Пакет владельца](docs/07_release/Unified-Brand-Acceptance-Package.md)

## Системная приёмка — PHASE 11

Код e64b5a3 проверен для локальной демонстрации на авторской синтетике. Подготовлены протоколы и проект комплекта выпуска. Инженерный статус **RELEASE BLOCKED** сохраняется до закрытия инцидента legacy-учётной записи. Владелец может пройти маршрут фирменной и функциональной приёмки на согласованном контуре.

[Системный отчёт](docs/06_testing/Phase-11-System-Testing-Report.md) · [Матрица готовности](docs/07_release/Phase-11-Release-Readiness-Matrix.md) · [Маршрут владельца](docs/07_release/Phase-11-Owner-Brand-Acceptance-Package.md) · [Ручная UAT](docs/07_release/Phase-11-Manual-UAT-Protocol.md)
