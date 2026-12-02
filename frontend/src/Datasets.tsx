import { useCallback, type ReactNode } from "react";
import {
  DataTable,
  DataView,
  InfoList,
  Metrics,
  Panel,
  useApi,
} from "./data-ui";
import { Icon } from "./icons";
import {
  dateTime,
  fieldLabels,
  number,
  propertyLabels,
  research,
  type Dataset,
  type Field,
  type PropertyType,
} from "./research";

const datasetsPath = "/research/datasets";
const sourcesPath = "/research/sources";
export const versionLink = (path: string, version: string) =>
  `${path}?version=${encodeURIComponent(version)}`;

const dateLabel = (value: string | null | undefined) => {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : dateTime.format(date);
};

const statusLabels: Record<string, string> = {
  committed: "Готово",
  queued: "В очереди",
  running: "Обработка",
  stopped: "Остановлено",
  failed: "Ошибка",
};

const sourceClass = (value: string) =>
  ({
    synthetic: "Синтетические данные",
    historical: "Исторические данные",
    user_local: "Пользовательские данные · локальный допуск",
  })[value] ?? value;

function DatasetList({ items }: { items: Dataset[] }) {
  return (
    <Panel
      title="Каталог наборов"
      action={
        <a className="button button--secondary" href={sourcesPath}>
          Импортировать CSV
        </a>
      }
    >
      <DataTable
        title="Импортированные наборы данных"
        columns={[
          "Набор",
          "Источник",
          "Версия",
          "Импорт",
          "Строки",
          "Карантин",
          "Статус",
        ]}
      >
        {items.map((item) => (
          <tr key={item.dataset_version_id}>
            <th scope="row">
              <a href={versionLink(datasetsPath, item.dataset_version_id)}>
                {item.name}
              </a>
            </th>
            <td>{item.source_name}</td>
            <td>{item.version}</td>
            <td>{dateLabel(item.committed_at ?? item.created_at)}</td>
            <td className="numeric">
              {item.quality ? number.format(item.quality.input_count) : "—"}
            </td>
            <td className="numeric">
              {item.quality ? number.format(item.quality.quarantined) : "—"}
            </td>
            <td>
              <span
                className={`tag ${item.status === "committed" ? "tag--success" : ""}`}
              >
                {statusLabels[item.status] ?? item.status}
              </span>
            </td>
          </tr>
        ))}
      </DataTable>
    </Panel>
  );
}

export function VersionScope({
  mode,
  children,
}: {
  mode: "datasets" | "scoped";
  children: (dataset: Dataset) => ReactNode;
}) {
  const result = useApi("datasets", research.datasets);
  const requested = new URLSearchParams(window.location.search).get("version");
  return (
    <DataView result={result}>
      {({ items }) => {
        const available = items.filter((item) => item.status === "committed");
        const visible = mode === "datasets" ? items : available;
        const selected = requested
          ? visible.find((item) => item.dataset_version_id === requested)
          : available[0];
        if (!items.length || (mode === "scoped" && !available.length)) {
          return (
            <section className="card empty-panel">
              <span className="tile-icon tile-icon--large">
                <Icon name="dataset" size={27} />
              </span>
              <h2>
                {items.length
                  ? "Нет готовых версий"
                  : "Нет загруженных наборов"}
              </h2>
              <p>
                {items.length
                  ? "Дождитесь завершения импорта, чтобы открыть обработанные данные."
                  : "Загрузите синтетический CSV, чтобы создать первый набор данных."}
              </p>
              <a
                className="button button--primary"
                href={items.length ? datasetsPath : sourcesPath}
              >
                {items.length ? "К наборам данных" : "К импорту CSV"}
              </a>
            </section>
          );
        }

        return (
          <div className="data-stack">
            {mode === "datasets" && <DatasetList items={items} />}
            {mode === "scoped" && (
              <div className="card version-bar">
                <label className="field">
                  <span>Версия набора данных</span>
                  <select
                    value={selected?.dataset_version_id ?? ""}
                    onChange={(event) => {
                      window.location.assign(
                        versionLink(
                          window.location.pathname,
                          event.currentTarget.value,
                        ),
                      );
                    }}
                  >
                    {!selected && (
                      <option value="" disabled>
                        Выберите доступную версию
                      </option>
                    )}
                    {available.map((item) => (
                      <option
                        value={item.dataset_version_id}
                        key={item.dataset_version_id}
                      >
                        {item.name} · версия {item.version}
                      </option>
                    ))}
                  </select>
                </label>
                {selected && (
                  <span className="tag">
                    {sourceClass(selected.dataset_class)}
                  </span>
                )}
              </div>
            )}
            {!selected && requested && (
              <p className="notice" role="status">
                Запрошенная версия недоступна в этом разделе. Выберите доступную
                версию.
              </p>
            )}
            {selected && children(selected)}
          </div>
        );
      }}
    </DataView>
  );
}

