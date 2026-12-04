import {
  analyticalColors,
  seriesSymbols,
  themedChart,
  useVisualTheme,
} from "./analytic-theme";
import { ActionButton } from "./component-ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { ScatterChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from "echarts/components";
import { init, use } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import {
  DataTable,
  DataView,
  ErrorNotice,
  Metrics,
  Panel,
  useApi,
} from "./data-ui";
import {
  listFeatures,
  mlPath,
  requestDataset,
  send,
  type Dataset,
  type FeatureIndex,
  type Job,
  type Report,
  type Segment,
} from "./feature-api";
import { number, propertyLabels, request } from "./research";

use([
  ScatterChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  CanvasRenderer,
]);

const algorithms = {
  kmeans: "K-Means",
  dummy: "DummyRegressor",
  linear: "Linear Regression",
  ridge: "Ridge Regression",
};
const status = {
  queued: "В очереди",
  running: "Выполняется",
  completed: "Завершён",
  failed: "Ошибка",
  stopped: "Остановлен",
};
const label = (algorithm: string) =>
  algorithms[algorithm as keyof typeof algorithms] ?? algorithm;
const display = (value: number | undefined | null) =>
  value == null ? "—" : number.format(value);
const ongoing = (job: Job) => ["queued", "running"].includes(job.status);

