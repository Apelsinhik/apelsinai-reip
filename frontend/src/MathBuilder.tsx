import { ActionButton } from "./component-ui";
import { useCallback, useEffect, useState } from "react";
import { DataTable, DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import {
  listFeatures,
  requestDataset,
  send,
  type FeatureIndex,
} from "./feature-api";
import { Field, modelKinds, parseJson, val } from "./MathDesigner";
import MathDesigner from "./MathDesigner";
import {
  jobPath,
  mathModels,
  mathPath,
  modelPath,
  overrideFields,
  type Job,
  type ModelRecord,
  type Override,
  type Row,
  type Scenario,
  type Sweep,
} from "./math-api";
import { MathChart } from "./MathCharts";
import {
  Comparison,
  FactorDetails,
  SensitivityResults,
  Summary,
} from "./MathResults";
import { propertyLabels, request } from "./research";

const views = {
  design: "Конструктор",
  models: "Реестр моделей",
  scenarios: "Scenario Analytics",
  sensitivity: "Sensitivity Analysis",
} as const;
type View = keyof typeof views;
const modelStatus = {
  draft: "Черновик",
  validated: "Определение проверено",
  calculated: "Рассчитано",
  reviewed: "Проверено оператором",
  archived: "Архив",
};
const jobStatus = {
  queued: "В очереди",
  running: "Вычисляется",
  completed: "Расчёт завершён",
  failed: "Сбой расчёта",
  stopped: "Расчёт остановлен",
};
const blankChanges = JSON.stringify(
  Object.fromEntries(overrideFields.map((key) => [key, {}])),
  null,
  2,
);
const overrideLabel: Record<Override, string> = {
  parameters: "Параметр",
  coefficients: "Коэффициент",
  weights: "Вес",
  thresholds: "Порог",
  inputs: "Исходный признак",
  normalised: "Нормализованный фактор",
};
const date = (value: string) =>
  new Intl.DateTimeFormat("ru", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value));

function Designer({
  entry,
  edit,
  busy,
  perform,
  onSave,
}: {
  entry: FeatureIndex;
  edit?: ModelRecord;
  busy: boolean;
  perform: (action: () => Promise<void>) => void;
  onSave: (model: ModelRecord) => void;
}) {
  const load = useCallback(() => requestDataset(entry.id), [entry.id]);
  const data = useApi(entry.id, load);
  return (
    <DataView result={data}>
      {(dataset) => (
        <MathDesigner
          key={entry.id + (edit?.id ?? "")}
          dataset={dataset}
          entry={entry}
          edit={edit}
          busy={busy}
          perform={perform}
          onSave={onSave}
        />
      )}
    </DataView>
  );
}