export function DatasetProfile({ version }: { version: string }) {
  const load = useCallback(
    (signal: AbortSignal) => research.dataset(version, signal),
    [version],
  );
  const result = useApi(version, load);

  return (
    <DataView result={result}>
      {(dataset) => (
        <>
          <Panel
            title={dataset.name}
            action={
              <span className="tag">{sourceClass(dataset.dataset_class)}</span>
            }
          >
            <InfoList
              items={[
                { label: "Версия", value: dataset.version },
                {
                  label: "Статус",
                  value: statusLabels[dataset.status] ?? dataset.status,
                },
                { label: "Источник", value: dataset.source_name },
                {
                  label: "Профиль типа",
                  value: dataset.property_profile?.default_type
                    ? propertyLabels[dataset.property_profile.default_type]
                    : dataset.property_profile
                      ? "Определяется по записи"
                      : "Прежний профиль",
                },
                {
                  label: "Дата импорта",
                  value: dateLabel(dataset.committed_at ?? dataset.created_at),
                },
                { label: "Кодировка CSV", value: dataset.encoding },
                {
                  label: "Разделитель CSV",
                  value:
                    dataset.delimiter === "\t"
                      ? "Табуляция"
                      : dataset.delimiter,
                },
                {
                  label: "SHA-256 источника",
                  value: <code>{dataset.source_sha256}</code>,
                },
              ]}
            />
            {dataset.status === "committed" && (
              <div className="form-actions">
                <a
                  className="button button--primary"
                  href={versionLink("/research/listings", version)}
                >
                  Открыть реестр
                </a>
                <a
                  className="button button--secondary"
                  href={versionLink("/research/quality", version)}
                >
                  Качество данных
                </a>
                <a
                  className="button button--secondary"
                  href={versionLink("/research/analytics", version)}
                >
                  Аналитика рынка
                </a>
              </div>
            )}
          </Panel>
          {dataset.source_admission && (
            <Panel title="Паспорт локального допуска">
              <InfoList
                items={[
                  {
                    label: "Источник",
                    value: dataset.source_admission.source_name,
                  },
                  {
                    label: "Дата получения",
                    value: dataset.source_admission.acquired_on,
                  },
                  {
                    label: "Происхождение",
                    value: dataset.source_admission.provenance,
                  },
                  {
                    label: "Основание",
                    value: dataset.source_admission.usage_basis,
                  },
                  {
                    label: "Внешние AI-сервисы",
                    value:
                      dataset.source_admission.external_ai === "restricted"
                        ? "Ограничено"
                        : "Право заявлено",
                  },
                  {
                    label: "Публичное распространение",
                    value:
                      dataset.source_admission.public_distribution ===
                      "restricted"
                        ? "Ограничено"
                        : "Право заявлено",
                  },
                ]}
              />
            </Panel>
          )}
          {dataset.quality && (
            <Metrics
              items={[
                { label: "Входные записи", value: dataset.quality.input_count },
                { label: "Принято", value: dataset.quality.accepted },
                { label: "Карантин", value: dataset.quality.quarantined },
                { label: "Исключено", value: dataset.quality.excluded },
              ]}
            />
          )}
          <Panel title="Структура данных">
            <DataTable
              title="Соответствие исходных столбцов полям REIP"
              columns={["Столбец CSV", "Поле REIP"]}
            >
              {dataset.columns.map((column) => {
                const field = Object.entries(dataset.mapping).find(
                  ([, value]) => value === column,
                )?.[0] as Field | undefined;
                return (
                  <tr key={column}>
                    <th scope="row">{column}</th>
                    <td>{field ? fieldLabels[field] : "—"}</td>
                  </tr>
                );
              })}
            </DataTable>
          </Panel>
        </>
      )}
    </DataView>
  );
}

