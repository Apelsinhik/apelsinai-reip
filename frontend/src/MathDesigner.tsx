import { ActionButton } from "./component-ui";
import { useState, type ReactNode } from "react";
import { DataTable, Panel } from "./data-ui";
import {
  send,
  type Dataset,
  type Datum,
  type FeatureIndex,
} from "./feature-api";
import {
  mathPath,
  type Draft,
  type Factor,
  type ModelKind,
  type ModelRecord,
  type Preview,
} from "./math-api";
import { number } from "./research";

export const modelKinds: Record<ModelKind, string> = {
  formula: "Модель по формуле",
  weighted_index: "Взвешенный индекс",
  scoring: "Многокритериальная оценка",
  adjustment: "Корректирующие коэффициенты",
  scenario: "Сценарная модель",
  comparative: "Сравнительная модель",
};
const methods = {
  min_max: "Min–max",
  z_score: "Z-score",
  fixed: "Фиксированная шкала",
  scoring: "Пороговая балльная шкала",
  threshold: "Порог",
  inverse: "Обратное преобразование",
};
export const val = (value?: Datum) =>
  value == null
    ? "—"
    : typeof value === "number"
      ? number.format(value)
      : String(value);
export function Field({
  name,
  children,
}: {
  name: string;
  children: ReactNode;
}) {
  return (
    <label className="field">
      <span>{name}</span>
      {children}
    </label>
  );
}

export function parseJson(input: string): Record<string, unknown> {
  const value: unknown = JSON.parse(input);
  if (value === null || typeof value !== "object" || Array.isArray(value))
    throw new Error("Введите объект JSON.");
  return value as Record<string, unknown>;
}

function initial(entry: FeatureIndex): Draft {
  return {
    name: "",
    description: "",
    author: "Локальный аналитик",
    property_type: entry.property_type,
    feature_dataset_id: entry.id,
    model_type: "formula",
    purpose: "descriptive",
    result_type: "numeric",
    output_unit: null,
    currency: null,
    missing: "unknown",
    features: [],
    expression: "",
    equal_weights: false,
    factors: {},
    parameters: {},
    coefficients: {},
    coefficient_order: [],
    dependencies: {},
    constraints: {},
    imputation: {},
    categories: [],
    restrictions: "",
    training_experiment_id: null,
  };
}

const advancedKeys = [
  "parameters",
  "coefficients",
  "coefficient_order",
  "dependencies",
  "constraints",
  "imputation",
  "categories",
  "training_experiment_id",
] as const;
function advancedSettings(draft: Draft) {
  return JSON.stringify(
    Object.fromEntries(advancedKeys.map((key) => [key, draft[key]])),
    null,
    2,
  );
}