function ScenarioEditor({
  model,
  items,
  busy,
  perform,
  onSave,
}: {
  model: ModelRecord;
  items: Scenario[];
  busy: boolean;
  perform: (action: () => Promise<void>) => void;
  onSave: (scenario: Scenario) => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState("baseline");
  const [description, setDescription] = useState("");
  const [assumptions, setAssumptions] = useState("");
  const [limitations, setLimitations] = useState("");
  const [configuration, setConfiguration] = useState(blankChanges);
  const [revision, setRevision] = useState("");
  const prior = items.find((item) => item.id === revision);
  return (
    <Panel title="Определение сценария">
      <div className="record-filters">
        <Field name="Редактировать сценарий">
          <select
            value={revision}
            onChange={(e) => {
              const id = e.currentTarget.value;
              setRevision(id);
              const selected = items.find((item) => item.id === id)?.command;
              if (selected) {
                setName(selected.name);
                setKind(selected.kind);
                setDescription(selected.description);
                setAssumptions(selected.assumptions);
                setLimitations(selected.limitations);
                setConfiguration(
                  JSON.stringify(
                    Object.fromEntries(
                      overrideFields.map((key) => [key, selected[key]]),
                    ),
                    null,
                    2,
                  ),
                );
              }
            }}
          >
            <option value="">Создать новый</option>
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.command.name} · v{item.version}
              </option>
            ))}
          </select>
        </Field>
        <Field name="Название сценария">
          <input
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
          />
        </Field>
        <Field name="Вид сценария">
          <select value={kind} onChange={(e) => setKind(e.currentTarget.value)}>
            <option value="baseline">Базовый</option>
            <option value="alternative">Альтернативный</option>
            <option value="user">Пользовательский</option>
          </select>
        </Field>
        <Field name="Описание сценария">
          <input
            value={description}
            onChange={(e) => setDescription(e.currentTarget.value)}
          />
        </Field>
        <Field name="Предположения">
          <input
            value={assumptions}
            onChange={(e) => setAssumptions(e.currentTarget.value)}
          />
        </Field>
        <Field name="Ограничения сценария">
          <input
            value={limitations}
            onChange={(e) => setLimitations(e.currentTarget.value)}
          />
        </Field>
      </div>
      {kind !== "baseline" && (
        <Field name="Изменения сценария JSON">
          <textarea
            rows={6}
            value={configuration}
            spellCheck={false}
            onChange={(e) => setConfiguration(e.currentTarget.value)}
          />
        </Field>
      )}
      <div className="form-actions">
        <ActionButton
          className="button button--primary"
          disabled={
            busy || !name || ["draft", "archived"].includes(model.status)
          }
          onClick={() =>
            perform(async () => {
              const changes =
                kind === "baseline" ? {} : parseJson(configuration);
              const path =
                mathPath +
                "/scenarios" +
                (prior ? "/" + prior.scenario_id + "/versions" : "");
              const item = await send<Scenario>(path, {
                definition_id: model.id,
                scenario: {
                  ...changes,
                  name,
                  kind,
                  description,
                  assumptions,
                  limitations,
                },
              });
              onSave(item);
              setRevision("");
              setName("");
              setDescription("");
              setAssumptions("");
              setLimitations("");
              setConfiguration(blankChanges);
            })
          }
        >
          {prior ? "Сохранить версию сценария" : "Сохранить сценарий"}
        </ActionButton>
      </div>
    </Panel>
  );
}

function SensitivityEditor({
  sweeps,
  setSweeps,
}: {
  sweeps: Sweep[];
  setSweeps: (sweeps: Sweep[]) => void;
}) {
  const update = (i: number, change: Partial<Sweep>) =>
    setSweeps(
      sweeps.map((item, index) =>
        index === i ? { ...item, ...change } : item,
      ),
    );
  return (
    <>
      {sweeps.map((sweep, i) => (
        <fieldset className="math-factor" key={i}>
          <legend>Диапазон {i + 1}</legend>
          <div className="record-filters">
            <Field name="Вид параметра">
              <select
                value={sweep.field}
                onChange={(e) =>
                  update(i, { field: e.currentTarget.value as Override })
                }
              >
                {overrideFields.map((key) => (
                  <option key={key} value={key}>
                    {overrideLabel[key]}
                  </option>
                ))}
              </select>
            </Field>
            <Field name="Идентификатор параметра">
              <input
                value={sweep.key}
                onChange={(e) => update(i, { key: e.currentTarget.value })}
              />
            </Field>
            {(["minimum", "maximum", "step"] as const).map((key, index) => (
              <Field
                name={["Минимум", "Максимум", "Шаг"][index] ?? key}
                key={key}
              >
                <input
                  type="number"
                  step="any"
                  value={sweep[key]}
                  onChange={(e) =>
                    update(i, { [key]: Number(e.currentTarget.value) })
                  }
                />
              </Field>
            ))}
          </div>
          <ActionButton
            className="button button--secondary"
            onClick={() => setSweeps(sweeps.filter((_, index) => i !== index))}
          >
            Удалить диапазон
          </ActionButton>
        </fieldset>
      ))}
      <ActionButton
        className="button button--secondary"
        disabled={sweeps.length >= 8}
        onClick={() =>
          setSweeps([
            ...sweeps,
            { field: "parameters", key: "", minimum: 0, maximum: 2, step: 0.5 },
          ])
        }
      >
        Добавить диапазон
      </ActionButton>
    </>
  );
}

