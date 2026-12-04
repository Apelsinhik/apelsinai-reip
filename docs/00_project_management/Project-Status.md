# Статус проекта

| ID | Версия | Статус | Изменён |
|---|---|---|---|
| PM-STATUS | 0.8 | PHASE 05.1D · отдельный комплект для публичной истории | 2026-12-02 |

| Этап | Статус, установленный Product Owner |
|---|---|
| PHASE 00 | ACCEPTED |
| PHASE 00.1 | ACCEPTED WITH REMARKS |
| PHASE 01 | ACCEPTED WITH REMARKS |
| PHASE 02 | ACCEPTED WITH REMARKS как основа проектирования. Статусы отдельных требований сохранены в RTM. |
| PHASE 03.0 | ACCEPTED |
| PHASE 03.1 | ACCEPTED WITH CONDITIONS. Направления локального прототипа согласованы по DEC-18. Статусы отдельных ADR сохранены. |
| PHASE 04.0 | ACCEPTED WITH CONDITIONS, техническая приёмка по отчёту. |
| PHASE 04.1 | ACCEPTED WITH REMARKS, техническая приёмка по отчёту. Ручная пользовательская приёмка не проведена. |
| PHASE 04.2A | ACCEPTED по решению Product Owner. |
| PHASE 04.2B | ACCEPTED WITH CONDITIONS. Историческая совместимость Blocked по допуску. |
| PHASE 04.2C | ACCEPTED в пределах испытанной синтетической схемы. |
| PHASE 05.0 | ACCEPTED как исследовательский этап. Архитектура ADR-013 Proposed. |
| PHASE 05.1 | ACCEPTED AS RESEARCH BASELINE. Qwen3‑1.7B имеет Go для исследования и No-Go для продуктового AI Enrichment. [Измерения](../05_ai_ml/Inference-Benchmark-Report.md), [решение по модели](../05_ai_ml/Model-Selection-Recommendation.md). |
| PHASE 05.1B | ACCEPTED AS RESEARCH BASELINE. Go для baseline правил и исследования гибрида. No-Go для производственного Enrichment. [Сравнительный отчёт](../05_ai_ml/Comparative-LLM-Benchmark-Report.md). |
| PHASE 05.1C | Product Preview технически принят. Исходная Git-история закрыта для публикации по результату Security Gate. [Сценарий UAT](../07_release/Manual-UAT-Guide.md). |
| PHASE 05.1D | ACCEPTED по отчёту о публикации. Публичный baseline `57b5676d42b93916bfe932e1f610ee093a306748`. [Аудит](../04_data_governance/Public-Publication-Audit.md), [GitHub](https://github.com/Apelsinhik/apelsinai-reip). |
| PHASE 05.1E | Предварительный статический аудит выполнен. [Замечания](Product-Backlog.md#замечания-аудита). |
| PHASE 05.1F | ACCEPTED. [Отчёт](../07_release/Engineering-Consolidation-Report.md). |
| PHASE 05.2A | ACCEPTED AS EXPERIMENTAL VERTICAL SLICE. [Проверки](../07_release/Hybrid-AI-Integration-Report.md). |
| PHASE 05.3 | ACCEPTED AS ENGINEERING BASELINE. [Hardening](../07_release/AI-Hardening-Report.md). |
| PHASE 05.4 | ACCEPTED AS ENGINEERING BASELINE. [Benchmark](../05_ai_ml/Embedding-Benchmark-Report.md). |
| PHASE 06.0–06.2 | Инженерная реализация на отдельной ветке. Контрольные проверки и ограничения зафиксированы в отчёте. [Модель](../04_data_governance/Universal-Real-Estate-Data-Model.md). |
| PHASE 06.2H | Исходные запуски GitHub Actions подтверждены. Ротация исходного общего пароля остаётся открытой. [Отчёт](../07_release/CI-and-Diagnostic-Hardening-Report.md). |
| PHASE 07.0–07.1 | Локальный GIS-срез реализован. Приёмка Product Owner и ручная UAT открыты. [Карта и замеры](../07_release/Interactive-Property-Map-Report.md). |
| Product AI Enrichment | No-Go для эксплуатации. Требуются независимая разметка и допущенный реальный эталон. |
| Historical Dataset Integration | Blocked. Требуется подтверждённый допуск к историческому релизу. |
| Manual UAT | Open. Часть ручных сценариев выполнена по информации Product Owner. |

Оригиналы ИТМО хранятся в закрытом локальном исследовательском архиве. Общедоступный контекст самостоятельного исследования приведён в отчёте discovery. Статусы внешнего доступа, продуктовых уточнений и экспериментов ведутся отдельно. [Discovery](../01_discovery/PHASE-00-Audit.md), [Decision Log](Decision-Log.md), [Risk Register](Risk-Register.md), [реестр вопросов](Open-Issues-Register.md).

Локальные проверки используют отделённую синтетическую коллекцию. [Отчёт о реализации](../07_release/Implementation-Report.md), [протокол испытаний](../06_testing/Test-Execution-Report.md), [измерения](../06_testing/Performance-Baseline.md).

## История изменений

| Версия | Дата | Изменение |
|---|---|---|
| 0.1 | 2026-12-01 | Зафиксированы статусы принятых этапов и точка архитектурной приёмки. |
| 0.2 | 2026-12-01 | Зафиксированы решения владельца по PHASE 03 и техническая поставка PHASE 04. |
| 0.3 | 2026-12-01 | Зафиксированы техническая приёмка 04.0–04.1 и результаты 04.2. |
| 0.4 | 2026-12-01 | Зафиксированы принятие 04.2A/04.2B и передача результатов 04.2C/05.0. |
| 0.5 | 2026-12-01 | Зафиксированы принятие 04.2C и 05.0, результаты 05.1, статус исторического импорта и UAT. |
| 0.6 | 2026-12-02 | Зафиксировано принятие 05.1 как исследовательской базы. Добавлен статус 05.1B. |
| 0.7 | 2026-12-02 | Зафиксирован APELSINAI Product Preview, условия публикации GitHub и открытая ручная приёмка. |
| 0.8 | 2026-12-02 | Зафиксированы решения по 05.1B и 05.1C и согласование отдельной публичной истории в 05.1D. |

## PHASE 11 — системная приёмка

Проверены код e64b5a3, рабочая схема 0012, локальные Public и Native сборки, Golden Path и изолированное восстановление. Открыты решения владельца по Brand и функциональной UAT. Инженерное заключение **RELEASE BLOCKED**. PHASE 12 представлена проектом. [Готовность](../07_release/Phase-11-Release-Readiness-Matrix.md)
