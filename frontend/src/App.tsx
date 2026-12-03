import { lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { checkConnection, type ConnectionSnapshot } from "./api";
import AIEnrichment from "./AIEnrichment";
import {
  DataQuality,
  DatasetProfile,
  OverviewDatasets,
  VersionScope,
  versionLink,
} from "./Datasets";
import { Icon, type IconName } from "./icons";
import ImportPage from "./ImportPage";
import Registry from "./Registry";
import SemanticSearch from "./SemanticSearch";

const MarketAnalytics = lazy(() => import("./MarketAnalytics"));
const GisStudio = lazy(() => import("./GisStudio"));
const FeatureStudio = lazy(() => import("./FeatureStudio"));
const MachineLearningLab = lazy(() => import("./MachineLearningLab"));
const MathBuilder = lazy(() => import("./MathBuilder"));
const MarketMonitoring = lazy(() => import("./MarketMonitoring"));
const ReportingCenter = lazy(() => import("./ReportingCenter"));

const routes = {
  overview: "/research/overview",
  sources: "/research/sources",
  datasets: "/research/datasets",
  listings: "/research/listings",
  ai: "/research/ai",
  semantic: "/research/semantic",
  quality: "/research/quality",
  analytics: "/research/analytics",
  monitoring: "/research/monitoring",
  reports: "/research/reports",
  passports: "/research/passports",
  gis: "/research/gis",
  features: "/research/features",
  ml: "/research/ml",
  math: "/research/math",
  settings: "/research/admin/access",
} as const;

type Page = keyof typeof routes;

const pages: Record<Page, { title: string; intro: string; icon: IconName }> = {
  overview: {
    title: "Обзор",
    intro: "Состояние локальных сервисов и переход к работе с данными.",
    icon: "overview",
  },
  sources: {
    title: "Источники данных",
    intro: "Выберите, откуда загрузить данные для исследования.",
    icon: "source",
  },
  datasets: {
    title: "Наборы данных",
    intro: "Управление импортированными наборами и их версиями.",
    icon: "dataset",
  },
  listings: {
    title: "Реестр объявлений",
    intro: "Записи и исходные поля выбранной версии набора данных.",
    icon: "registry",
  },
  ai: {
    title: "AI Enrichment",
    intro:
      "Извлечение характеристик квартир, домов и участков с ручной проверкой доказательств.",
    icon: "registry",
  },
  semantic: {
    title: "Семантический поиск",
    intro:
      "Локальный поиск по описаниям, типу недвижимости и структурированным фильтрам.",
    icon: "registry",
  },
  quality: {
    title: "Качество данных",
    intro: "Результаты проверок и ошибки строк выбранной версии.",
    icon: "quality",
  },
  analytics: {
    title: "Аналитика рынка",
    intro: "Показатели рынка по выбранной версии набора данных.",
    icon: "analytics",
  },
  monitoring: {
    title: "Мониторинг рынка",
    intro: "Наблюдения, история объявлений и динамика цен предложения.",
    icon: "analytics",
  },
  reports: {
    title: "Центр аналитической отчётности",
    intro: "Предпросмотр, сохранённые версии и разрешённый экспорт.",
    icon: "dataset",
  },
  passports: {
    title: "Аналитический паспорт недвижимости",
    intro:
      "Характеристики записи, история, расчёты и подтверждающие источники.",
    icon: "registry",
  },
  gis: {
    title: "GIS Studio — Карта недвижимости",
    intro:
      "Объявления и допущенные слои выбранной версии. Координаты показаны в WGS84.",
    icon: "analytics",
  },
  features: {
    title: "Feature Engineering Studio",
    intro: "Признаки, формулы и воспроизводимые аналитические наборы.",
    icon: "dataset",
  },
  ml: {
    title: "Machine Learning Lab",
    intro:
      "Локальные эксперименты на синтетических данных и сравнение результатов.",
    icon: "analytics",
  },
  math: {
    title: "Конструктор математических моделей",
    intro: "Формулы, индексы, сценарии и анализ чувствительности.",
    icon: "analytics",
  },
  settings: {
    title: "Настройки",
    intro: "Диагностика сервисов локальной исследовательской среды.",
    icon: "settings",
  },
};

const groups: { title: string; items: Page[] }[] = [
  {
    title: "Рабочая область",
    items: ["overview", "analytics", "monitoring", "gis"],
  },
  { title: "Исследования", items: ["features", "ml", "math"] },
  { title: "Документы", items: ["reports", "passports"] },
  {
    title: "Данные",
    items: ["sources", "datasets", "listings", "quality", "ai", "semantic"],
  },
];

type Connection =
  { phase: "loading" } | { phase: "checked"; snapshot: ConnectionSnapshot };
type Tone = "success" | "warning" | "error" | "neutral";

type Indicator = {
  title: string;
  label: string;
  tone: Tone;
  detail: string;
  icon: IconName;
};

function integrationStatus(value: string | undefined) {
  if (value === "ok") return { label: "Готово", tone: "success" } as const;
  if (value === "unconfigured") {
    return { label: "Без конфигурации", tone: "warning" } as const;
  }
  if (value === "unavailable") {
    return { label: "Недоступно", tone: "error" } as const;
  }
  return { label: "Статус неизвестен", tone: "neutral" } as const;
}

function indicators(connection: Connection): Indicator[] {
  const snapshot =
    connection.phase === "checked" ? connection.snapshot : undefined;
  const loading = { label: "Проверяем", tone: "neutral" } as const;
  const apiStatus = snapshot?.backend.available
    ? ({ label: "На связи", tone: "success" } as const)
    : ({ label: "Нет ответа API", tone: "error" } as const);

  return [
    {
      title: "API платформы",
      detail: snapshot?.version ? `Версия ${snapshot.version}` : "/healthz",
      icon: "api",
      ...(snapshot ? apiStatus : loading),
    },
    {
      title: "PostgreSQL",
      detail: "База данных Research Edition",
      icon: "dataset",
      ...(snapshot ? integrationStatus(snapshot.readiness.database) : loading),
    },
    {
      title: "Локальное хранилище",
      detail: "Рабочие файлы и загрузки",
      icon: "storage",
      ...(snapshot ? integrationStatus(snapshot.readiness.storage) : loading),
    },
  ];
}

function useConnection() {
  const [connection, setConnection] = useState<Connection>({
    phase: "loading",
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const timeout = window.setTimeout(() => controller.abort(), 5000);

    void checkConnection(controller.signal).then((snapshot) => {
      window.clearTimeout(timeout);
      if (active) setConnection({ phase: "checked", snapshot });
    });
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [attempt]);

  return {
    connection,
    refresh() {
      setConnection({ phase: "loading" });
      setAttempt((value) => value + 1);
    },
  };
}

function SideLink({
  page,
  selected,
}: {
  page: Page;
  selected: Page | undefined;
}) {
  const { title, icon } = pages[page];
  const version = new URLSearchParams(window.location.search).get("version");
  const href =
    version &&
    (page === "datasets" ||
      page === "listings" ||
      page === "quality" ||
      page === "analytics" ||
      page === "features")
      ? versionLink(routes[page], version)
      : routes[page];
  return (
    <a
      className="nav-link"
      href={href}
      aria-current={page === selected ? "page" : undefined}
    >
      <Icon name={icon} size={19} />
      <span>{title}</span>
    </a>
  );
}

function Shell({
  page,
  children,
}: {
  page: Page | undefined;
  children: ReactNode;
}) {
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Перейти к содержимому
      </a>
      <aside className="sidebar">
        <a
          className="brand"
          href={routes.overview}
          aria-label="APELSINAI REIP · Обзор"
        >
          <span className="brand-icon">
            <Icon name="brand" size={25} />
          </span>
          <span>
            <strong>APELSINAI</strong>
            <small>REIP · Research Edition</small>
          </span>
        </a>
        <nav className="navigation" aria-label="Основная навигация">
          {groups.map((group) => (
            <div className="nav-group" key={group.title}>
              <p>{group.title}</p>
              {group.items.map((item) => (
                <SideLink key={item} page={item} selected={page} />
              ))}
            </div>
          ))}
          <div className="nav-bottom">
            <SideLink page="settings" selected={page} />
          </div>
        </nav>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            <a href={routes.overview}>Research</a>
            <Icon name="chevron" size={12} />
            <span>{page ? pages[page].title : "Страница не найдена"}</span>
          </div>
          <span className="environment">
            <span aria-hidden="true" />
            Локальная среда
          </span>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}

function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`badge badge--${tone}`}>
      <span aria-hidden="true" />
      {children}
    </span>
  );
}

