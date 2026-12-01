# APELSINAI REIP — First Public Engineering Preview

**Proposed version** `v0.1.0-alpha.1`

**Status** Release proposal. The 05.1C Product Preview received technical acceptance. Manual Product Owner acceptance remains open.

## Implemented features

The preview supports a local workflow from synthetic CSV to calculated market views. It includes source attestation, CSV preview, column mapping, import progress, a versioned dataset catalog, listing details, quality reconciliation, filtered and paginated registry views, and price, area, and room distributions. Overview and Settings present live checks for the loopback API, PostgreSQL, and file storage. [Application captures](../../README.md#application-screenshots), [manual UAT](Manual-UAT-Guide.md).

## Research components

The separate local AI research suite compares 1.7B and 4B Qwen CPU inference, deterministic rules, and conditional hybrid extraction. On 24 held-out synthetic listings with 66 labeled values, rules yielded 55 evidence-grounded values, while the hybrid yielded 59 from 18 model calls. A conflicting year survived hybrid validation. The application UI exposes the implemented data workflow, and the AI candidates remain subject to human review in the research track. [Comparison](../05_ai_ml/Comparative-LLM-Benchmark-Report.md), [model selection](../05_ai_ml/Model-Selection-Recommendation.md).

## Performance results

The synthetic 10,000-row app baseline reached the observed committed state in 1.412 seconds after import submission. A dedicated streaming adapter benchmark opened and committed a separate one-million-row synthetic input in 369.730 seconds. The large run accepted 999,998 rows, quarantined one, and excluded one duplicate. Results describe the measured local profiles and datasets. [Application baseline](../06_testing/Performance-Baseline.md), [large run](../06_testing/Large-Dataset-Benchmark-Report.md), [AI timings](../05_ai_ml/Performance-Comparison.md).

## Verification

The 05.1C regression passed 57 pytest tests and 1 Playwright scenario in Microsoft Edge using the dedicated test database. Ruff, TypeScript, Prettier, and the production Vite build passed. Manual Product Owner acceptance remains pending. [Test execution report](../06_testing/Test-Execution-Report.md).

The local preview returned HTTP 200 for the UI on port 5173 and for `/docs`, `/openapi.json`, `/healthz`, `/readyz`, and the versioned datasets endpoint on port 8000. Readiness reported `ready`, with PostgreSQL and storage `ok`. OpenAPI described 14 paths. [Manual UAT](Manual-UAT-Guide.md).

The demo import reconciled all 1,200 input records. It accepted 1,190, quarantined five, and excluded five exact duplicates. The calculated median synthetic asking price was 12,365,500 ₽. The Edge preview checks also verified reused import versions and rejection of duplicate CSV headers. [Demo fixture](../../tests/fixtures/synthetic/apelsinai_demo.csv).

## Known limitations

- Up to 16 MiB and 10,000 logical records in the synthetic CSV import UI.
- Local native Windows profile with PostgreSQL, API, and Vite bound to loopback. The preview reflects the supplied synthetic observations.
- Historical data integration is blocked pending permission. Avito and Cian acquisition depends on authorized access.
- GIS, machine learning, Feature Engineering Studio, and Mathematical Model Builder are roadmapped. The Settings screen offers local diagnostics.
- Phase 05.1D authorizes a separate public history with its own verified author identity, destination and publication checks. The project source license remains pending. [Publication audit](../04_data_governance/Public-Publication-Audit.md), [open issues](../00_project_management/Open-Issues-Register.md).

## Installation

Use the pinned Python and frontend dependencies with Windows x64, Python 3.12, Node.js, and PostgreSQL 16. Start the dedicated local database, migrate the schema, then start FastAPI and Vite. Open [the local application](http://127.0.0.1:5173/) and use the synthetic demo. [Installation commands](../../README.md#local-setup), [startup guide](Local-Startup-Guide.md), [UAT instructions](Manual-UAT-Guide.md).

## Upcoming development

Complete Product Owner UAT before an official release. The proposed next research work includes evidence checks across competing claims, independent evaluation of embedding-based search, and a narrowly triggered hybrid path. GIS and authorized source ingestion stay on the product roadmap. [Proposed development workflow](../00_project_management/Project-Roadmap.md#предложение-по-дальнейшей-разработке), [requirements traceability](../02_requirements/RTM.md).