function Scatter({ report, residual }: { report: Report; residual: boolean }) {
  const surface = useRef<HTMLDivElement>(null);
  const theme = useVisualTheme();
  useEffect(() => {
    if (!surface.current) return;
    const cluster = report.points ?? [];
    const predictions = (report.predictions ?? []).filter(
      (item) => item.partition === "test",
    );
    if (!cluster.length && !predictions.length) return;
    const colors = analyticalColors().categorical;
    const chart = init(surface.current);
    chart.setOption(
      themedChart({
        legend: { top: 0 },
        tooltip: { trigger: "item", renderMode: "richText" },
        grid: { left: 85, right: 40, top: 42, bottom: 48 },
        xAxis: {
          type: "value",
          nameLocation: "middle",
          nameGap: 27,
          name: cluster.length ? "PCA 1" : "Факт, " + report.currency,
          scale: true,
        },
        yAxis: {
          type: "value",
          nameLocation: "middle",
          nameGap: 60,
          name: cluster.length
            ? "PCA 2"
            : (residual ? "Остаток, " : "Прогноз, ") + report.currency,
          scale: true,
        },
        series: cluster.length
          ? [...new Set(cluster.map((item) => item.cluster))]
              .sort((a, b) => a - b)
              .map((group) => ({
                name: "Кластер " + (group + 1),
                type: "scatter",
                data: cluster
                  .filter((point) => point.cluster === group)
                  .map((point) => [point.x, point.y]),
                symbolSize: 9,
                symbol: seriesSymbols[group % seriesSymbols.length],
                itemStyle: { color: colors[group % colors.length] },
              }))
          : [
              {
                name: "Контрольная выборка",
                type: "scatter",
                symbolSize: 9,
                itemStyle: { color: colors[0] },
                data: predictions.map((item) => [
                  item.actual,
                  residual ? item.residual : item.prediction,
                ]),
              },
            ],
      }),
    );
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(surface.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [report, residual, theme]);
  if (!report.points?.length && !report.predictions?.length) return null;
  return (
    <div
      className="chart studio-plot"
      aria-label={
        report.points
          ? "Проекция кластеров PCA"
          : residual
            ? "Остатки модели"
            : "Факт и прогноз"
      }
      role="img"
      ref={surface}
    />
  );
}

function Results({ job }: { job: Job }) {
  const [residual, setResidual] = useState(false);
  const result = job.result;
  if (!result) return null;
  return (
    <>
      {result.profiles && (
        <Panel title="Кластеры">
          <Metrics
            items={[
              { label: "Наблюдения", value: result.rows },
              { label: "Инерция", value: display(result.inertia) },
              { label: "Silhouette", value: display(result.silhouette) },
            ]}
          />
          <Scatter report={result} residual={false} />
          <DataTable
            title="Профили кластеров"
            columns={["Кластер", "Численность", "Профиль признаков"]}
          >
            {result.profiles.map((profile) => (
              <tr key={profile.cluster}>
                <th scope="row">{profile.cluster + 1}</th>
                <td>{profile.count}</td>
                <td>
                  {Object.entries(profile.features).map(([key, item]) => (
                    <div key={key}>
                      {key} · {item.mode ?? display(item.mean)} (n ={" "}
                      {item.valid})
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </DataTable>
        </Panel>
      )}
      {result.metrics && (
        <Panel title="Метрики цены предложения">
          <p>
            Валюта {result.currency}. Обучение {result.split_counts?.train},
            валидация {result.split_counts?.validation}, тест{" "}
            {result.split_counts?.test}. Синтетические наблюдения.
          </p>
          <DataTable
            title="Метрики и DummyRegressor"
            columns={[
              "Часть",
              "Модель",
              "MAE",
              "RMSE",
              "R²",
              "Median AE",
              "MAPE, %",
            ]}
          >
            {Object.entries(result.metrics).flatMap(([phase, scores]) =>
              Object.entries(scores).map(([key, values]) => (
                <tr key={phase + key}>
                  <td>{phase === "test" ? "Тест" : "Валидация"}</td>
                  <th scope="row">
                    {key === "model"
                      ? label(job.command.algorithm)
                      : "DummyRegressor"}
                  </th>
                  <td>{display(values.mae)}</td>
                  <td>{display(values.rmse)}</td>
                  <td>{display(values.r2)}</td>
                  <td>{display(values.medae)}</td>
                  <td>{display(values.mape_pct)}</td>
                </tr>
              )),
            )}
          </DataTable>
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={residual}
              onChange={(event) => setResidual(event.currentTarget.checked)}
            />{" "}
            Показать остатки
          </label>
          <Scatter report={result} residual={residual} />
          <details className="expand">
            <summary>Факт, прогноз и остатки</summary>
            <DataTable
              title="Ошибки отдельных наблюдений"
              columns={["Строка", "Часть", "Факт", "Прогноз", "Остаток"]}
            >
              {result.predictions?.map((item) => (
                <tr key={item.row}>
                  <th scope="row">{item.row}</th>
                  <td>{item.partition}</td>
                  <td>{display(item.actual)}</td>
                  <td>{display(item.prediction)}</td>
                  <td>{display(item.residual)}</td>
                </tr>
              ))}
            </DataTable>
          </details>
        </Panel>
      )}
      {job.resource_usage && (
        <Panel title="Ресурсы запуска">
          <p>
            {display(job.resource_usage.seconds)} с ·{" "}
            {display(job.resource_usage.peak_rss_bytes / 1024 ** 2)} МиБ RSS ·{" "}
            {job.resource_usage.threads} потока
          </p>
          {job.artifact_manifest && (
            <p className="studio-hash">
              SHA-256 модели {job.artifact_manifest.sha256}
            </p>
          )}
        </Panel>
      )}
    </>
  );
}

function Workspace({
  dataset,
  index,
}: {
  dataset: Dataset;
  index: FeatureIndex;
}) {
  const admissible = dataset.manifest.definitions.filter(
    (item) => item.purpose === "predictor",
  );
  const [features, setFeatures] = useState(admissible.map((item) => item.id));
  const [algorithm, setAlgorithm] = useState<keyof typeof algorithms>("ridge");
  const [seed, setSeed] = useState(42);
  const [split, setSplit] = useState("grouped");
  const [clusters, setClusters] = useState(3);
  const [alpha, setAlpha] = useState(1);
  const [job, setJob] = useState<Job>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [baseline, setBaseline] = useState("");
  const load = useCallback(
    (signal: AbortSignal) =>
      request<{ items: Job[] }>(mlPath + "?feature_dataset_id=" + dataset.id, {
        signal,
      }),
    [dataset.id],
  );
  const history = useApi(dataset.id + ":" + (job?.status ?? "idle"), load);
  const active = job && ongoing(job) ? job.id : "";

  useEffect(() => {
    if (!active) return;
    let enabled = true;
    let timer = 0;
    const poll = async () => {
      try {
        const result = await request<Job>(mlPath + "/" + active);
        if (!enabled) return;
        setJob(result);
        if (ongoing(result)) timer = window.setTimeout(() => void poll(), 700);
      } catch (problem) {
        if (enabled) setError(problem);
      }
    };
    timer = window.setTimeout(() => void poll(), 350);
    return () => {
      enabled = false;
      window.clearTimeout(timer);
    };
  }, [active]);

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
  const open = (id: string) =>
    perform(async () => setJob(await request<Job>(mlPath + "/" + id)));

  return (
    <>
      {error !== undefined && <ErrorNotice error={error} />}
      <Panel title="Новый эксперимент">
        <p>
          {propertyLabels[index.property_type]} · {dataset.quality.rows}{" "}
          наблюдений ·{" "}
          {dataset.manifest.source_class === "synthetic"
            ? "Синтетический набор"
            : "Тренировка доступна на синтетических наборах"}
        </p>
        <div className="record-filters">
          <label className="field">
            <span>Алгоритм</span>
            <select
              value={algorithm}
              onChange={(event) =>
                setAlgorithm(
                  event.currentTarget.value as keyof typeof algorithms,
                )
              }
            >
              {Object.entries(algorithms).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Начальное число генератора (seed)</span>
            <input
              type="number"
              min="0"
              max="4294967295"
              value={seed}
              onChange={(event) => setSeed(Number(event.currentTarget.value))}
            />
          </label>
          <label className="field">
            <span>Целевая переменная</span>
            <select
              value={algorithm === "kmeans" ? "" : "offer_price"}
              disabled
            >
              <option value="">Группировка без цели</option>
              <option value="offer_price">Цена предложения</option>
            </select>
          </label>
          {algorithm === "kmeans" ? (
            <label className="field">
              <span>Число кластеров</span>
              <input
                type="number"
                min="2"
                max="12"
                value={clusters}
                onChange={(event) =>
                  setClusters(Number(event.currentTarget.value))
                }
              />
            </label>
          ) : (
            <label className="field">
              <span>Разбиение</span>
              <select
                value={split}
                onChange={(event) => setSplit(event.currentTarget.value)}
              >
                <option value="grouped">По группам объектов</option>
                <option value="temporal">По времени</option>
                <option value="spatial">По пространственным блокам</option>
              </select>
            </label>
          )}
          {algorithm === "ridge" && (
            <label className="field">
              <span>Коэффициент регуляризации (alpha)</span>
              <input
                type="number"
                min="0.000001"
                step="any"
                value={alpha}
                onChange={(event) =>
                  setAlpha(Number(event.currentTarget.value))
                }
              />
            </label>
          )}
        </div>
        <fieldset className="studio-predictors">
          <legend>Признаки</legend>
          {admissible.map((item) => (
            <label className="checkbox-field" key={item.id}>
              <input
                type="checkbox"
                checked={features.includes(item.id)}
                onChange={(event) =>
                  setFeatures(
                    event.currentTarget.checked
                      ? [...features, item.id]
                      : features.filter((id) => id !== item.id),
                  )
                }
              />
              {item.name}
            </label>
          ))}
        </fieldset>
        <ActionButton
          className="button button--primary"
          disabled={
            busy ||
            !!active ||
            !features.length ||
            dataset.manifest.source_class !== "synthetic"
          }
          onClick={() =>
            void perform(async () => {
              setJob(
                await send<Job>(mlPath, {
                  feature_dataset_id: dataset.id,
                  features,
                  algorithm,
                  seed,
                  split,
                  clusters,
                  alpha,
                  target: algorithm === "kmeans" ? null : "offer_price",
                }),
              );
              history.retry();
            })
          }
        >
          Запустить эксперимент
        </ActionButton>
      </Panel>
      {job && (
        <>
          <Panel title={label(job.command.algorithm)}>
            <p role="status">
              {status[job.status]} · {job.progress}%{" "}
              {job.error_code && "· " + job.error_code}
            </p>
            <p className="studio-hash">{job.id}</p>
            {ongoing(job) && (
              <ActionButton
                className="button button--secondary"
                disabled={busy}
                onClick={() =>
                  void perform(async () =>
                    setJob(await send<Job>(mlPath + "/" + job.id + "/stop")),
                  )
                }
              >
                Остановить
              </ActionButton>
            )}
          </Panel>
          <Results job={job} />
        </>
      )}
      <Panel
        title="История и сравнение"
        action={
          <ActionButton
            className="button button--secondary"
            onClick={history.retry}
          >
            Обновить историю
          </ActionButton>
        }
      >
        <DataView result={history}>
          {({ items }) => {
            const reference = items.find((item) => item.id === baseline);
            return (
              <>
                <label className="field">
                  <span>Опорный запуск для сравнения MAE</span>
                  <select
                    value={baseline}
                    onChange={(event) => setBaseline(event.currentTarget.value)}
                  >
                    <option value="">Выберите</option>
                    {items
                      .filter((item) => item.test_metrics)
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {label(item.command.algorithm)} ·{" "}
                          {item.id.slice(0, 8)}
                        </option>
                      ))}
                  </select>
                </label>
                <DataTable
                  title="История экспериментов"
                  columns={[
                    "Алгоритм",
                    "Статус",
                    "Признаки",
                    "MAE теста",
                    "Δ MAE к опорному",
                    "Запуск",
                  ]}
                >
                  {items.map((item) => (
                    <tr key={item.id}>
                      <th scope="row">{label(item.command.algorithm)}</th>
                      <td>{status[item.status]}</td>
                      <td>{item.command.features.join(", ")}</td>
                      <td>{display(item.test_metrics?.model.mae)}</td>
                      <td>
                        {item.test_metrics &&
                        reference?.test_metrics &&
                        item.split_id === reference.split_id
                          ? display(
                              item.test_metrics.model.mae -
                                reference.test_metrics.model.mae,
                            )
                          : "—"}
                      </td>
                      <td>
                        <ActionButton
                          className="button button--secondary"
                          onClick={() => void open(item.id)}
                        >
                          Открыть {item.id.slice(0, 8)}
                        </ActionButton>
                      </td>
                    </tr>
                  ))}
                </DataTable>
              </>
            );
          }}
        </DataView>
      </Panel>
    </>
  );
}

function Study({ entry }: { entry: FeatureIndex }) {
  const load = useCallback(() => requestDataset(entry.id), [entry.id]);
  const result = useApi(entry.id, load);
  return (
    <DataView result={result}>
      {(dataset) => (
        <Workspace key={entry.id} dataset={dataset} index={entry} />
      )}
    </DataView>
  );
}

export default function MachineLearningLab() {
  const index = useApi("feature-datasets", listFeatures);
  const [segment, setSegment] = useState<Segment | "">("");
  const [chosen, setChosen] = useState(
    new URLSearchParams(window.location.search).get("feature") ?? "",
  );
  return (
    <div className="data-stack">
      <DataView result={index}>
        {({ items }) => {
          const visible = items.filter(
            (item) => !segment || item.property_type === segment,
          );
          const entry =
            visible.find((item) => item.id === chosen) ?? visible[0];
          return (
            <>
              <Panel title="Набор признаков">
                <div className="record-filters">
                  <label className="field">
                    <span>Тип недвижимости</span>
                    <select
                      value={segment}
                      onChange={(event) =>
                        setSegment(event.currentTarget.value as Segment | "")
                      }
                    >
                      <option value="">Все типы</option>
                      {(
                        [
                          "apartment",
                          "residential_house",
                          "land_parcel",
                        ] as const
                      ).map((key) => (
                        <option key={key} value={key}>
                          {propertyLabels[key]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span>Набор признаков</span>
                    <select
                      value={entry?.id ?? ""}
                      onChange={(event) => setChosen(event.currentTarget.value)}
                    >
                      {!entry && <option value="">Нет версий</option>}
                      {visible.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name} · {propertyLabels[item.property_type]} ·{" "}
                          {item.id.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {!entry && (
                  <a
                    className="button button--secondary"
                    href="/research/features"
                  >
                    В Feature Engineering Studio
                  </a>
                )}
              </Panel>
              {entry && <Study key={entry.id} entry={entry} />}
            </>
          );
        }}
      </DataView>
    </div>
  );
}