function LocalServices({
  connection,
  refresh,
}: ReturnType<typeof useConnection>) {
  const snapshot =
    connection.phase === "checked" ? connection.snapshot : undefined;
  const readiness = snapshot?.readiness;
  return (
    <section aria-labelledby="services-heading" className="services">
      <div className="section-heading">
        <h2 id="services-heading">Локальные сервисы</h2>
        <button
          className="button button--secondary"
          type="button"
          onClick={refresh}
          disabled={connection.phase === "loading"}
        >
          <Icon name="refresh" size={17} />
          <span>Обновить</span>
        </button>
      </div>
      <div aria-live="polite" aria-busy={connection.phase === "loading"}>
        <div className="status-grid">
          {indicators(connection).map(
            ({ title, label, tone, detail, icon }) => (
              <div className="card status-card" key={title}>
                <span className="tile-icon">
                  <Icon name={icon} size={21} />
                </span>
                <h3>{title}</h3>
                <p>{detail}</p>
                <Badge tone={tone}>{label}</Badge>
              </div>
            ),
          )}
        </div>
        <div className="service-note">
          <Icon name="info" size={18} />
          <span>
            {readiness?.state === "ready"
              ? "Сервисы готовы к работе."
              : readiness?.state === "not_ready"
                ? "API сообщает, что среда ещё не готова. Проверьте статусы базы данных и хранилища."
                : snapshot
                  ? "Не удалось получить статус готовности от API. Проверьте, запущен ли локальный сервер."
                  : "Проверяем доступность API, базы данных и хранилища."}
          </span>
          {snapshot && (
            <time dateTime={snapshot.checkedAt.toISOString()}>
              {new Intl.DateTimeFormat("ru-RU", { timeStyle: "medium" }).format(
                snapshot.checkedAt,
              )}
            </time>
          )}
        </div>
      </div>
    </section>
  );
}