function Results({
  job,
  record,
  perform,
}: {
  job: Job;
  record: ModelRecord;
  perform: (action: () => Promise<void>) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [inspected, setInspected] = useState<Row>();
  const load = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Row[] }>(jobPath(job.id) + "/rows?offset=" + offset, {
        signal,
      }),
    [job.id, offset],
  );
  const sample = useApi(job.id + ":" + offset, load);
  const report = job.result?.report;
  const download = () =>
    perform(async () => {
      const payload = await request<{ items: Row[] }>(
        jobPath(job.id) + "/rows?export=json",
      );
      const href = URL.createObjectURL(
        new Blob([JSON.stringify(payload.items, null, 2)], {
          type: "application/json",
        }),
      );
      const link = document.createElement("a");
      link.href = href;
      link.download = "reip-math-" + job.id + ".json";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    });
  if (!report) return null;
  const source = record.definition;
  const unit = source.node.definition.output_unit || "без размерности";
  const stats = report.alternative ?? report;
  return (
    <>
      <Comparison report={report} />
      <SensitivityResults report={report} />
      <Panel
        title={
          report.alternative ? "Результаты альтернативы" : "Результаты расчёта"
        }
      >
        <p>
          {record.definition.node.definition.name} · версия {record.version} ·{" "}
          {unit} ·{" "}
          {source.source_class === "synthetic"
            ? "синтетические данные"
            : "локальные данные"}
        </p>
        <Summary stats={stats} />
        {stats.distribution.length > 0 && (
          <MathChart
            title="Распределение результатов"
            options={{
              xAxis: {
                type: "category",
                data: stats.distribution.map((item) => item.label),
                axisLabel: { interval: "auto", rotate: 15 },
              },
              yAxis: { type: "value", minInterval: 1 },
              series: [
                {
                  type: "bar",
                  data: stats.distribution.map((item) => item.count),
                },
              ],
            }}
          />
        )}
        <p className="studio-hash">
          SHA-256 строк {job.result?.manifest.rows_sha256}
        </p>
        {job.resource_usage && (
          <p>
            {val(job.resource_usage.seconds)} с ·{" "}
            {val(job.resource_usage.peak_rss_bytes / 1024 ** 2)} МиБ RSS
          </p>
        )}
        {job.export_allowed && (
          <div className="form-actions">
            <ActionButton
              className="button button--secondary"
              onClick={download}
            >
              Скачать JSON
            </ActionButton>
            <a
              className="button button--secondary"
              href={"/api/v1/research" + jobPath(job.id) + "/rows?export=csv"}
            >
              Скачать CSV
            </a>
          </div>
        )}
        <details className="expand">
          <summary>Происхождение и ограничения</summary>
          <p className="studio-hash">
            Версия источника {source.source_version}
          </p>
          <p>
            {Object.entries(source.feature_versions)
              .map(([key, version]) => key + " v" + version)
              .join(", ")}
          </p>
          <p>
            Расчётов GIS {source.spatial_runs.length} · свидетельств AI{" "}
            {source.review_ids.length}
          </p>
          <p>{source.node.definition.restrictions}</p>
          <pre className="math-code">
            {JSON.stringify(source.node.basis, null, 2)}
          </pre>
        </details>
      </Panel>
      <Panel title="Результаты по строкам">
        <DataView result={sample}>
          {({ items }) => (
            <DataTable
              title="Значения результатов"
              columns={[
                "Строка",
                "Значение",
                "Покрытие",
                "Диагностика",
                "Вклады",
              ]}
            >
              {items.map((row) => (
                <tr key={row.source_row}>
                  <td>{row.source_row}</td>
                  <td>{val(row.value)}</td>
                  <td>{val(row.coverage * 100)}%</td>
                  <td>{row.issues.join(", ") || "—"}</td>
                  <td>
                    {row.contributions.length > 0 && (
                      <ActionButton
                        className="button button--secondary"
                        onClick={() => setInspected(row)}
                      >
                        Строка {row.source_row}
                      </ActionButton>
                    )}
                  </td>
                </tr>
              ))}
            </DataTable>
          )}
        </DataView>
        <div className="form-actions">
          <ActionButton
            className="button button--secondary"
            disabled={!offset}
            onClick={() => setOffset(offset - 60)}
          >
            Назад
          </ActionButton>
          <ActionButton
            className="button button--secondary"
            disabled={offset + 60 >= report.rows}
            onClick={() => setOffset(offset + 60)}
          >
            Далее
          </ActionButton>
        </div>
      </Panel>
      {inspected && (
        <Panel title={"Вклад факторов · строка " + inspected.source_row}>
          <FactorDetails
            row={inspected}
            adjustment={source.node.definition.model_type === "adjustment"}
          />
        </Panel>
      )}
    </>
  );
}