function Factors({
  factors,
  options,
  onChange,
}: {
  factors: Record<string, Factor>;
  options: string[];
  onChange: (rows: Record<string, Factor>) => void;
}) {
  const update = (key: string, change: Partial<Factor>) => {
    const row = factors[key];
    if (row) onChange({ ...factors, [key]: { ...row, ...change } });
  };
  return (
    <>
      <div className="form-actions">
        <ActionButton
          className="button button--secondary"
          disabled={!options.length || Object.keys(factors).length >= 12}
          onClick={() => {
            const key = Array.from(
              { length: 12 },
              (_, i) => "factor_" + (i + 1),
            ).find((key) => !factors[key]);
            const input =
              options.find(
                (id) => !Object.values(factors).some((row) => row.input === id),
              ) ?? options[0];
            if (key && input)
              onChange({
                ...factors,
                [key]: {
                  input,
                  weight: 1,
                  enabled: true,
                  direction: "benefit",
                  method: "fixed",
                  lower: 0,
                  upper: 100,
                  threshold: 25,
                  scale: 100,
                  steps: [
                    [0, 0],
                    [50, 1],
                  ],
                  out_of_range: "clip",
                },
              });
          }}
        >
          Добавить фактор
        </ActionButton>
      </div>
      {Object.entries(factors).map(([key, row]) => (
        <fieldset key={key} className="math-factor">
          <legend>{key}</legend>
          <div className="record-filters">
            <Field name="Вход фактора">
              <select
                value={row.input}
                onChange={(e) => update(key, { input: e.currentTarget.value })}
              >
                {[...new Set([...options, row.input])].map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </Field>
            <Field name="Метод нормализации">
              <select
                value={row.method}
                onChange={(e) => update(key, { method: e.currentTarget.value })}
              >
                {Object.entries(methods).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field name="Направление">
              <select
                value={row.direction}
                onChange={(e) =>
                  update(key, {
                    direction: e.currentTarget.value as Factor["direction"],
                  })
                }
              >
                <option value="benefit">Больше — выше результат</option>
                <option value="cost">Меньше — выше результат</option>
              </select>
            </Field>
            <Field name="Вес">
              <input
                type="number"
                min="0"
                step="any"
                value={row.weight}
                onChange={(e) =>
                  update(key, { weight: Number(e.currentTarget.value) })
                }
              />
            </Field>
            {row.method === "fixed" && (
              <>
                <Field name="Нижняя граница">
                  <input
                    type="number"
                    step="any"
                    value={row.lower}
                    onChange={(e) =>
                      update(key, { lower: Number(e.currentTarget.value) })
                    }
                  />
                </Field>
                <Field name="Верхняя граница">
                  <input
                    type="number"
                    step="any"
                    value={row.upper}
                    onChange={(e) =>
                      update(key, { upper: Number(e.currentTarget.value) })
                    }
                  />
                </Field>
              </>
            )}
            {row.method === "threshold" && (
              <Field name="Значение порога">
                <input
                  type="number"
                  step="any"
                  value={row.threshold}
                  onChange={(e) =>
                    update(key, { threshold: Number(e.currentTarget.value) })
                  }
                />
              </Field>
            )}
            {row.method === "inverse" && (
              <Field name="Масштаб">
                <input
                  type="number"
                  step="any"
                  min="0.000001"
                  value={row.scale}
                  onChange={(e) =>
                    update(key, { scale: Number(e.currentTarget.value) })
                  }
                />
              </Field>
            )}
            {row.method === "scoring" && (
              <Field name="Границы и баллы">
                <input
                  defaultValue={row.steps
                    .map(([x, y]) => x + ":" + y)
                    .join(", ")}
                  onChange={(e) =>
                    update(key, {
                      steps: e.currentTarget.value.split(",").map((step) => {
                        const [a, b] = step.split(":");
                        return [Number(a), Number(b)];
                      }),
                    })
                  }
                />
              </Field>
            )}
            {(row.method === "fixed" || row.method === "min_max") && (
              <Field name="За пределами шкалы">
                <select
                  value={row.out_of_range}
                  onChange={(e) =>
                    update(key, {
                      out_of_range: e.currentTarget
                        .value as Factor["out_of_range"],
                    })
                  }
                >
                  <option value="clip">Ограничить</option>
                  <option value="unknown">Оставить пропуск</option>
                </select>
              </Field>
            )}
          </div>
          <div className="form-actions">
            <label className="checkbox-field">
              <input
                type="checkbox"
                checked={row.enabled}
                onChange={(e) =>
                  update(key, { enabled: e.currentTarget.checked })
                }
              />{" "}
              Включить фактор
            </label>
            <ActionButton
              className="button button--secondary"
              onClick={() =>
                onChange(
                  Object.fromEntries(
                    Object.entries(factors).filter(([id]) => id !== key),
                  ),
                )
              }
            >
              Удалить фактор
            </ActionButton>
          </div>
        </fieldset>
      ))}
    </>
  );
}

export default function MathDesigner({
  dataset,
  entry,
  edit,
  busy,
  perform,
  onSave,
}: {
  dataset: Dataset;
  entry: FeatureIndex;
  edit?: ModelRecord;
  busy: boolean;
  perform: (action: () => Promise<void>) => void;
  onSave: (record: ModelRecord) => void;
}) {
  const [draft, setDraft] = useState(
    edit?.definition.node.definition ?? initial(entry),
  );
  const [options, setOptions] = useState(() => advancedSettings(draft));
  const [preview, setPreview] = useState<Preview>();
  const [isDraft, setIsDraft] = useState(false);
  const weighted =
    draft.model_type === "weighted_index" || draft.model_type === "scoring";
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((previous) => ({ ...previous, [key]: value }));
  const command = () => {
    const advanced = parseJson(options);
    return {
      ...draft,
      ...Object.fromEntries(
        advancedKeys
          .filter((key) => key in advanced)
          .map((key) => [key, advanced[key]]),
      ),
      expression: weighted ? null : draft.expression,
      factors: weighted ? draft.factors : {},
      output_unit: draft.output_unit || null,
      currency: draft.currency || null,
    };
  };
  const fields = dataset.manifest.definitions;
  const numeric = fields
    .filter(
      (item) => item.data_type === "number" && draft.features.includes(item.id),
    )
    .map((item) => item.id);
  return (
    <>
      <Panel title={edit ? "Новая версия определения" : "Новое определение"}>
        <div className="record-filters">
          <Field name="Название модели">
            <input
              required
              value={draft.name}
              onChange={(e) => set("name", e.currentTarget.value)}
            />
          </Field>
          <Field name="Автор модели">
            <input
              value={draft.author}
              onChange={(e) => set("author", e.currentTarget.value)}
            />
          </Field>
          <Field name="Тип модели">
            <select
              value={draft.model_type}
              onChange={(e) => {
                const kind = e.currentTarget.value as ModelKind;
                setDraft({
                  ...draft,
                  model_type: kind,
                  result_type:
                    kind === "weighted_index"
                      ? "index"
                      : kind === "scoring"
                        ? "score"
                        : "numeric",
                  missing:
                    draft.missing === "redistribute"
                      ? "unknown"
                      : draft.missing,
                });
                setPreview(undefined);
              }}
            >
              {Object.entries(modelKinds).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Field name="Назначение">
            <select
              value={draft.purpose}
              onChange={(e) => set("purpose", e.currentTarget.value)}
            >
              <option value="descriptive">Описательная модель</option>
              <option value="expert">Экспертная оценка</option>
              <option value="predictive">Кандидат в признаки ML</option>
              <option value="scenario">Сценарный расчёт</option>
              <option value="comparative">Сравнение</option>
            </select>
          </Field>
          <Field name="Результат">
            <select
              value={draft.result_type}
              onChange={(e) => set("result_type", e.currentTarget.value)}
            >
              {Object.entries({
                numeric: "Число",
                index: "Индекс",
                score: "Балл",
                coefficient: "Коэффициент",
                money: "Денежный расчёт",
                category: "Категория",
                rank: "Ранг",
              })
                .filter(
                  ([key]) =>
                    !weighted ||
                    ["index", "score", "rank", "category", "numeric"].includes(
                      key,
                    ),
                )
                .map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
            </select>
          </Field>
          <Field name="Единица результата">
            <input
              placeholder="Например, m² или RUB/m²"
              value={draft.output_unit ?? ""}
              onChange={(e) => set("output_unit", e.currentTarget.value)}
            />
          </Field>
          <Field name="Валюта">
            <select
              value={draft.currency ?? ""}
              onChange={(e) => set("currency", e.currentTarget.value)}
            >
              <option value="">Без валюты</option>
              {["RUB", "USD", "EUR", "CNY", "KZT", "BYN", "TRY"].map(
                (value) => (
                  <option key={value}>{value}</option>
                ),
              )}
            </select>
          </Field>
          <Field name="Пропуски">
            <select
              value={draft.missing}
              onChange={(e) => set("missing", e.currentTarget.value)}
            >
              <option value="unknown">Вернуть пропуск</option>
              <option value="reject">Остановить расчёт</option>
              <option value="impute">Явная подстановка</option>
              {weighted && (
                <option value="redistribute">Перераспределить веса</option>
              )}
            </select>
          </Field>
        </div>
        <Field name="Описание модели">
          <textarea
            rows={2}
            maxLength={600}
            value={draft.description}
            onChange={(e) => set("description", e.currentTarget.value)}
          />
        </Field>
        <fieldset className="studio-predictors">
          <legend>Входные признаки</legend>
          {fields.map((field) => (
            <label className="checkbox-field" key={field.id}>
              <input
                type="checkbox"
                aria-label={field.id}
                checked={draft.features.includes(field.id)}
                onChange={(e) =>
                  set(
                    "features",
                    e.currentTarget.checked
                      ? [...draft.features, field.id]
                      : draft.features.filter((key) => key !== field.id),
                  )
                }
              />
              {field.name} {field.unit && "(" + field.unit + ")"}
            </label>
          ))}
        </fieldset>
        {!weighted && (
          <Field name="Формула модели">
            <input
              value={draft.expression ?? ""}
              onChange={(e) => set("expression", e.currentTarget.value)}
              placeholder="area_m2 * factor"
            />
          </Field>
        )}
        {weighted && (
          <>
            <label className="checkbox-field">
              <input
                type="checkbox"
                checked={draft.equal_weights}
                onChange={(e) => set("equal_weights", e.currentTarget.checked)}
              />{" "}
              Равные веса
            </label>
            <Factors
              factors={draft.factors}
              options={numeric}
              onChange={(value) => set("factors", value)}
            />
          </>
        )}
        <details className="expand">
          <summary>Параметры, коэффициенты и зависимости</summary>
          <p>
            Параметр содержит value и unit. Для корректировки задайте operation,
            source, justification и порядок коэффициентов в coefficient_order.
            Зависимость ссылается на ID фиксированной версии модели.
          </p>
          <Field name="Расширенные настройки JSON">
            <textarea
              rows={7}
              value={options}
              onChange={(e) => setOptions(e.currentTarget.value)}
              spellCheck={false}
            />
          </Field>
          <Field name="Ограничения применимости">
            <textarea
              rows={2}
              maxLength={600}
              value={draft.restrictions}
              onChange={(e) => set("restrictions", e.currentTarget.value)}
            />
          </Field>
        </details>
        <div className="form-actions">
          <ActionButton
            className="button button--secondary"
            disabled={busy || !draft.name}
            onClick={() =>
              perform(async () =>
                setPreview(
                  await send(mathPath + "/definitions/preview", command()),
                ),
              )
            }
          >
            Проверить модель
          </ActionButton>
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={isDraft}
              onChange={(e) => setIsDraft(e.currentTarget.checked)}
            />{" "}
            Черновик
          </label>
          <ActionButton
            className="button button--primary"
            disabled={busy || !draft.name}
            onClick={() =>
              perform(async () => {
                const record = await send<ModelRecord>(
                  mathPath +
                    "/definitions" +
                    (edit ? "/" + edit.model_id + "/versions" : ""),
                  { definition: command(), draft: isDraft },
                );
                onSave(record);
              })
            }
          >
            {edit ? "Сохранить новую версию" : "Сохранить модель"}
          </ActionButton>
        </div>
      </Panel>
      {preview && (
        <Panel title="Предпросмотр расчёта">
          <p role="status">
            Размерности проверены · {val(preview.validation_ms)} мс ·{" "}
            {preview.quality.valid} допустимых из {preview.quality.rows}.
          </p>
          <DataTable
            title="Строки предпросмотра"
            columns={["Строка", "Результат", "Покрытие", "Проверки"]}
          >
            {preview.items.map((row) => (
              <tr key={row.source_row}>
                <td>{row.source_row}</td>
                <td>{val(row.value)}</td>
                <td>{val(row.coverage * 100)}%</td>
                <td>{row.issues.join(", ") || "—"}</td>
              </tr>
            ))}
          </DataTable>
        </Panel>
      )}
    </>
  );
}