function EmptyPanel({
  icon,
  title,
  description,
  action,
  href,
}: {
  icon: IconName;
  title: string;
  description: string;
  action: string;
  href: string;
}) {
  return (
    <section className="card empty-panel">
      <span className="tile-icon tile-icon--large">
        <Icon name={icon} size={27} />
      </span>
      <h2>{title}</h2>
      <p>{description}</p>
      <a className="button button--primary" href={href}>
        {action}
        <Icon name="chevron" size={15} />
      </a>
    </section>
  );
}

function DiagnosticDetails({ connection }: { connection: Connection }) {
  const snapshot =
    connection.phase === "checked" ? connection.snapshot : undefined;
  return (
    <section className="card diagnostic-panel">
      <h2>Диагностика API</h2>
      <dl>
        <div>
          <dt>Проверка доступности</dt>
          <dd>
            <code>/healthz</code>
            {snapshot?.backend.httpStatus && (
              <span>HTTP {snapshot.backend.httpStatus}</span>
            )}
          </dd>
        </div>
        <div>
          <dt>Проверка готовности</dt>
          <dd>
            <code>/readyz</code>
            {snapshot?.readiness.httpStatus && (
              <span>HTTP {snapshot.readiness.httpStatus}</span>
            )}
          </dd>
        </div>
        {snapshot?.readiness.requestId && (
          <div>
            <dt>Идентификатор запроса</dt>
            <dd>
              <code>{snapshot.readiness.requestId}</code>
            </dd>
          </div>
        )}
      </dl>
      <a className="button button--secondary" href="/openapi.json">
        Контракт API (OpenAPI)
      </a>
    </section>
  );
}

function StatusPage({ page }: { page: "overview" | "settings" }) {
  const status = useConnection();
  return (
    <div className="data-stack">
      <LocalServices {...status} />
      {page === "settings" ? (
        <DiagnosticDetails connection={status.connection} />
      ) : (
        <OverviewDatasets />
      )}
    </div>
  );
}

