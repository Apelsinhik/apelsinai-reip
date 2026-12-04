import { ActionButton } from "./component-ui";
import { edition } from "@reip/edition";
import { NativeDocumentView } from "./NativeDocumentView";
import { Fragment, useCallback, useState } from "react";
import { DataTable, DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import { segments } from "./MarketMonitoring";
import { request } from "./research";

const catalog = {
  quality: "Качество набора",
  market: "Аналитика рынка",
  monitoring: "Мониторинг рынка",
  spatial: "Пространственный анализ",
  ai: "AI и доказательства",
  ml: "Эксперименты ML",
  math: "Математические модели",
};
const states: Record<string, string> = {
  available: "Доступно",
  no_data: "Нет данных",
  not_calculated: "Расчёт отсутствует",
  not_applicable: "Неприменимо",
  permission_restricted: "Ограничено допуском",
  outdated: "Вне аналитической даты",
  conflicting: "Есть противоречия",
  not_verified: "Требуется подтверждение",
};
const features = {
  profile: "Характеристики",
  ai: "AI и доказательства",
  cadastral: "Кадастровые сведения",
  gis: "Пространственные характеристики",
  market_history: "История предложения",
  analogs: "Похожие объявления",
  ml: "Эксперименты ML",
  math: "Математические модели",
};
const labels: Record<string, string> = {
  dataset_version: "Версия набора",
  listing_id: "Объявление",
  observation_id: "Наблюдение",
  identity_status: "Статус идентификации",
  property_type: "Тип недвижимости",
  analytical_as_of: "Аналитическая дата",
  observed_at: "Дата наблюдения",
  source_row: "Строка",
  offer_price: "Цена предложения",
  offer_per_m2: "Цена за м²",
  offer_per_sotka: "Цена за сотку",
  area_m2: "Площадь, м²",
  address: "Адрес",
  currency: "Валюта",
  source: "Источник",
  rooms: "Комнаты",
  attributes: "Атрибуты",
  raw_fields: "Исходные значения",
  coordinates: "Координаты",
  map_url: "GIS Studio",
};
const types: Record<string, string> = {
  apartment: "Квартира",
  residential_house: "Жилой дом",
  land_parcel: "Земельный участок",
  analytical_observation: "Аналитическая запись",
  registry_linked: "Есть связь в реестре",
};
type Value =
  string | number | boolean | null | Value[] | { [key: string]: Value };
type Identity = {
  property_type: keyof typeof types;
  dataset_version: string;
  source_row: number;
} & { [key: string]: Value };
type Section = {
  key: string;
  title: string;
  status: string;
  data: Value;
  workspace_url?: string;
};
type Document = {
  title: string;
  kind: string;
  as_of: string;
  identity?: Identity;
  sections: Section[];
  parameters: Record<string, Value>;
  limitations: string[];
};
type Version = {
  id: string;
  version: number;
  definition_id: string;
  created_at: string;
  sha256: string;
  document: Document;
  manifest: Value;
  export_allowed: boolean;
};
type Head = Pick<
  Version,
  "id" | "version" | "definition_id" | "created_at" | "sha256"
> & {
  title: string;
  kind: string;
  identity?: Identity;
};
type Preview = Pick<Version, "document" | "manifest" | "sha256">;
type Dataset = {
  dataset_version_id: string;
  status: string;
  name: string;
  dataset_class: string;
};
type Snapshot = { series: string; dataset_class: string };
const allDatasets = (signal: AbortSignal) =>
  request<{ items: Dataset[] }>("/datasets", { signal });
const allSnapshots = (signal: AbortSignal) =>
  request<{ items: Snapshot[] }>("/monitoring/snapshots", { signal });
const post = <T,>(path: string, body: unknown) =>
  request<T>(
    path,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    60_000,
  );
const root = "/reports";
const fmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

function FieldValue({ value, depth = 0 }: { value: Value; depth?: number }) {
  if (value === null) return <>Неизвестно</>;
  if (typeof value === "number") return <>{fmt.format(value)}</>;
  if (typeof value === "boolean") return <>{value ? "Да" : "Нет"}</>;
  if (typeof value === "string")
    return value.startsWith("/research/gis?") ? (
      <a href={value}>Открыть GIS Studio</a>
    ) : (
      <>{types[value] ?? value}</>
    );
  const nested = Array.isArray(value) ? (
    <ol>
      {value.map((item, i) => (
        <li key={i}>
          <FieldValue value={item} depth={depth + 1} />
        </li>
      ))}
    </ol>
  ) : (
    <dl className="phase09-fields">
      {Object.entries(value).map(([key, item]) => (
        <Fragment key={key}>
          <dt>{labels[key] ?? key.replaceAll("_", " ")}</dt>
          <dd>
            <FieldValue value={item} depth={depth + 1} />
          </dd>
        </Fragment>
      ))}
    </dl>
  );
  return depth < 2 ||
    (Array.isArray(value) &&
      value.every((item) => typeof item !== "object")) ? (
    nested
  ) : (
    <details className="expand">
      <summary>Подробности</summary>
      {nested}
    </details>
  );
}

function Content({ data }: { data: Preview }) {
  return (
    <>
      <Panel title={data.document.title}>
        <p>Аналитическая дата {data.document.as_of}.</p>
        {data.document.identity && (
          <FieldValue value={data.document.identity} />
        )}
        <p className="studio-hash">SHA-256 {data.sha256}</p>
      </Panel>
      {data.document.sections.map((part) => (
        <Panel key={part.key} title={part.title}>
          <p>{states[part.status]}</p>
          {part.key === "profile" && part.data && (
            <FieldValue value={part.data} />
          )}
          {part.key !== "profile" && part.data && (
            <details className="expand">
              <summary>Данные раздела</summary>
              <FieldValue value={part.data} />
            </details>
          )}
          {part.workspace_url && (
            <a href={part.workspace_url}>Открыть рабочий раздел</a>
          )}
          {data.document.identity &&
            ["gis", "ml", "math"].includes(part.key) && (
              <p>
                <a
                  href={
                    "/research/" +
                    part.key +
                    "?version=" +
                    data.document.identity.dataset_version
                  }
                >
                  Перейти к модулю
                </a>
              </p>
            )}
        </Panel>
      ))}
      <Panel title="Источники и допуски">
        <details className="expand">
          <summary>Показать манифест</summary>
          <FieldValue value={data.manifest} />
        </details>
      </Panel>
    </>
  );
}

function Saved({
  version,
  edit,
  passport,
}: {
  version: string;
  edit: (version: Version) => void;
  passport: boolean;
}) {
  const load = useCallback(
    (signal: AbortSignal) =>
      request<Version>(root + "/versions/" + version, { signal }),
    [version],
  );
  const saved = useApi(version, load);
  return (
    <DataView result={saved}>
      {(entry) => {
        const route =
          "/api/v1/research/reports/versions/" + entry.id + "/export/";
        return (
          <>
            <Panel title="Сохранённая версия">
              <p>
                Версия {entry.version} · {entry.created_at.slice(0, 10)}
              </p>
              <div className="form-actions">
                <ActionButton
                  className="button button--secondary"
                  onClick={() => edit(entry)}
                >
                  Настроить новую версию
                </ActionButton>
                {entry.export_allowed ? (
                  <>
                    <a
                      className="button button--secondary"
                      href={route + "json"}
                    >
                      Скачать JSON
                    </a>
                    <a
                      className="button button--secondary"
                      href={route + "csv"}
                    >
                      Скачать CSV
                    </a>
                    <a
                      className="button button--secondary"
                      href={route + "html"}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Открыть HTML
                    </a>
                    <a
                      className="button button--secondary"
                      href={
                        (passport
                          ? "/research/passports"
                          : "/research/reports") +
                        "?print=" +
                        entry.id
                      }
                      target="_blank"
                      rel="noreferrer"
                    >
                      Печать PDF
                    </a>
                    {edition.presentDocument && (
                      <a
                        className="button button--secondary"
                        href={
                          (passport
                            ? "/research/passports"
                            : "/research/reports") +
                          "?print=" +
                          entry.id +
                          "&presentation=native"
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Фирменные HTML и PDF
                      </a>
                    )}
                  </>
                ) : (
                  <p>Экспорт ограничен допуском источника.</p>
                )}
              </div>
            </Panel>
            <Content data={entry} />
          </>
        );
      }}
    </DataView>
  );
}

function PrintView({ id }: { id: string }) {
  const exportBase =
    "/api/v1/research/reports/versions/" + encodeURIComponent(id) + "/export/";
  const route = exportBase + "html";
  const frame = "report-print-frame";
  const native =
    new URLSearchParams(location.search).get("presentation") === "native"
      ? edition.presentDocument
      : undefined;
  if (native) {
    return (
      <Panel title="Локальное оформление документа">
        <NativeDocumentView
          key={exportBase}
          route={exportBase + "json"}
          present={native}
        />
      </Panel>
    );
  }
  return (
    <Panel title="Локальная печать">
      <p>В диалоге печати выберите «Сохранить как PDF».</p>
      <ActionButton
        className="button"
        onClick={async () => {
          const response = await fetch(route, {
            method: "GET",
            cache: "no-store",
          });
          if (!response.ok) {
            location.href = route;
            return;
          }
          document
            .querySelector<HTMLIFrameElement>("#" + frame)
            ?.contentWindow?.print();
        }}
      >
        Печатать документ
      </ActionButton>
      <iframe
        id={frame}
        title="Аналитический документ"
        src={route}
        style={{ width: "100%", height: "70vh", border: 0, marginTop: 12 }}
      />
    </Panel>
  );
}

function Editor({
  passport,
  parent,
  onSave,
}: {
  passport: boolean;
  parent?: Version;
  onSave: (value: Version) => void;
}) {
  const versions = useApi("reports-datasets", allDatasets);
  const snapshots = useApi("report-snapshots", allSnapshots);
  const query = new URLSearchParams(location.search);
  const initial = parent?.document.parameters;
  const [kind, setKind] = useState(
    passport ? "passport" : ((initial?.kind as string) ?? "quality"),
  );
  const [spatialMode, setSpatialMode] = useState(
    initial?.selection ? "periods" : "row",
  );
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const temporal =
    kind === "monitoring" || (kind === "spatial" && spatialMode === "periods");
  const anchored = ["passport", "ai", "spatial"].includes(kind) && !temporal;
  return (
    <Panel
      title={
        parent
          ? "Параметры новой версии"
          : passport
            ? "Сформировать паспорт записи"
            : "Сформировать отчёт"
      }
    >
      <DataView result={versions}>
        {({ items }) => (
          <form
            className="studio-grid"
            onSubmit={async (event) => {
              event.preventDefault();
              const form = new FormData(event.currentTarget);
              const get = (field: string) => String(form.get(field) ?? "");
              const action = (
                event.nativeEvent as SubmitEvent
              ).submitter?.getAttribute("value");
              const [sourceClass, ...series] = get("series").split("/");
              const command = {
                kind,
                title: get("title"),
                as_of: get("as_of") || null,
                dataset_version_id: temporal ? null : get("version") || null,
                source_row: anchored ? Number(get("row")) : null,
                property_type: kind === "market" ? get("segment") : null,
                currency:
                  kind === "market" ? get("currency").toUpperCase() : null,
                ai_run_id: get("ai_run_id") || null,
                spatial_run_id: get("spatial_run_id") || null,
                ml_experiment_id: get("ml_experiment_id") || null,
                math_execution_id: get("math_execution_id") || null,
                comparison_period:
                  temporal && kind === "spatial"
                    ? get("current") || null
                    : null,
                selection: temporal
                  ? {
                      series: series.join("/"),
                      dataset_class: sourceClass,
                      property_type: get("segment"),
                      currency: get("currency").toUpperCase(),
                      operation: get("operation"),
                      from_date: get("from"),
                      to_date: get("to"),
                      base_period: get("base") || null,
                      unit: get("unit"),
                    }
                  : null,
                sections: passport ? form.getAll("sections") : [],
                include_analogs: passport && form.has("include_analogs"),
              };
              setError(undefined);
              setBusy(true);
              try {
                if (action === "preview")
                  setPreview(await post<Preview>(root + "/preview", command));
                else {
                  const result = await post<Version>(
                    parent
                      ? root + "/" + parent.definition_id + "/versions"
                      : root,
                    command,
                  );
                  setPreview(undefined);
                  onSave(result);
                }
              } catch (error) {
                setError(error);
              } finally {
                setBusy(false);
              }
            }}
          >
            {!passport && (
              <label>
                Тип отчёта{" "}
                <select
                  value={kind}
                  disabled={!!parent}
                  onChange={(e) => setKind(e.target.value)}
                >
                  {Object.entries(catalog).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {kind === "spatial" && (
              <label>
                Режим{" "}
                <select
                  value={spatialMode}
                  onChange={(e) => setSpatialMode(e.target.value)}
                >
                  <option value="row">Сохранённый расчёт записи</option>
                  <option value="periods">Сравнение периодов</option>
                </select>
              </label>
            )}
            <label>
              Название{" "}
              <input
                name="title"
                required
                minLength={2}
                maxLength={150}
                defaultValue={
                  parent?.document.title ??
                  (passport ? "Аналитический паспорт" : "")
                }
              />
            </label>
            <label>
              Аналитическая дата{" "}
              <input
                name="as_of"
                type="date"
                defaultValue={parent?.document.as_of ?? ""}
              />
            </label>
            {!temporal && (
              <label>
                Версия набора{" "}
                <select
                  name="version"
                  required
                  defaultValue={String(
                    initial?.dataset_version_id ?? query.get("version") ?? "",
                  )}
                >
                  <option value="">Выберите версию</option>
                  {items
                    .filter(
                      (item) =>
                        item.status === "committed" &&
                        item.dataset_class !== "historical",
                    )
                    .map((item) => (
                      <option
                        key={item.dataset_version_id}
                        value={item.dataset_version_id}
                      >
                        {item.name}
                      </option>
                    ))}
                </select>
              </label>
            )}
            {anchored && (
              <label>
                Строка реестра{" "}
                <input
                  name="row"
                  type="number"
                  required
                  min={1}
                  max={10000}
                  defaultValue={String(
                    initial?.source_row ?? query.get("row") ?? "",
                  )}
                />
              </label>
            )}
            {(temporal || kind === "market") && (
              <>
                <label>
                  Тип недвижимости{" "}
                  <select
                    name="segment"
                    defaultValue={String(initial?.property_type ?? "apartment")}
                  >
                    {Object.entries(segments).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Валюта{" "}
                  <input
                    name="currency"
                    required
                    minLength={3}
                    maxLength={3}
                    defaultValue={String(initial?.currency ?? "RUB")}
                  />
                </label>
              </>
            )}
            {temporal && (
              <DataView result={snapshots}>
                {({ items }) => (
                  <>
                    <label>
                      Серия{" "}
                      <select name="series" required>
                        {[
                          ...new Set(
                            items.map(
                              (item) => item.dataset_class + "/" + item.series,
                            ),
                          ),
                        ].map((key) => (
                          <option key={key}>{key}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Начало <input type="date" name="from" required />
                    </label>
                    <label>
                      Окончание <input type="date" name="to" required />
                    </label>
                    <label>
                      Базовый интервал{" "}
                      <input
                        type="date"
                        name="base"
                        required={kind === "spatial"}
                      />
                    </label>
                    {kind === "spatial" && (
                      <label>
                        Второй интервал{" "}
                        <input type="date" name="current" required />
                      </label>
                    )}
                    <label>
                      Операция{" "}
                      <input name="operation" defaultValue="sale" required />
                    </label>
                    <label>
                      Группировка{" "}
                      <select name="unit" defaultValue="month">
                        <option value="day">День</option>
                        <option value="week">Неделя</option>
                        <option value="month">Месяц</option>
                        <option value="quarter">Квартал</option>
                      </select>
                    </label>
                  </>
                )}
              </DataView>
            )}
            {(passport ||
              kind === "ai" ||
              kind === "spatial" ||
              kind === "ml" ||
              kind === "math") &&
              !temporal && (
                <details className="expand">
                  <summary>Выбрать конкретные сохранённые расчёты</summary>
                  {(
                    [
                      ["ai_run_id", "AI Run ID"],
                      ["spatial_run_id", "Spatial Run ID"],
                      ["ml_experiment_id", "ML Experiment ID"],
                      ["math_execution_id", "Math Execution ID"],
                    ] as const
                  ).map(([key, label]) => (
                    <label key={key}>
                      {label}
                      <input
                        name={key}
                        defaultValue={String(initial?.[key] ?? "")}
                      />
                    </label>
                  ))}
                </details>
              )}
            {passport && (
              <fieldset>
                <legend>Разделы паспорта</legend>
                <label>
                  <input
                    type="checkbox"
                    name="include_analogs"
                    defaultChecked={Boolean(initial?.include_analogs)}
                  />
                  Подобрать по готовому индексу E5
                </label>
                {Object.entries(features).map(([key, label]) => (
                  <label key={key}>
                    <input
                      type="checkbox"
                      name="sections"
                      value={key}
                      defaultChecked={
                        !Array.isArray(initial?.sections) ||
                        !initial.sections.length ||
                        initial.sections.includes(key)
                      }
                    />
                    {label}
                  </label>
                ))}
              </fieldset>
            )}
            <div className="form-actions">
              <ActionButton
                className="button button--secondary"
                value="preview"
                disabled={busy}
              >
                Предпросмотр
              </ActionButton>
              <ActionButton className="button" value="save" disabled={busy}>
                Сохранить версию
              </ActionButton>
            </div>
          </form>
        )}
      </DataView>
      {busy && <p role="status">Формируем документ…</p>}
      {error != null && <ErrorNotice error={error} />}
      {preview && <Content data={preview} />}
    </Panel>
  );
}

export default function ReportingCenter({
  passport = false,
}: {
  passport?: boolean;
}) {
  const query = new URLSearchParams(location.search);
  const [chosen, setChosen] = useState(query.get("document") ?? "");
  const [parent, setParent] = useState<Version>();
  const [view, setView] = useState(chosen ? "saved" : "editor");
  const kind = passport ? "passport" : "report";
  const load = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Head[] }>(root + "?kind=" + kind, { signal }),
    [kind],
  );
  const history = useApi(kind, load);
  const print = query.get("print");
  if (print) return <PrintView id={print} />;
  const path = passport ? "/research/passports" : "/research/reports";
  return (
    <>
      <div className="form-actions">
        <ActionButton
          className="button button--secondary"
          onClick={() => {
            setParent(undefined);
            setView("editor");
          }}
        >
          Новый документ
        </ActionButton>
        <ActionButton
          className="button button--secondary"
          onClick={() => setView("history")}
        >
          История версий
        </ActionButton>
      </div>
      {view === "editor" && (
        <Editor
          key={parent?.id ?? "new"}
          passport={passport}
          parent={parent}
          onSave={(value) => {
            history.retry();
            setChosen(value.id);
            setView("saved");
            window.history.replaceState(
              null,
              "",
              path + "?document=" + value.id,
            );
          }}
        />
      )}
      {view === "history" && (
        <Panel title="Сохранённые версии">
          <DataView result={history}>
            {({ items }) => (
              <DataTable
                title="Документы"
                columns={["Документ", "Тип", "Версия", "Дата"]}
              >
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <a href={path + "?document=" + item.id}>{item.title}</a>
                    </td>
                    <td>
                      {item.identity
                        ? types[item.identity.property_type]
                        : catalog[item.kind as keyof typeof catalog]}
                    </td>
                    <td>{item.version}</td>
                    <td>{item.created_at.slice(0, 10)}</td>
                  </tr>
                ))}
              </DataTable>
            )}
          </DataView>
        </Panel>
      )}
      {view === "saved" && chosen && (
        <Saved
          version={chosen}
          passport={passport}
          edit={(entry) => {
            setParent(entry);
            setView("editor");
          }}
        />
      )}
    </>
  );
}