export function DataQuality({ version }: { version: string }) {
  const load = useCallback(
    (signal: AbortSignal) => research.quality(version, signal),
    [version],
  );
  const result = useApi(version, load);
  return (
    <DataView result={result}>
      {(quality) => {
        const classified =
          quality.accepted + quality.quarantined + quality.excluded;
        return (
          <>
            <Metrics
              items={[
                { label: "Входные записи", value: quality.input_count },
                { label: "Принято", value: quality.accepted },
                { label: "Карантин", value: quality.quarantined },
                { label: "Исключено", value: quality.excluded },
              ]}
            />
            <Panel title="Баланс обработки">
              <p
                className={`notice ${classified === quality.input_count ? "" : "notice--error"}`}
              >
                {classified === quality.input_count
                  ? "Баланс подтверждён."
                  : "Баланс не сходится."}{" "}
                Входных записей {number.format(quality.input_count)} ·
                классифицировано {number.format(classified)}.
              </p>
              <InfoList
                items={[
                  {
                    label: "Строки с предупреждениями",
                    value: number.format(quality.warning_rows),
                  },
                  {
                    label: "Повторные записи",
                    value: number.format(quality.duplicate_rows),
                  },
                ]}
              />
              <p className="panel-description">
                Предупреждения и повторы учитываются как дополнительные
                признаки. Одна строка может иметь несколько проблем.
              </p>
              <a
                className="button button--secondary"
                href={versionLink("/research/listings", version)}
              >
                Посмотреть записи
              </a>
            </Panel>
            {Object.keys(quality.property_counts).length > 0 && (
              <Panel title="Баланс по типам недвижимости">
                <DataTable
                  title="Баланс по типам"
                  columns={["Тип", "Принято", "Карантин", "Исключено"]}
                >
                  {Object.entries(quality.property_counts).map(
                    ([kind, counts]) => (
                      <tr key={kind}>
                        <th scope="row">
                          {propertyLabels[kind as PropertyType]}
                        </th>
                        <td>{counts.accepted ?? 0}</td>
                        <td>{counts.quarantined ?? 0}</td>
                        <td>{counts.excluded ?? 0}</td>
                      </tr>
                    ),
                  )}
                </DataTable>
              </Panel>
            )}
            <Panel title="Найденные проблемы">
              {Object.keys(quality.issues).length ? (
                <DataTable
                  title="Количество обнаруженных проблем по типам"
                  columns={["Проверка", "Количество"]}
                >
                  {Object.entries(quality.issues).map(([code, count]) => (
                    <tr key={code}>
                      <th scope="row">
                        <code>{code}</code>
                      </th>
                      <td className="numeric">{number.format(count)}</td>
                    </tr>
                  ))}
                </DataTable>
              ) : (
                <p className="notice">Проверки не выявили проблем.</p>
              )}
            </Panel>
          </>
        );
      }}
    </DataView>
  );
}

export function OverviewDatasets() {
  const result = useApi("datasets", research.datasets);
  return (
    <DataView result={result}>
      {({ items }) => {
        const ready = items.filter(
          (item) => item.status === "committed" && item.quality,
        );
        const typeTotals = Object.entries(propertyLabels)
          .map(([kind, label]) => ({
            label,
            value: ready.reduce(
              (sum, item) =>
                sum + (item.quality?.property_counts[kind]?.accepted ?? 0),
              0,
            ),
          }))
          .filter((item) => item.value > 0);
        return (
          <Panel
            title="Наборы данных"
            action={
              <a className="button button--secondary" href={datasetsPath}>
                Открыть каталог
              </a>
            }
          >
            {ready.length ? (
              <>
                <Metrics
                  items={[
                    { label: "Готовые версии", value: ready.length },
                    {
                      label: "Входные записи в готовых версиях",
                      value: ready.reduce(
                        (sum, item) => sum + (item.quality?.input_count ?? 0),
                        0,
                      ),
                    },
                    ...typeTotals,
                  ]}
                />
                <div className="form-actions">
                  <a
                    className="button button--primary"
                    href={versionLink(
                      "/research/analytics",
                      ready[0]!.dataset_version_id,
                    )}
                  >
                    Аналитика последней версии
                  </a>
                </div>
              </>
            ) : (
              <p className="notice">
                Откройте <a href={sourcesPath}>импорт CSV</a>, чтобы загрузить
                первый набор данных.
              </p>
            )}
          </Panel>
        );
      }}
    </DataView>
  );
}
