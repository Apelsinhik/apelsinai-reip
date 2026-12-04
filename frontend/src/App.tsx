import { ActionButton, StatusBadge } from "./component-ui";
import { lazy, Suspense, useEffect, useState } from "react";
import { ApplicationShell, type NavigationGroup } from "./ApplicationShell";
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
    intro: "Импорт, проверка и анализ предложений жилой недвижимости.",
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
  { title: "Рабочая область", items: ["overview"] },
  { title: "Данные", items: ["sources", "datasets", "listings", "quality"] },
  { title: "Рынок", items: ["analytics", "monitoring"] },
  { title: "AI", items: ["ai", "semantic"] },
  { title: "Пространственный анализ", items: ["gis"] },
  { title: "Модели и исследования", items: ["features", "ml", "math"] },
  { title: "Документы", items: ["reports", "passports"] },
  { title: "Система", items: ["settings"] },
];

const versionScopedPages: Page[] = [
  "datasets",
  "listings",
  "quality",
  "analytics",
  "features",
];

function navigationGroups(search: string): NavigationGroup[] {
  const version = new URLSearchParams(search).get("version");
  return groups.map(({ title, items }) => ({
    title,
    items: items.map((id) => ({
      id,
      label: pages[id].title,
      icon: pages[id].icon,
      path: routes[id],
      href:
        version && versionScopedPages.includes(id)
          ? versionLink(routes[id], version)
          : routes[id],
    })),
  }));
}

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
        <ActionButton
          className="button button--secondary"
          type="button"
          onClick={refresh}
          disabled={connection.phase === "loading"}
        >
          <Icon name="refresh" size={17} />
          <span>Обновить</span>
        </ActionButton>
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
                <StatusBadge tone={tone}>{label}</StatusBadge>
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

function SettingsPage() {
  const status = useConnection();
  return (
    <div className="data-stack">
      <LocalServices {...status} />
      <DiagnosticDetails connection={status.connection} />
    </div>
  );
}

function OverviewPage() {
  return (
    <div className="data-stack">
      <OverviewDatasets />
      <section className="data-stack" aria-labelledby="overview-work-heading">
        <h2 id="overview-work-heading">Работа с недвижимостью</h2>
        <div className="task-grid">
          <a className="task-link" href={routes.sources}>
            <strong>Загрузить данные</strong>
            <span>Проверить источник и сопоставить поля CSV</span>
          </a>
          <a className="task-link" href={routes.listings}>
            <strong>Открыть реестр</strong>
            <span>Изучить характеристики, историю и источники записи</span>
          </a>
          <a className="task-link" href={routes.monitoring}>
            <strong>Посмотреть динамику</strong>
            <span>Сравнить наблюдения и цены предложения</span>
          </a>
          <a className="task-link" href={routes.reports}>
            <strong>Открыть отчёты</strong>
            <span>Просмотреть версии, ограничения и выгрузки</span>
          </a>
        </div>
      </section>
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
  return (
    <ApplicationShell
      groups={navigationGroups(window.location.search)}
      current={page}
      home={routes.overview}
      title={current?.title ?? "Страница не найдена"}
      intro={current?.intro}
    >
      {page === "overview" && <OverviewPage />}
      {page === "settings" && <SettingsPage />}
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
    </ApplicationShell>
  );
}