export default function App() {
  const path = window.location.pathname.replace(/\/$/, "");
  const page =
    path === "" || path === "/research"
      ? "overview"
      : (Object.keys(routes) as Page[]).find((key) => routes[key] === path);
  const current = page ? pages[page] : undefined;
  useEffect(() => {
    document.title = `${current?.title ?? "Страница не найдена"} · APELSINAI REIP`;
  }, [current]);

  return (
    <Shell page={page}>
      <div className="page-heading">
        <h1>{current?.title ?? "Страница не найдена"}</h1>
        {current && <p>{current.intro}</p>}
      </div>
      {(page === "overview" || page === "settings") && (
        <StatusPage page={page} />
      )}
      {page === "sources" && <ImportPage />}
      {page === "math" && (
        <Suspense
          fallback={
            <p className="notice" role="status">
              Загружаем конструктор…
            </p>
          }
        >
          <MathBuilder />
        </Suspense>
      )}
      {page === "ml" && (
        <Suspense
          fallback={
            <p className="notice" role="status">
              Загружаем лабораторию…
            </p>
          }
        >
          <MachineLearningLab />
        </Suspense>
      )}
      {page === "features" && (
        <VersionScope mode="scoped">
          {(dataset) =>
            dataset.dataset_class === "historical" ? (
              <p className="notice">
                Выберите допущенную версию для локального анализа.
              </p>
            ) : (
              <Suspense
                fallback={
                  <p className="notice" role="status">
                    Загружаем каталог…
                  </p>
                }
              >
                <FeatureStudio
                  key={dataset.dataset_version_id}
                  version={dataset.dataset_version_id}
                />
              </Suspense>
            )
          }
        </VersionScope>
      )}
      {page === "datasets" && (
        <VersionScope mode="datasets">
          {(dataset) => <DatasetProfile version={dataset.dataset_version_id} />}
        </VersionScope>
      )}
      {page === "monitoring" && (
        <Suspense fallback={<p className="notice">Загружаем мониторинг…</p>}>
          <MarketMonitoring />
        </Suspense>
      )}
      {(page === "reports" || page === "passports") && (
        <Suspense fallback={<p className="notice">Загружаем документы…</p>}>
          <ReportingCenter key={page} passport={page === "passports"} />
        </Suspense>
      )}
      {(page === "listings" ||
        page === "quality" ||
        page === "analytics" ||
        page === "gis" ||
        page === "ai" ||
        page === "semantic") && (
        <VersionScope mode="scoped">
          {(dataset) => {
            const version = dataset.dataset_version_id;
            if (page === "listings")
              return <Registry key={version} version={version} />;
            if (page === "quality") return <DataQuality version={version} />;
            if (page === "gis")
              return (
                <Suspense
                  fallback={
                    <p className="notice" role="status">
                      Загружаем карту…
                    </p>
                  }
                >
                  <GisStudio
                    key={version}
                    version={version}
                    synthetic={dataset.dataset_class === "synthetic"}
                  />
                </Suspense>
              );
            if (page === "semantic")
              return dataset.dataset_class !== "historical" ? (
                <SemanticSearch key={version} version={version} />
              ) : (
                <p className="notice">
                  Поиск доступен для наборов с допуском к локальной обработке.
                </p>
              );
            if (page === "ai")
              return dataset.dataset_class !== "historical" ? (
                <AIEnrichment key={version} version={version} />
              ) : (
                <p className="notice">
                  AI Enrichment доступен для наборов с допуском к локальной
                  обработке.
                </p>
              );
            return (
              <Suspense
                fallback={
                  <p className="notice" role="status">
                    Загружаем графики…
                  </p>
                }
              >
                <MarketAnalytics version={version} />
              </Suspense>
            );
          }}
        </VersionScope>
      )}
      {!page && (
        <EmptyPanel
          icon="info"
          title="Проверьте адрес"
          description="Перейдите в обзор, чтобы открыть нужный раздел."
          action="В обзор"
          href={routes.overview}
        />
      )}
    </Shell>
  );
}
