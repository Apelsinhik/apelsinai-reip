# Диаграммы архитектуры

| ID | Версия | Статус | Дата |
|---|---|---|---|
| ARCH-DIAGRAMS | 0.1 | Proposed | 2026-12-01 |

Диаграммы C4 показывают систему, контейнеры, компоненты и размещение. Остальные диаграммы показывают движение данных, доверенные границы и внешние интеграции. Подписи «при допуске» относятся к будущей разрешённой операции. [C4](https://c4model.com/), [Mermaid C4](https://mermaid.js.org/syntax/c4.html).

Диаграммы ниже описывают предлагаемые границы системы. Действующий локальный срез с CSV, реестром, качеством и аналитикой описан в [архитектуре Product Preview](Solution-Architecture.md#реализованный-product-preview). Блоки используют синтаксис Mermaid Markdown. [Поддержка Mermaid в GitHub](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams).

## 1. System Context Diagram

```mermaid
C4Context
title REIP — системный контекст
Person(analyst, "Аналитик и куратор", "Локальные данные, качество, GIS и исследования")
Person(reviewer, "Эксперт и издатель", "Проверка AI и выпуск разрешённой проекции")
Person(visitor, "Посетитель Public", "Получает доступ к допущенному выпуску")
System(reip, "REIP", "Аналитическая платформа. Research и Public")
System_Ext(portals, "Авито и Циан", "Целевые источники, допуск по каждому")
System_Ext(suppliers, "Поставщики и GIS", "Разрешённые поставки и слои")
System_Ext(localfiles, "Локальный CSV и архив ИТМО", "Версионируемый контрольный вход")
System_Ext(llm, "Допущенный профиль LLM", "Локальная модель или облачный провайдер")
Rel(analyst, reip, "Импортирует и исследует в Research")
Rel(reviewer, reip, "Рецензирует и допускает выпуск")
Rel(visitor, reip, "Смотрит выпуск Public")
Rel(reip, localfiles, "Читает при импорте")
Rel(reip, portals, "Получает данные только после допуска")
Rel(reip, suppliers, "Принимает версии в разрешённых границах")
Rel(reip, llm, "Запрашивает структурированное извлечение")
```

## 2. Container Diagram

```mermaid
C4Container
title REIP — контейнеры и данные
Person(user, "Исследователь", "Работает в локальном контуре")
Person(guest, "Посетитель", "Просмотр разрешённого выпуска")
Container_Boundary(research, "Research Edition") {
    Container(rui, "Research UI", "React / TypeScript", "Обзор, импорт, реестр, карта и проверка")
    Container(rapi, "REIP Application", "FastAPI", "API, роли, доменные модули и супервизор")
    Container(compute, "Ограниченное вычисление", "Дочерний процесс", "Импорт, AI и эксперименты по заданию")
    ContainerDb(rdb, "Research DB", "PostgreSQL / PostGIS", "Роли, задания, версии, оперативные записи и GIS")
    ContainerDb(art, "Research артефакты", "Parquet и манифесты", "Большие версии и результаты расчётов")
}
Container_Boundary(public, "Public Edition") {
    Container(pui, "Public UI", "Та же сборка клиента", "Допущенные аналитика, карта и отчёты")
    Container(papi, "REIP Application Public", "Та же кодовая база", "Разрешённые операции конкретного выпуска")
    ContainerDb(pdb, "Хранилище Public", "Отдельная БД и снимки", "Проверенные публикационные проекции")
}
Rel(user, rui, "Использует")
Rel(rui, rapi, "Локальный API")
Rel(rapi, rdb, "Фиксирует состояние")
Rel(rapi, art, "Использует зафиксированные версии")
Rel(rapi, compute, "Поручает разрешённое задание")
Rel(compute, rdb, "Координирует попытки и результат")
Rel(compute, art, "Читает вход, готовит новый артефакт")
Rel(rapi, papi, "Готовит пакет для одностороннего импорта издателем, без прямого вызова")
Rel(guest, pui, "Использует")
Rel(pui, papi, "Публичный API")
Rel(papi, pdb, "Выдаёт разрешённые проекции")
```

## 3. Component Diagram

```mermaid
C4Component
title REIP Application — компоненты Research
Container(ui, "Research UI", "React / TypeScript", "Действия исследователя")
ContainerDb(db, "Данные Research", "PostgreSQL / PostGIS и Parquet", "Правила доступа по версиям")
Container(worker, "Вычисление задания", "Дочерний процесс", "Ограниченные задачи")
Container_Boundary(api, "REIP Application") {
    Component(http, "Вход API", "Presentation", "Авторизация, валидация, версии и ответы")
    Component(gov, "Administration и публикация", "Application", "Допуски источников, выпуск и аудит")
    Component(acq, "Acquisition и Quality", "Application", "Адаптеры, приём, карантин и баланс")
    Component(reg, "Dataset и Registry", "Domain / Application", "Версии, объявления, связи и provenance")
    Component(ai, "AI Enrichment", "Application", "Модель, доказательство, проверка")
    Component(analysis, "GIS, Analytics и ML", "Application", "Метрики, слои и A/B")
    Component(output, "Overview, Monitoring и Reports", "Application", "Сводка, наблюдения и разрешённая выдача")
    Component(jobs, "Управление заданиями", "Application", "Запуск, попытка, контроль ресурса")
}
Rel(ui, http, "Запросы")
Rel(http, gov, "Проверяет допуск")
Rel(http, acq, "Задания приёма")
Rel(http, reg, "Данные и реестр")
Rel(http, ai, "Обогащение")
Rel(http, analysis, "Расчёты")
Rel(http, output, "Выдача")
Rel(acq, reg, "Формирует проверенную версию")
Rel(ai, reg, "Ссылается на вход и сохраняет утверждения")
Rel(analysis, reg, "Закрепляет версию входа")
Rel(output, analysis, "Получает показатели")
Rel(output, gov, "Проверяет выдачу")
Rel(acq, jobs, "Поручает длительную обработку")
Rel(ai, jobs, "Поручает пакет")
Rel(analysis, jobs, "Поручает эксперимент")
Rel(jobs, worker, "Запускает ограниченное вычисление")
Rel(reg, db, "Сохраняет метаданные и ссылки")
Rel(gov, db, "Права и выпуск")
Rel(worker, db, "Читает и фиксирует допустимый результат")
```

## 4. Data Flow Diagram

```mermaid
flowchart LR
  s["Разрешённый вход или исходный CSV ИТМО"] --> g{"Допуск источника"}
  g -->|Нет| blocked["Заблокировано с причиной"]
  g -->|Да| i["Профиль, разбор и порции"]
  i --> v["Валидация и учёт записей"]
  v --> q["Карантин, причины и локаторы"]
  v --> f["Staging, хэши и сверка"]
  f --> c{"Баланс и манифест проверены"}
  c -->|Нет| bad["Версия недоступна, сохранена причина"]
  c -->|Да| d["Зафиксированная версия"]
  d --> m["Реестр, метрики, исторические A и B"]
  d --> a["Допущенный текст и AI"]
  a --> r["Доказательство и проверка человеком"]
  r --> m
  m --> p{"Допуск выпуска"}
  p -->|Выбранные данные| public["Независимый снимок Public"]
```

## 5. Deployment Diagram

```mermaid
C4Deployment
title REIP — размещение Research и Public
Deployment_Node(local, "Локальный компьютер", "Windows") {
    Container(browser, "Исследовательский браузер", "Локальный UI", "Доступ по loopback")
    Container(app, "Research", "Нативный процесс API", "Общая сборка")
    Container(calc, "Вычисление", "Ограниченный локальный процесс", "По заданиям")
    ContainerDb(rstore, "Research DB и артефакты", "PostgreSQL / PostGIS и файлы", "Локальные данные")
}
Deployment_Node(host, "Отдельное размещение Public", "По отдельному согласованию") {
    Container(pubapp, "Public", "Отдельный runtime", "Та же сборка, отдельный режим")
    ContainerDb(pubdata, "Public store", "Допущенный снимок", "Отдельные учётные данные")
}
Deployment_Node(userhost, "Компьютер посетителя", "Браузер") {
    Container(pubui, "Публичный интерфейс", "HTTPS", "Чтение выпуска")
}
Rel(browser, app, "Запросы localhost")
Rel(app, calc, "Управляет задачей")
Rel(app, rstore, "Обращается локально")
Rel(calc, rstore, "Читает вход и готовит результат")
Rel(app, pubapp, "Одобренный пакет и манифест через отдельную передачу издателем")
Rel(pubui, pubapp, "HTTPS")
Rel(pubapp, pubdata, "Читает свой выпуск")
```

## 6. Security Boundaries

```mermaid
flowchart LR
  subgraph R["Research: локальная рабочая зона"]
    auth["Полномочия исследователя и допуск"]
    raw["Тексты, исходный набор и модели данных"]
    sec["Секреты Research"]
    gateway["Клиент разрешённого LLM-профиля"]
    review["Проверка полей и прав выпуска"]
    auth --> raw
    raw --> review
    sec -->|Ключ используется только для соединения| gateway
    raw -->|Только разрешённые поля| gateway
  end
  subgraph P["Public: независимая зона"]
    verify["Проверка манифеста и статуса выпуска"]
    snapshot["Снимок со своим пространством идентификаторов"]
    view["Поиск, карта, карточки и экспорт"]
    verify --> snapshot --> view
  end
  review -->|Разрешённая проекция без рабочих ссылок| verify
  guest["Посетитель"] --> view
  gateway -->|Разрешённый текст и схема| permit["Допущенный runtime или провайдер LLM"]
```

Public не имеет сетевого маршрута, роли БД или файлового доступа в Research. Пакет передаёт издатель. Отзыв меняет локальный статус выпуска в Public, инвалидирует кэш и блокирует последующую выдачу без обратного вызова в Research. [Security & Data Governance](../04_data_governance/Security-and-Data-Governance.md).

## 7. External Integration Diagram

```mermaid
flowchart TB
  g["Проверка полномочий, области и лимитов"] --> c["Контракт источника и декларация возможностей"]
  c --> av["Avito Adapter — допуск отсутствует"]
  c --> ci["CIAN Adapter — рыночный допуск отсутствует"]
  c --> csv["CSV Adapter — локальный файл"]
  c --> itmo["ITMO Adapter — контрольная ссылка без копии"]
  c --> e["External Provider Adapter — разрешённая партия"]
  c --> gis["GIS Adapter — локальный допущенный слой в MVP"]
  av -.->|После отдельного допуска| ea["Разрешённый канал Авито"]
  ci -.->|После отдельного допуска| ec["Разрешённый канал Циан"]
  csv --> v["Нормализация и контроль партий"]
  itmo --> v
  e --> v
  gis --> v
  av --> v
  ci --> v
  v --> ver["Версия данных, provenance и разрешённое применение"]
  ver --> llmp["Интерфейс одного рабочего LLM-профиля"]
  llmp --> local["Локальный runtime при выборе"]
  llmp --> ext["Облако только при правах передачи и бюджете"]
```

[Интеграции и управление заданиями](Data-Acquisition-Architecture.md), [отдельные диаграммы AI](../05_ai_ml/AI-Enrichment-Architecture.md), [развёртывание](Deployment-Architecture.md).