function Workspace({
  identity,
  view,
  busy,
  perform,
  onEdit,
}: {
  identity: string;
  view: View;
  busy: boolean;
  perform: (action: () => Promise<void>) => void;
  onEdit: (record: ModelRecord) => void;
}) {
  const initialExecution =
    new URLSearchParams(window.location.search).get("execution") ?? "";
  const [selected, setSelected] = useState(initialExecution);
  const [job, setJob] = useState<Job>();
  const [scenario, setScenario] = useState("");
  const [alternative, setAlternative] = useState("");
  const [sweeps, setSweeps] = useState<Sweep[]>([]);
  const [scope, setScope] = useState("");
  const load = useCallback(
    (signal: AbortSignal) =>
      request<ModelRecord>(modelPath(identity), { signal }),
    [identity],
  );
  const list = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Scenario[] }>(
        mathPath + "/scenarios?definition_id=" + identity,
        { signal },
      ),
    [identity],
  );
  const runs = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Job[] }>(
        mathPath + "/executions?definition_id=" + identity,
        { signal },
      ),
    [identity],
  );
  const stateKey = job?.status ?? "idle";
  const record = useApi(identity + ":" + stateKey, load);
  const scenarios = useApi(identity + ":" + stateKey, list);
  const history = useApi(identity + ":" + stateKey, runs);
  const [pollError, setPollError] = useState<unknown>();
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    let timer = 0;
    const read = async () => {
      try {
        const state = await request<Job>(jobPath(selected), {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setJob(state);
        if (state.status === "queued" || state.status === "running")
          timer = window.setTimeout(() => void read(), 500);
      } catch (problem) {
        if (!controller.signal.aborted) setPollError(problem);
      }
    };
    setPollError(undefined);
    void read();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [selected]);
  const shown = job?.id === selected ? job : undefined;
  const active = shown?.status === "running" || shown?.status === "queued";
  return (
    <DataView result={record}>
      {(model) => {
        const definition = model.definition.node.definition;
        const allowed = !["archived", "draft"].includes(model.status);
        const launch = (fields: object) =>
          perform(async () => {
            const source_rows = scope
              .split(/[\s,]+/)
              .filter(Boolean)
              .map(Number);
            if (
              source_rows.some(
                (value) => !Number.isSafeInteger(value) || value < 1,
              )
            )
              throw new Error("Введите положительные номера строк.");
            const queued = await send<Job>(mathPath + "/executions", {
              definition_id: identity,
              source_rows,
              ...fields,
            });
            if (queued.id !== selected) {
              setJob(queued);
              setSelected(queued.id);
            }
          });
        return (
          <>
            <Panel
              title={definition.name}
              action={
                <ActionButton
                  className="button button--secondary"
                  onClick={() => onEdit(model)}
                >
                  Новая версия
                </ActionButton>
              }
            >
              <p>
                Версия {model.version} · {modelStatus[model.status]} ·{" "}
                {modelKinds[definition.model_type]} ·{" "}
                {propertyLabels[definition.property_type]}
              </p>
              <p>{definition.description}</p>
              {definition.expression && (
                <p className="studio-hash">{definition.expression}</p>
              )}
              <p className="studio-hash">
                SHA-256 определения {model.definition_sha256}
              </p>
              <details className="expand">
                <summary>История статусов и определения</summary>
                <ul>
                  {model.events.map((event, i) => (
                    <li key={i}>
                      {date(event.created_at)} · {modelStatus[event.status]} ·{" "}
                      {event.author} {event.note}
                    </li>
                  ))}
                </ul>
                <pre className="math-code">
                  {JSON.stringify(definition, null, 2)}
                </pre>
              </details>
              <div className="form-actions">
                {(["validated", "reviewed", "archived"] as const)
                  .filter((key) =>
                    key === "validated"
                      ? model.status === "draft"
                      : key === "reviewed"
                        ? model.status === "calculated"
                        : model.status !== "archived",
                  )
                  .map((status) => (
                    <button
                      key={status}
                      className="button button--secondary"
                      disabled={busy}
                      onClick={() =>
                        perform(async () => {
                          await send(modelPath(identity) + "/status", {
                            status,
                            author: "Локальный оператор",
                            note: "Решение в реестре REIP",
                          });
                          record.retry();
                        })
                      }
                    >
                      {status === "validated"
                        ? "Утвердить определение"
                        : status === "reviewed"
                          ? "Отметить проверку"
                          : "Архивировать"}
                    </button>
                  ))}
              </div>
            </Panel>
            <Panel
              title={
                view === "scenarios"
                  ? "Сравнение сохранённых сценариев"
                  : view === "sensitivity"
                    ? "Настроить чувствительность"
                    : "Запуск расчёта"
              }
            >
              <Field name="Номера строк">
                <input
                  value={scope}
                  onChange={(e) => setScope(e.currentTarget.value)}
                  placeholder="Все строки или номера через запятую"
                />
              </Field>
              <DataView result={scenarios}>
                {({ items }) => (
                  <>
                    {(view === "scenarios" || view === "sensitivity") && (
                      <div className="record-filters">
                        <Field name="Базовый сценарий">
                          <select
                            value={scenario}
                            onChange={(e) => setScenario(e.currentTarget.value)}
                          >
                            <option value="">По определению модели</option>
                            {items.map((item) => (
                              <option key={item.id} value={item.id}>
                                {item.command.name} · v{item.version}
                              </option>
                            ))}
                          </select>
                        </Field>
                        {view === "scenarios" && (
                          <Field name="Альтернативный сценарий">
                            <select
                              value={alternative}
                              onChange={(e) =>
                                setAlternative(e.currentTarget.value)
                              }
                            >
                              <option value="">Выберите</option>
                              {items
                                .filter((item) => item.id !== scenario)
                                .map((item) => (
                                  <option key={item.id} value={item.id}>
                                    {item.command.name} · v{item.version}
                                  </option>
                                ))}
                            </select>
                          </Field>
                        )}
                      </div>
                    )}
                    {view === "sensitivity" && (
                      <SensitivityEditor
                        sweeps={sweeps}
                        setSweeps={setSweeps}
                      />
                    )}
                    <div className="form-actions">
                      <ActionButton
                        className="button button--primary"
                        disabled={
                          !allowed ||
                          busy ||
                          active ||
                          (view === "scenarios" && !alternative) ||
                          (view === "sensitivity" &&
                            (!sweeps.length ||
                              sweeps.some((sweep) => !sweep.key)))
                        }
                        onClick={() =>
                          launch(
                            view === "scenarios"
                              ? {
                                  scenario_id: scenario || null,
                                  alternative_id: alternative,
                                }
                              : view === "sensitivity"
                                ? { scenario_id: scenario || null, sweeps }
                                : {},
                          )
                        }
                      >
                        {view === "scenarios"
                          ? "Выполнить сравнение"
                          : view === "sensitivity"
                            ? "Рассчитать чувствительность"
                            : "Рассчитать модель"}
                      </ActionButton>
                      {view === "scenarios" && (
                        <ActionButton
                          className="button button--secondary"
                          disabled={!allowed || !scenario || busy || active}
                          onClick={() => launch({ scenario_id: scenario })}
                        >
                          Рассчитать выбранный сценарий
                        </ActionButton>
                      )}
                    </div>
                  </>
                )}
              </DataView>
            </Panel>
            {pollError !== undefined && <ErrorNotice error={pollError} />}
            {shown && (
              <Panel title="Состояние задания">
                <p role="status">
                  {jobStatus[shown.status]} · {shown.progress}%{" "}
                  {shown.error_code && "· " + shown.error_code}
                </p>
                {active && (
                  <ActionButton
                    className="button button--secondary"
                    disabled={busy}
                    onClick={() =>
                      perform(async () => {
                        const status = await send<Job>(
                          jobPath(shown.id) + "/stop",
                        );
                        setJob({ ...shown, ...status });
                      })
                    }
                  >
                    Остановить расчёт
                  </ActionButton>
                )}
              </Panel>
            )}
            {shown?.status === "completed" && shown.result && (
              <Results
                key={shown.id}
                job={shown}
                record={model}
                perform={perform}
              />
            )}
            {view === "scenarios" && (
              <DataView result={scenarios}>
                {({ items }) => (
                  <>
                    <ScenarioEditor
                      model={model}
                      items={items}
                      busy={busy}
                      perform={perform}
                      onSave={(item) => {
                        if (item.command.kind === "baseline")
                          setScenario(item.id);
                        else setAlternative(item.id);
                        scenarios.retry();
                      }}
                    />
                    <Panel title="Версии сценариев">
                      <DataTable
                        title="Реестр сценариев"
                        columns={[
                          "Название",
                          "Вид",
                          "Версия",
                          "Предположения",
                          "Ограничения",
                          "Запуски",
                        ]}
                      >
                        {items.map((item) => (
                          <tr key={item.id}>
                            <th scope="row">{item.command.name}</th>
                            <td>{item.command.kind}</td>
                            <td>{item.version}</td>
                            <td>{item.command.assumptions}</td>
                            <td>{item.command.limitations}</td>
                            <td>{item.executions?.length ?? 0}</td>
                          </tr>
                        ))}
                      </DataTable>
                    </Panel>
                  </>
                )}
              </DataView>
            )}
            <Panel
              title="История расчётов"
              action={
                <ActionButton
                  className="button button--secondary"
                  onClick={history.retry}
                >
                  Обновить результаты
                </ActionButton>
              }
            >
              <DataView result={history}>
                {({ items }) => (
                  <DataTable
                    title="Запуски модели"
                    columns={["Когда", "Вид", "Статус", "Результат"]}
                  >
                    {items.map((item) => (
                      <tr key={item.id}>
                        <td>{item.created_at && date(item.created_at)}</td>
                        <td>
                          {item.command?.sweeps?.length
                            ? "Чувствительность"
                            : item.command?.alternative_id
                              ? "Сравнение"
                              : item.command?.scenario_id
                                ? "Сценарий"
                                : "По модели"}
                        </td>
                        <td>{jobStatus[item.status]}</td>
                        <td>
                          <ActionButton
                            className="button button--secondary"
                            onClick={() => setSelected(item.id)}
                          >
                            Открыть {item.id.slice(0, 8)}
                          </ActionButton>
                        </td>
                      </tr>
                    ))}
                  </DataTable>
                )}
              </DataView>
            </Panel>
          </>
        );
      }}
    </DataView>
  );
}

