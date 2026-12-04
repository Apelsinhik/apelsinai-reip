# APELSINAI — Real Estate Intelligence Platform

*AI-Powered Real Estate Analytics & Geospatial Intelligence*

[Документация на русском](README.ru.md) · [Local setup](#local-setup) · [Application screenshots](#application-screenshots) · [Manual acceptance](docs/07_release/Manual-UAT-Guide.md)

## Product overview

REIP is a desktop-first workspace for local real estate analysis in the APELSINAI ecosystem. It grew out of independent academic research at ITMO in 2023. The engineering preview takes a synthetic CSV from import and validation through a versioned registry and reproducible market analytics. State cadastral functions are outside the product scope.

The product vision combines auditable ingestion, geospatial analysis, and evidence-backed enrichment in a local research environment. The interface uses a graphite and white workspace with an orange accent. [Product vision](docs/00_project_management/Product-Vision.md), [development status](docs/00_project_management/Project-Status.md), [roadmap](docs/00_project_management/Project-Roadmap.md).

## Current development status

| Status | Scope |
|---|---|
| Implemented | Local service overview, synthetic CSV preview and column mapping, background import, dataset versions, listing registry, record details and provenance, data-quality reconciliation, market charts, and service diagnostics. |
| Research / Experimental | CPU inference, rule-based extraction, conditional LLM routing, evidence verification, and synthetic benchmarks. Candidates require human review. The research components run independently of the application interface. |
| Planned | Permissioned acquisition, real cadastral verification, advanced ML, and market monitoring. Avito and Cian are target sources subject to authorized access. |
| Blocked | Historical Dataset Integration requires confirmed access and processing rights. |
| Accepted | Phase 05.1B as a research baseline and the Phase 05.1C Product Preview at the technical gate. |
| Pending | Manual user acceptance, AI and market-quality acceptance, legacy credential rotation, and the project source license. The first release proposal is `v0.1.0-alpha.1`. The clean publication package has its own GitHub gate. |

Phase 05.1D established the public engineering baseline on GitHub. Development continues in the public workspace using reviewed branches. The original research history remains local. [Publication audit](docs/04_data_governance/Public-Publication-Audit.md), [development workflow](docs/00_project_management/Project-Roadmap.md#дальнейшая-разработка).

## Implemented features

- Attest a CSV as synthetic, preview its contents, map columns, track progress, and reuse a matching import for the same dataset.
- Inspect version profiles, accepted and quarantined rows, exact duplicates, source columns, and per-field provenance.
- Filter, sort, and page through records, then open the normalized values and original fields for a selected row.
- Calculate observed price, area, and room distributions from the selected imported version. Analytical figures include accepted synthetic asking prices.
- Check API, PostgreSQL, and storage readiness from the Overview and Settings screens.

## Application screenshots

The gallery uses captures of the local application in Microsoft Edge with synthetic data. The [manual acceptance guide](docs/07_release/Manual-UAT-Guide.md) explains how to reproduce the views.

![APELSINAI REIP overview with local service checks and the synthetic dataset](docs/assets/screenshots/overview.png)

| View | Capture |
|---|---|
| Overview | [Local services and dataset overview](docs/assets/screenshots/overview.png) |
| Data Acquisition | [Synthetic CSV upload](docs/assets/screenshots/data-acquisition.png) |
| CSV Import Preview | [Source rows and column mapping](docs/assets/screenshots/csv-import-preview.png) |
| Dataset Management | [Version profile and source](docs/assets/screenshots/datasets.png) |
| Property Registry | [Registry table and controls](docs/assets/screenshots/registry.png) |
| AI Enrichment | [Evidence conflicts and source review](docs/assets/screenshots/ai-hardening-review.png) |
| Semantic Search | [Filtered search](docs/assets/screenshots/semantic-search-filtered.png) · [Potential comparables](docs/assets/screenshots/semantic-search-analogs.png) |
| Property Record Details | [Normalized values, original fields, and provenance](docs/assets/screenshots/property-details.png) |
| Data Quality | [Reconciliation and issue counts](docs/assets/screenshots/data-quality.png) |
| Market Analytics | [Measures and distributions](docs/assets/screenshots/market-analytics.png) |
| Settings | [Local service diagnostics](docs/assets/screenshots/settings.png) |
| AI Enrichment | [Competing evidence](docs/assets/screenshots/ai-enrichment-conflict.png) · [Local Qwen result](docs/assets/screenshots/ai-enrichment-enhanced.png) · [Reviewed record](docs/assets/screenshots/ai-enrichment-reviewed-record.png) |

## System architecture and stack

The React and TypeScript frontend runs through Vite on loopback. A Python FastAPI backend validates input, executes jobs, and exposes OpenAPI. PostgreSQL stores access controls, dataset versions, jobs, and data lineage. The CSV pipeline writes normalized Polars batches to Parquet. DuckDB computes analytical reads, and ECharts displays the results.

```mermaid
flowchart LR
  U["React workspace"] --> A["FastAPI"]
  A --> P["PostgreSQL metadata"]
  A --> W["CSV import worker"]
  W --> F["Versioned Parquet"]
  A --> D["DuckDB analytics"]
  D --> F
```

[Architecture](docs/03_architecture/Solution-Architecture.md) · [Diagrams](docs/03_architecture/Architecture-Diagrams.md) · [API catalog](docs/03_architecture/API-Catalogue.md) · [Architecture decisions](docs/03_architecture/Architecture-Decision-Records.md)

## Local AI engine · research

**Semantic Search** uses a separate local CPU profile, multilingual-e5-small FP32 ONNX. Index up to 200 admitted synthetic descriptions per dataset version. Search in natural language, compare with a selected listing or find potential comparables using strict price, area, room, category and available region filters. [Installation](docs/07_release/Embedding-Installation-Guide.md), [user guide](docs/07_release/Semantic-Search-User-Guide.md), [measured benchmark](docs/05_ai_ml/Embedding-Benchmark-Report.md).

The review panel distinguishes checked text evidence, unresolved conflicts, operator selection, manual clarification and operator-recorded external verification. [Evidence hardening report](docs/07_release/AI-Hardening-Report.md).

The experimental **AI Enrichment** screen handles one to five synthetic apartment records. It shows rule-based proposals, optional on-demand local Qwen results, evidence spans and conflicts. Operator decisions are stored separately from the source fields. [User guide](docs/07_release/AI-User-Guide.md), [API](docs/03_architecture/AI-Enrichment-API.md), [integration results](docs/07_release/Hybrid-AI-Integration-Report.md).

Phase 05.1B compared Qwen3 1.7B, Qwen3 4B Instruct, deterministic rules and a hybrid on 24 held-out synthetic listings with 66 labeled values. Rules recovered 55 evidence-grounded values without LLM calls. The hybrid recovered 59 with 18 calls, with one incorrect candidate surviving validation. Evidence-backed review remains a research priority. Embedding model evaluation, GPU profiles, and cloud compute remain proposed. [Comparative benchmark](docs/05_ai_ml/Comparative-LLM-Benchmark-Report.md), [AI architecture](docs/05_ai_ml/Proposed-AI-Engine-Architecture.md), [model selection](docs/05_ai_ml/Model-Selection-Recommendation.md).

## Repository structure

| Path | Contents |
|---|---|
| [`backend/reip`](backend/reip/) | Local API, migrations, import jobs, registry, storage, and analytical service |
| [`frontend`](frontend/) | React workspace and Playwright scenario |
| [`tests`](tests/) | Python checks and synthetic fixtures |
| [`scripts`](scripts/) | Local PostgreSQL controls, demo generation, and bench utilities |
| [`docs`](docs/) | Architecture, requirements, benchmark reports, and release guides |

## Local setup

For the active Windows workspace, use [START_APELSINAI.bat](START_APELSINAI.bat), [STATUS_APELSINAI.bat](STATUS_APELSINAI.bat) and [STOP_APELSINAI.bat](STOP_APELSINAI.bat) after installing dependencies. The managed UI listens on `127.0.0.1:5174`, the API on `127.0.0.1:8001` and the dedicated database on `127.0.0.1:55436`. The legacy manual commands below use the original example ports. Follow a single profile per checkout. [One-click startup guide](docs/07_release/One-Click-Startup-Guide.md).

The verified local profile uses Windows x64 with PowerShell, Python 3.12, PostgreSQL 16, and Microsoft Edge. The frontend requires Node.js 20 from 20.19 onward, or 22.12 and newer. A development session uses ports 55432 for the dedicated database, 8000 for the API, and 5173 for the UI. Keep enough space for dependency caches, local imports, and Parquet outputs. The Python and Node dependencies are pinned by their lock files.

Run these commands in PowerShell from the repository root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --cache-dir .\.pip-cache -r .\backend\requirements.lock
npm.cmd --prefix .\frontend ci --ignore-scripts --no-audit --no-fund --cache .\frontend\.npm-cache
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Local-Postgres.ps1 -Action Start
.\.venv\Scripts\python.exe -m backend.reip.cli migrate
```

The start script initializes a dedicated local cluster, local application and test databases, and a local `.env` on first use. With a nondefault PostgreSQL installation, supply its bin directory via `-PgBin`. An independently configured local cluster can use the settings in [`.env.example`](.env.example). [Environment guide](docs/07_release/Development-Environment-Guide.md), [startup guide](docs/07_release/Local-Startup-Guide.md).

Start the API and frontend in separate terminals from the repository root.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.reip.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
npm.cmd --prefix .\frontend run dev
```

| Local surface | Address |
|---|---|
| Application | [127.0.0.1:5173](http://127.0.0.1:5173/) |
| API base | `http://127.0.0.1:8000/` |
| API docs | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| Health | [127.0.0.1:8000/healthz](http://127.0.0.1:8000/healthz) |
| Readiness | [127.0.0.1:8000/readyz](http://127.0.0.1:8000/readyz) |

Readiness should report `ready` with database and storage both `ok`. The API contract lists the available endpoints under `/api/v1/research`. Stop the API and Vite with `Ctrl+C` in their terminals, then stop the dedicated database. Restart with the startup commands above.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Local-Postgres.ps1 -Action Stop
```

## Synthetic demo dataset

Import [`apelsinai_demo.csv`](tests/fixtures/synthetic/apelsinai_demo.csv) through Data Acquisition. The 1,200 rows include five exact duplicates and five invalid price or area records. The expected balance is 1,190 accepted, five quarantined, and five excluded. Recreate the checked-in fixture with `python -m scripts.generate_preview_csv` from the repository root using the local virtual environment. A smaller smoke fixture is available at [`small_valid.csv`](tests/fixtures/synthetic/small_valid.csv). The normal import UI supports synthetic CSV files up to 16 MiB and 10,000 logical records. [Manual acceptance guide](docs/07_release/Manual-UAT-Guide.md).

## Testing

Start the dedicated PostgreSQL cluster before running integration tests. Pytest reads `REIP_TEST_DATABASE_URL` from the local configuration. For Playwright, start a separate loopback session on the application ports with the API process configured to use the test connection from `REIP_TEST_DATABASE_URL` as its `REIP_DATABASE_URL`. Set `REIP_DATA_DIR` to a dedicated directory such as `data/e2e`, then run migrations and start the API in that terminal. Start Vite separately. [Testing strategy](docs/06_testing/Testing-Strategy.md).

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend tests scripts
.\.venv\Scripts\python.exe -m ruff format --check backend tests scripts
npm.cmd --prefix .\frontend run typecheck
npm.cmd --prefix .\frontend run format:check
npm.cmd --prefix .\frontend run build
npm.cmd --prefix .\frontend run test:e2e
```

[Recorded test results](docs/06_testing/Test-Execution-Report.md) · [Manual UAT](docs/07_release/Manual-UAT-Guide.md)

## Performance benchmarks

The 10,000-row synthetic application baseline measured 1.412 seconds between import submission and the observed committed state. A separate engineering run of the streaming historical adapter on one million synthetic records took 369.730 seconds from input open to commit, with 999,998 accepted, one quarantined, and one excluded duplicate. These are measurements from specific local runs. The one-million-row path is separate from the ordinary import screen. [Application baseline](docs/06_testing/Performance-Baseline.md), [large-dataset benchmark](docs/06_testing/Large-Dataset-Benchmark-Report.md), [AI performance](docs/05_ai_ml/Performance-Comparison.md).

## Security, data governance, and limitations

The preview is designed for local operation over loopback. It uses synthetic inputs, preserves source and mapping information, and carries explicit data permissions. Local credentials, model weights, databases, historical sources, user uploads and backups are excluded from the publication package. Market charts reflect the selected test dataset. [Data governance](docs/04_data_governance/Security-and-Data-Governance.md), [historical source status](docs/04_data_governance/Historical-Dataset-Integration-Report.md), [publication audit](docs/04_data_governance/Public-Publication-Audit.md), [open issues](docs/00_project_management/Open-Issues-Register.md).

## Third-party dependencies and license status

Python and JavaScript package versions are recorded in [`backend/requirements.lock`](backend/requirements.lock) and [`frontend/package-lock.json`](frontend/package-lock.json). Core packages include FastAPI, Pydantic, DuckDB, Polars, React and Vite under MIT, ECharts, TypeScript and Playwright under Apache 2.0, and Psycopg under LGPL 3.0 only. The package distributions carry their own license notices. The experimental model and runtime sources and applicable licenses are identified in the [model manifest](docs/05_ai_ml/Model-Manifest.md). A public source license for REIP is pending Product Owner approval.

[Proposed release notes](docs/07_release/Proposed-Release-Notes.md) · [Project decisions](docs/00_project_management/Decision-Log.md) · [Requirements traceability](docs/02_requirements/RTM.md)

## PHASE 06 multi-property preview

The local workspace supports apartments, residential houses and land parcels from typed or mixed CSV files. The registry and market view use the selected property type. Land area is stored in square metres and can be entered in square metres, sotkas or hectares. Admitted user CSVs follow a separate local processing policy. [User guide](docs/07_release/Multi-Property-User-Guide.md) · [Data model](docs/04_data_governance/Universal-Real-Estate-Data-Model.md) · [Source admission](docs/04_data_governance/Real-Data-Import-Governance.md) · [Results and screenshots](docs/07_release/Multi-Property-Implementation-Report.md).

## GIS Studio · PHASE 07.0–07.1

The local Research Edition maps apartments, houses and land parcels from an admitted dataset. An isolated PostgreSQL 16 and PostGIS profile serves viewport-limited GeoJSON to MapLibre. Listing coordinates and imported synthetic contours retain separate provenance and verification statuses. The local map loads its own style and assets. [Installation and recovery](docs/07_release/PostGIS-Installation-and-Migration-Guide.md) · [GIS user guide](docs/07_release/GIS-User-Guide.md) · [Measurements and screenshots](docs/07_release/Interactive-Property-Map-Report.md).

### GIS layers, cadastral review and Heatmap Studio

GIS Studio manages local GeoJSON layers, explainable cadastral candidates and operator review history, and PostGIS density and price maps. The demonstration uses authored synthetic geometries. [GIS analysis user guide](docs/07_release/GIS-Analysis-User-Guide.md) · [Aggregation method](docs/07_release/Spatial-Aggregation-Methodology.md) · [Performance](docs/07_release/GIS-Performance-Report.md).

### Offline basemap and Spatial Analytics Studio

The Saint Petersburg pilot serves a local OpenStreetMap / Protomaps PMTiles extract with Cyrillic labels and attribution. Spatial selection, geodesic buffers, infrastructure analysis, and versioned feature records share the existing GIS Studio. [Offline setup](docs/07_release/Offline-Basemap-Guide.md) · [Spatial methods and checks](docs/07_release/Spatial-Analytics-Report.md).

## Research Studio and Machine Learning Lab

Feature Engineering Studio publishes immutable analytical versions in local Parquet with a checksum and lineage manifest. The lab runs CPU-only K-Means, Dummy, Linear and Ridge on synthetic apartments, houses and land parcels. It saves experiment metrics and model manifests and compares regressors on identical grouped splits. [User guide](docs/07_release/ML-User-Guide.md) · [Feature dataset screenshot](docs/assets/screenshots/phase081-feature-dataset.png) · [Regression screenshot](docs/assets/screenshots/phase082-ridge.png)

## Mathematical Model Builder

The local Research Edition supports fixed-version formulas, weighted indices, adjustments, scenarios and one-factor sensitivity. It uses admitted Feature Datasets, the shared compute queue and reproducible Parquet results. [User guide](docs/07_release/Mathematical-Model-Builder-User-Guide.md) · [Engineering report](docs/07_release/Mathematical-Model-Builder-Report.md)

## PHASE 08.3H · Working workspace

The local workspace uses schema 0010 and passes readiness at [127.0.0.1:5174](http://127.0.0.1:5174/). An isolated restore checked 20 dataset versions and 13,027 rows. The single-corpus synthetic Golden Path used existing ML experiments and produced a 1.00 → 1.20 scenario result. Manual acceptance and the release decision remain open. [Workspace verification](docs/07_release/Unified-Workspace-Acceptance-Report.md) · [Golden Path](docs/07_release/Full-System-Golden-Path-Report.md) · [Real Data Pilot plan](docs/07_release/Real-Data-Pilot-Plan.md)

## PHASE 09.0–09.1 · Monitoring and research documents

The isolated Phase 09 workspace adds observation histories, a comparable asking-price index, temporal GIS comparisons, versioned reports, and analytical passports for apartments, houses and land. The demonstration uses authored synthetic observations. During the Phase 09 demonstration, the working workspace still used schema 0010. [Monitoring guide](docs/07_release/Market-Monitoring-User-Guide.md) · [Passport guide](docs/07_release/Analytical-Property-Passport-User-Guide.md)

## PHASE 09H · Main local workspace

The consolidated [workspace on 5174](http://127.0.0.1:5174/) uses schema 0012. Monitoring, reporting and property passports work with the previous synthetic study and its admitted follow-up. Local inference ran once under the approved memory guard. Manual UAT and independent market evaluation remain open. [Consolidation](docs/07_release/Phase-09-Engineering-Consolidation-Report.md) · [Extended Golden Path](docs/07_release/Extended-Golden-Path-Report.md)

## Phase 10.0–10.1 · APELSINAI integration audit

The current React/Vite interface has a desktop, tablet and mobile Before baseline. The audit records the compatibility checks and asset approvals needed for a future BM-01 implementation. Phase 10.2 requires a separate decision.

- [Starter Kit audit](docs/03_architecture/APELSINAI-Starter-Kit-Audit.md)
- [Brownfield gap analysis](docs/03_architecture/Brownfield-Integration-Gap-Analysis.md)
- [Visual baseline](docs/06_testing/Visual-Regression-Baseline.md)
- [Implementation plan](docs/07_release/Phase-10-Implementation-Plan.md)

## Phase 10.2–10.4 · Local Native application

The same React/Vite application ships an independent neutral public build and an authorized local BM-01 Native profile. The Native profile uses the original APELSINAI identity, local Manrope, pinned tokens and an adapted application shell. Existing URLs, analytical results and the 0012 database remain the working baseline.

- [Native Brand integration](docs/07_release/Native-Brand-Integration-Report.md)
- [Public and Native build instructions](docs/03_architecture/Public-Private-Build-Architecture.md)
- [Visual regression and visual acceptance](docs/06_testing/Phase-10-Visual-Regression-Report.md)

## Brownfield component and analytics integration

PHASE 10.5–10.6 integrates locally authorized Native UI components, analytical themes for ECharts and MapLibre, and the `reip-native-2` print presentation. Executive, Full and Custom passports refer to the same saved version and checksum. The public edition builds independently. The local profile remains BM-01 Level 2 pending owner visual acceptance and the full brand and accessibility audits.

[Integration matrix](docs/03_architecture/Component-Integration-Matrix.md) · [Acceptance plan](docs/07_release/Phase-10.7-10.9-Acceptance-Plan.md)

## Brand acceptance engineering evidence

PHASE 10.7–10.9 adds a Public CI brand gate and a local Native gate tied to the production build. Local reip-native-3 documents keep the saved source checksum and improve technical labels. The owner package is Ready with Remarks at BM-01 Level 2. [Owner acceptance package](docs/07_release/Unified-Brand-Acceptance-Package.md)

## System acceptance — PHASE 11

The application baseline e64b5a3 was verified for the first local demonstration on authored synthetic data. The branch adds system acceptance evidence and the draft release package. Engineering status is **RELEASE BLOCKED** while the legacy credential incident remains open. The owner can review the Native experience and run the separate functional UAT protocol before making a release decision.

[System test report](docs/06_testing/Phase-11-System-Testing-Report.md) · [Release readiness](docs/07_release/Phase-11-Release-Readiness-Matrix.md) · [Owner Brand Acceptance](docs/07_release/Phase-11-Owner-Brand-Acceptance-Package.md) · [Manual UAT](docs/07_release/Phase-11-Manual-UAT-Protocol.md)
