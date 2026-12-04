import { ActionButton } from "./component-ui";
import { useState } from "react";
import { DataTable, DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import {
  loadCatalogue,
  requestDataset,
  send,
  type Dataset,
  type Datum,
  type Definition,
  type Matrix,
  type Segment,
} from "./feature-api";
import { number, propertyLabels } from "./research";

const segments: Segment[] = ["apartment", "residential_house", "land_parcel"];
const categories: Record<string, string> = {
  raw: "Исходный",
  normalized: "Нормализованный",
  calculated: "Расчётный",
  ai_extracted: "AI-кандидат",
  operator_selected: "Проверен оператором",
  externally_verified: "Внешняя сверка",
  spatial: "GIS",
  target: "Цель",
};
const purpose = {
  predictor: "Предиктор",
  description: "Только описание",
  target: "Цель",
};
const text = (value?: Datum) =>
  value == null
    ? "—"
    : typeof value === "number"
      ? number.format(value)
      : typeof value === "boolean"
        ? value
          ? "Да"
          : "Нет"
        : value;
const ids = (input: string) =>
  input
    .trim()
    .split(/[\s,]+/)
    .filter(Boolean);

function MatrixOutput({ matrix }: { matrix: Matrix }) {
  const { quality, items } = matrix;
  const fields = Object.keys(quality.features);
  return (
    <>
      <Panel title="Профиль качества">
        <p>
          Строк в версии: {quality.rows} · Пропусков:{" "}
          {Object.values(quality.features).reduce(
            (total, field) => total + field.missing,
            0,
          )}
        </p>
        <DataTable
          title="Профиль качества"
          columns={[
            "Признак",
            "Допустимо",
            "Пропуски",
            "Уникальных",
            "Мин / макс",
            "Среднее",
            "Медиана",
            "Q1 / Q3",
            "Константа",
          ]}
        >
          {Object.entries(quality.features).map(([id, field]) => (
            <tr key={id}>
              <th scope="row">{id}</th>
              <td>{field.valid}</td>
              <td>{field.missing}</td>
              <td>{field.unique}</td>
              <td>
                {text(field.min)} / {text(field.max)}
              </td>
              <td>{text(field.mean)}</td>
              <td>{text(field.median)}</td>
              <td>
                {text(field.q1)} / {text(field.q3)}
              </td>
              <td>{text(field.constant)}</td>
            </tr>
          ))}
        </DataTable>
        <details className="expand">
          <summary>Распределения и диагностика</summary>
          <DataTable
            title="Распределения"
            columns={["Признак", "Интервал или значение", "Частота"]}
          >
            {fields.flatMap((id) =>
              (quality.features[id]?.distribution ?? []).map((bin, i) => (
                <tr key={id + i}>
                  <td>{id}</td>
                  <td>
                    {bin.value !== undefined
                      ? text(bin.value)
                      : [bin.from, bin.to].map(text).join(" – ")}
                  </td>
                  <td>{bin.count}</td>
                </tr>
              )),
            )}
          </DataTable>
          <p>
            Корреляции по парным наблюдениям показывают статистическую связь.
          </p>
          <ul>
            {quality.correlations.map((item) => (
              <li key={item.left + item.right}>
                {item.left} / {item.right}: r = {text(item.r)} (n = {item.pairs}
                )
              </li>
            ))}
          </ul>
          <p>
            Совпадающие столбцы:{" "}
            {quality.duplicates.map((pair) => pair.join(" / ")).join(", ") ||
              "—"}
          </p>
          {Object.entries({
            ...quality.spatial_coverage,
            ...quality.warnings,
            ...quality.excluded,
          }).map(([key, count]) => (
            <p key={key}>
              {key}: {count}
            </p>
          ))}
        </details>
      </Panel>
      <Panel title="Аналитическая таблица">
        <DataTable title="Матрица признаков" columns={["Строка", ...fields]}>
          {items.map((item) => (
            <tr key={String(item.source_row)}>
              <th scope="row">{text(item.source_row)}</th>
              {fields.map((field) => (
                <td key={field}>{text(item[field])}</td>
              ))}
            </tr>
          ))}
        </DataTable>
      </Panel>
    </>
  );
}

export default function FeatureStudio({ version }: { version: string }) {
  const catalogue = useApi("feature-catalogue", loadCatalogue);
  const [segment, setSegment] = useState<Segment>("apartment");
  const [selected, setSelected] = useState<Record<string, number>>({
    area_m2: 1,
    rooms: 1,
    built_year: 1,
  });
  const [filter, setFilter] = useState("");
  const [gis, setGis] = useState("");
  const [ai, setAi] = useState("");
  const [policy, setPolicy] = useState("structured");
  const [spatialPolicy, setSpatialPolicy] = useState("as_of");
  const [region, setRegion] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [anomaly, setAnomaly] = useState("exclude");
  const [formula, setFormula] = useState({
    feature_id: "",
    name: "",
    expression: "",
    unit: "",
  });
  const [formulaResult, setFormulaResult] = useState<
    Matrix & { definition: Definition }
  >();
  const [preview, setPreview] = useState<Matrix>();
  const [saved, setSaved] = useState<Dataset>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [storedId, setStoredId] = useState(
    new URLSearchParams(window.location.search).get("feature") ?? "",
  );
  const output = saved ?? preview;

  const command = {
    dataset_version_id: version,
    property_type: segment,
    feature_ids: Object.keys(selected),
    versions: selected,
    spatial_run_ids: ids(gis),
    ai_run_ids: policy === "structured" ? [] : ids(ai),
    ai_policy: policy,
    spatial_policy: spatialPolicy,
    anomaly,
    region: region || null,
    from_date: from || null,
    to_date: to || null,
  };
  const recipe = {
    ...formula,
    unit: formula.unit || null,
    property_type: segment,
  };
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
  const open = async (id: string, offset = 0) => {
    const dataset = await requestDataset(id, offset);
    setSaved(dataset);
    setStoredId(dataset.id);
  };
  const exportRows = () =>
    perform(async () => {
      if (!saved?.export_allowed) return;
      const result = await requestDataset(saved.id, 0, true);
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(result.items, null, 2)], {
          type: "application/json",
        }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "reip-features-" + saved.id + ".json";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });

  return (
    <div className="data-stack">
      {error !== undefined && <ErrorNotice error={error} />}
      <Panel title="Каталог признаков">
        <div className="record-filters">
          <label className="field">
            <span>Тип недвижимости</span>
            <select
              value={segment}
              onChange={(event) => {
                const next = event.currentTarget.value as Segment;
                setSegment(next);
                setSelected({ area_m2: 1 });
                setPreview(undefined);
                setFormulaResult(undefined);
              }}
            >
              {segments.map((key) => (
                <option key={key} value={key}>
                  {propertyLabels[key]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Поиск признаков</span>
            <input
              value={filter}
              onChange={(event) => setFilter(event.currentTarget.value)}
            />
          </label>
        </div>
        <DataView result={catalogue}>
          {({ builtins, formulas }) => (
            <div className="studio-catalogue">
              <DataTable
                title="Каталог признаков"
                columns={[
                  "Выбор",
                  "Признак",
                  "Происхождение",
                  "Версия",
                  "Назначение",
                ]}
              >
                {[...builtins, ...formulas]
                  .filter(
                    (item) =>
                      item.property_types.includes(segment) &&
                      (
                        item.name +
                        " " +
                        item.id +
                        " " +
                        categories[item.category]
                      )
                        .toLowerCase()
                        .includes(filter.trim().toLowerCase()),
                  )
                  .map((item) => (
                    <tr key={item.id + item.version}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={item.id + " v" + item.version}
                          checked={selected[item.id] === item.version}
                          onChange={(event) => {
                            const next = { ...selected };
                            if (event.currentTarget.checked)
                              next[item.id] = item.version;
                            else delete next[item.id];
                            setSelected(next);
                          }}
                        />
                      </td>
                      <th scope="row" title={item.description}>
                        {item.name}
                        {item.unit ? " · " + item.unit : ""}
                        <br />
                        <small>{item.id}</small>
                      </th>
                      <td>{categories[item.category] ?? item.category}</td>
                      <td>{item.version}</td>
                      <td>{purpose[item.purpose]}</td>
                    </tr>
                  ))}
              </DataTable>
            </div>
          )}
        </DataView>
      </Panel>
      <Panel title="Расчётный признак">
        <div className="record-filters">
          {(
            [
              ["feature_id", "Идентификатор"],
              ["name", "Название"],
              ["expression", "Формула"],
              ["unit", "Единица"],
            ] as const
          ).map(([key, label]) => (
            <label className="field" key={key}>
              <span>{label}</span>
              <input
                value={formula[key]}
                placeholder={
                  key === "feature_id"
                    ? "f_area"
                    : key === "expression"
                      ? "area_m2 * 2"
                      : undefined
                }
                onChange={(event) =>
                  setFormula({ ...formula, [key]: event.currentTarget.value })
                }
              />
            </label>
          ))}
        </div>
        <div className="form-actions">
          <ActionButton
            className="button button--secondary"
            disabled={busy || !formula.expression}
            onClick={() =>
              void perform(async () =>
                setFormulaResult(
                  await send("/features/formulas/preview", {
                    formula: recipe,
                    dataset_version_id: version,
                  }),
                ),
              )
            }
          >
            Проверить формулу
          </ActionButton>
          <ActionButton
            className="button button--secondary"
            disabled={busy || !formula.expression}
            onClick={() =>
              void perform(async () => {
                await send("/features/formulas", recipe);
                catalogue.retry();
              })
            }
          >
            Сохранить версию формулы
          </ActionButton>
        </div>
        {formulaResult && (
          <p role="status">
            {formulaResult.definition.id} · версия{" "}
            {formulaResult.definition.version} · первые значения:{" "}
            {formulaResult.items
              .slice(0, 5)
              .map((item) => text(item[formulaResult.definition.id]))
              .join(", ")}
          </p>
        )}
      </Panel>
      <Panel title="Сформировать Feature Dataset">
        <div className="record-filters">
          <label className="field">
            <span>Политика AI</span>
            <select
              value={policy}
              onChange={(event) => setPolicy(event.currentTarget.value)}
            >
              <option value="structured">Структурированные поля</option>
              <option value="reviewed">
                Решения оператора и внешняя сверка
              </option>
              <option value="verified">Внешняя сверка</option>
              <option value="experimental">AI-кандидаты для описания</option>
            </select>
          </label>
          <label className="field">
            <span>ID запусков AI</span>
            <input
              value={ai}
              onChange={(event) => setAi(event.currentTarget.value)}
              disabled={policy === "structured"}
            />
          </label>
          <label className="field">
            <span>ID пространственных расчётов</span>
            <input
              value={gis}
              onChange={(event) => setGis(event.currentTarget.value)}
            />
          </label>
          <label className="field">
            <span>Политика GIS</span>
            <select
              value={spatialPolicy}
              onChange={(event) => setSpatialPolicy(event.currentTarget.value)}
            >
              <option value="as_of">На дату наблюдения</option>
              <option value="descriptive_preview">Описательный просмотр</option>
            </select>
          </label>
          <label className="field">
            <span>Регион</span>
            <input
              value={region}
              onChange={(event) => setRegion(event.currentTarget.value)}
            />
          </label>
          <label className="field">
            <span>Дата с</span>
            <input
              type="date"
              value={from}
              onChange={(event) => setFrom(event.currentTarget.value)}
            />
          </label>
          <label className="field">
            <span>Дата по</span>
            <input
              type="date"
              value={to}
              onChange={(event) => setTo(event.currentTarget.value)}
            />
          </label>
          <label className="field">
            <span>Аномальные наблюдения</span>
            <select
              value={anomaly}
              onChange={(event) => setAnomaly(event.currentTarget.value)}
            >
              <option value="exclude">Исключить</option>
              <option value="retain_flagged">Сохранить с отметками</option>
            </select>
          </label>
        </div>
        <div className="form-actions">
          <ActionButton
            className="button button--secondary"
            disabled={busy || !command.feature_ids.length}
            onClick={() =>
              void perform(async () => {
                setPreview(await send("/features/preview", command));
                setSaved(undefined);
              })
            }
          >
            Предпросмотр матрицы
          </ActionButton>
          <ActionButton
            className="button button--primary"
            disabled={busy || !command.feature_ids.length}
            onClick={() =>
              void perform(async () => {
                const result = await send<{ id: string }>(
                  "/features/datasets",
                  command,
                );
                await open(result.id);
              })
            }
          >
            Создать Feature Dataset
          </ActionButton>
        </div>
      </Panel>
      <Panel title="Сохранённая версия">
        <div className="form-actions">
          <label className="field">
            <span>ID набора признаков</span>
            <input
              value={storedId}
              onChange={(event) => setStoredId(event.currentTarget.value)}
            />
          </label>
          <ActionButton
            className="button button--secondary"
            disabled={busy || !storedId}
            onClick={() => void perform(() => open(storedId))}
          >
            Открыть версию
          </ActionButton>
          {saved?.export_allowed && (
            <ActionButton
              className="button button--secondary"
              disabled={busy}
              onClick={() => void exportRows()}
            >
              Скачать JSON
            </ActionButton>
          )}
          {saved && (
            <a
              className="button button--secondary"
              href={"/research/ml?feature=" + saved.id}
            >
              В Machine Learning Lab
            </a>
          )}
        </div>
        {saved && (
          <>
            <p className="studio-hash">
              SHA-256 манифеста {saved.recipe_sha256}
            </p>
            <div className="form-actions">
              <ActionButton
                className="button button--secondary"
                disabled={busy || saved.offset === 0}
                onClick={() =>
                  void perform(() => open(saved.id, saved.offset - 50))
                }
              >
                Назад
              </ActionButton>
              <ActionButton
                className="button button--secondary"
                disabled={busy || saved.offset + 50 >= saved.quality.rows}
                onClick={() =>
                  void perform(() => open(saved.id, saved.offset + 50))
                }
              >
                Следующие строки
              </ActionButton>
            </div>
          </>
        )}
      </Panel>
      {output && <MatrixOutput matrix={output} />}
    </div>
  );
}