export default function MathBuilder() {
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("view");
  const [view, setView] = useState<View>(
    requested && Object.hasOwn(views, requested)
      ? (requested as View)
      : "design",
  );
  const [source, setSource] = useState(params.get("feature") ?? "");
  const [model, setModel] = useState(params.get("model") ?? "");
  const [edit, setEdit] = useState<ModelRecord>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const datasets = useApi("math-feature-list", listFeatures);
  const catalogue = useApi("mathematical-models", mathModels);
  const perform = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (problem) {
      setError(problem);
    } finally {
      setBusy(false);
    }
  };
  const show = (next: View, identity = model) => {
    setView(next);
    setModel(identity);
    const search = new URLSearchParams({ view: next });
    if (identity) search.set("model", identity);
    if (source) search.set("feature", source);
    window.history.replaceState(null, "", "?" + search.toString());
  };
  return (
    <div className="data-stack">
      {error !== undefined &&
        (error instanceof SyntaxError ||
        (error instanceof Error && error.constructor === Error) ? (
          <p className="notice notice--error" role="alert">
            {error.message}
          </p>
        ) : (
          <ErrorNotice error={error} />
        ))}
      <nav className="form-actions math-tabs" aria-label="Разделы конструктора">
        {(Object.entries(views) as [View, string][]).map(([key, label]) => (
          <button
            key={key}
            className={
              "button " +
              (view === key ? "button--primary" : "button--secondary")
            }
            aria-pressed={view === key}
            onClick={() => show(key)}
          >
            {label}
          </button>
        ))}
      </nav>
      {view === "design" ? (
        <DataView result={datasets}>
          {({ items }) => {
            const entry =
              items.find(
                (item) => item.id === (edit?.feature_dataset_id || source),
              ) ?? items[0];
            return (
              <>
                <Panel title="Входной Feature Dataset">
                  <Field name="Feature Dataset">
                    <select
                      value={entry?.id ?? ""}
                      onChange={(e) => {
                        setSource(e.currentTarget.value);
                        setEdit(undefined);
                      }}
                    >
                      {!entry && <option value="">Нет версий</option>}
                      {items.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name} · {propertyLabels[item.property_type]} ·{" "}
                          {item.id.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                  </Field>
                  {edit && (
                    <ActionButton
                      className="button button--secondary"
                      onClick={() => setEdit(undefined)}
                    >
                      Создать отдельную модель
                    </ActionButton>
                  )}
                  {!entry && (
                    <a href="/research/features">
                      Открыть Feature Engineering Studio
                    </a>
                  )}
                </Panel>
                {entry && (
                  <Designer
                    key={entry.id + (edit?.id ?? "")}
                    entry={entry}
                    edit={edit}
                    busy={busy}
                    perform={perform}
                    onSave={(item) => {
                      setEdit(undefined);
                      catalogue.retry();
                      show("models", item.id);
                    }}
                  />
                )}
              </>
            );
          }}
        </DataView>
      ) : (
        <DataView result={catalogue}>
          {({ items }) => {
            const selected =
              items.find((item) => item.id === model) ?? items[0];
            return (
              <>
                <Panel title="Версии математических моделей">
                  <Field name="Открыть версию модели">
                    <select
                      value={selected?.id ?? ""}
                      onChange={(e) => show(view, e.currentTarget.value)}
                    >
                      {!selected && <option value="">Моделей нет</option>}
                      {items.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name} · v{item.version}
                        </option>
                      ))}
                    </select>
                  </Field>
                  {view === "models" && (
                    <DataTable
                      title="Каталог математических моделей"
                      columns={[
                        "Модель",
                        "Версия",
                        "Тип",
                        "Объект",
                        "Назначение",
                        "Статус",
                        "Создано",
                      ]}
                    >
                      {items.map((item) => (
                        <tr key={item.id}>
                          <th scope="row">
                            <ActionButton
                              className="button button--secondary"
                              onClick={() => show(view, item.id)}
                            >
                              {item.name}
                            </ActionButton>
                          </th>
                          <td>{item.version}</td>
                          <td>{modelKinds[item.model_type]}</td>
                          <td>{propertyLabels[item.property_type]}</td>
                          <td>{item.purpose}</td>
                          <td>{modelStatus[item.status]}</td>
                          <td>{date(item.created_at)}</td>
                        </tr>
                      ))}
                    </DataTable>
                  )}
                </Panel>
                {selected && (
                  <Workspace
                    identity={selected.id}
                    key={selected.id}
                    view={view}
                    busy={busy}
                    perform={perform}
                    onEdit={(item) => {
                      setEdit(item);
                      setSource(item.feature_dataset_id);
                      show("design", item.id);
                    }}
                  />
                )}
              </>
            );
          }}
        </DataView>
      )}
    </div>
  );
}
