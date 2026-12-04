import { ActionButton } from "./component-ui";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ai,
  type Candidate,
  type Decision,
  type Mode,
  type Run,
  type Span,
  type Target,
  type Value,
} from "./ai-api";
import { DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import { fieldLabel, valueLabel } from "./property-ui";
import { propertyLabels, research } from "./research";

const labels: Record<string, string> = {
  elevator: "Лифт",
  balcony: "Балкон или лоджия",
  parking: "Парковка",
  building_material: "Материал дома",
  built_year: "Год постройки",
  ceiling_m: "Высота потолка",
  renovation: "Ремонт",
  bathroom: "Санузел",
  layout: "Планировка",
  transport: "Транспорт",
  land_electricity: "Электроснабжение участка",
  land_gas: "Газоснабжение участка",
  land_water: "Водоснабжение участка",
  land_sewer: "Канализация участка",
};

const localized: Record<string, string> = {
  queued: "В очереди",
  running: "В обработке",
  stop_requested: "Остановка запрошена",
  completed: "Анализ завершён",
  stopped: "Остановлено",
  failed: "Ошибка",
  pending: "Ожидает обработки",
  processed: "Обработано",
  skipped: "Пропущено",
  evidence_validated: "Доказательство проверено",
  extracted_candidate: "Недостаточно доказательств",
  conflicting: "Конфликт",
  rejected: "Доказательство отклонено",
  accept: "Выбрано оператором",
  correct: "Ручное уточнение",
  reject: "Отклонено оператором",
  defer: "Конфликт оставлен открытым",
  verify: "Оператор сверил внешний источник",
  model_unavailable:
    "Локальная Qwen недоступна. Кандидаты правил сохранены. Режим Fast Extraction доступен.",
  model_resource_limit:
    "Для запуска Qwen недоступен заданный резерв ресурсов. Кандидаты правил сохранены.",
  model_runtime_error:
    "Вызов Qwen остановлен или не завершился. Кандидаты правил сохранены.",
  import_busy:
    "Импорт или восстановление заняли ресурс. Кандидаты правил сохранены.",
  invalid_model_response:
    "Ответ Qwen не прошёл проверку формата. Кандидаты правил сохранены.",
  description_too_long_for_model:
    "Описание превышает лимит Qwen. Использованы правила.",
  no_description: "У записи нет описания. Анализ пропущен.",
  unsupported_property_type: "Для этой записи тип недвижимости не определён.",
  record_not_accepted: "Запись исключена из обработки по статусу качества.",
  description_too_long: "Описание превышает лимит прототипа.",
  contradictory_values_in_text: "В описании есть конкурирующие значения.",
  contradicts_structured_value: "Значение расходится с исходным полем.",
  missing_or_nonunique_span:
    "Цитата отсутствует или встречается несколько раз.",
  nonfactual_scope:
    "Цитата относится к плану, отрицанию, инструкции или другому объекту.",
  span_does_not_support_value: "Цитата не подтверждает значение.",
  invalid_span_offsets: "Смещения не совпали с исходным текстом.",
  processing_error: "Обработка завершилась с ошибкой.",
  interrupted: "Обработка прервана перезапуском.",
};

const modes: Record<Mode, string> = {
  rules: "Fast Extraction · только правила",
  enhanced: "AI Enhanced Extraction · правила и Qwen",
};
const running = (status: Run["status"]) =>
  status === "queued" || status === "running" || status === "stop_requested";
const valueText = (value: Value | null) =>
  value === true
    ? "Да"
    : value === false
      ? "Нет"
      : value === null
        ? "—"
        : typeof value === "object"
          ? JSON.stringify(value)
          : String(value);

function EvidenceText({ text, spans }: { text: string; spans: Span[] }) {
  const chars = Array.from(text);
  const ranges: Span[] = [];
  for (const span of [...spans].sort(
    (left, right) => left.start - right.start,
  )) {
    const last = ranges.at(-1);
    if (last && last.end >= span.start) last.end = Math.max(last.end, span.end);
    else ranges.push({ ...span });
  }
  let cursor = 0;
  return (
    <p className="ai-description">
      {ranges.map((span) => {
        const before = chars.slice(cursor, span.start).join("");
        cursor = span.end;
        return (
          <span key={span.start}>
            {before}
            <mark>{chars.slice(span.start, span.end).join("")}</mark>
          </span>
        );
      })}
      {chars.slice(cursor).join("")}
    </p>
  );
}

function CandidateCard({
  candidate,
  original,
  run,
  onReview,
}: {
  candidate: Candidate;
  original: Target["original_values"];
  run: Run;
  onReview: () => void;
}) {
  const [note, setNote] = useState("");
  const [edit, setEdit] = useState(false);
  const [verify, setVerify] = useState(false);
  const [reference, setReference] = useState("");
  const [checkedOn, setCheckedOn] = useState("");
  const [externalEvidence, setExternalEvidence] = useState("");
  const [value, setValue] = useState(() =>
    JSON.stringify(candidate.normalized_value),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const last = candidate.reviews[0];
  const sourceValue = original[candidate.attribute];
  async function submit(decision: Decision) {
    setBusy(true);
    setError(undefined);
    try {
      const corrected =
        decision === "correct" ? (JSON.parse(value) as Value) : undefined;
      await ai.review(
        run.id,
        candidate.id,
        decision,
        note,
        corrected,
        decision === "verify"
          ? { reference, checked_on: checkedOn, evidence: externalEvidence }
          : undefined,
      );
      setEdit(false);
      setNote("");
      setVerify(false);
      setReference("");
      setCheckedOn("");
      setExternalEvidence("");
      onReview();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }
  return (
    <article className="ai-candidate">
      <div className="ai-candidate-heading">
        <h3>
          {labels[candidate.attribute] ?? fieldLabel(candidate.attribute)} ·{" "}
          {valueLabel(valueText(candidate.normalized_value))}
        </h3>
        <span
          className={
            candidate.validation_status === "conflict"
              ? "tag tag--quarantined"
              : "tag"
          }
        >
          {localized[candidate.evidence_state]}
        </span>
      </div>
      <p>
        Источник:{" "}
        {candidate.mechanisms
          .map((method) => (method === "llm" ? "Qwen" : "правила"))
          .join(", ")}
      </p>
      <p>Извлечено: {valueText(candidate.extracted_value)}</p>
      {candidate.evidence.length > 0 && (
        <p className="panel-description">
          Цитата подтверждает происхождение значения из текста. Само утверждение
          источника требует отдельной проверки.
        </p>
      )}
      {sourceValue && <p>Исходное поле: {sourceValue.raw}</p>}
      {(candidate.conflict_reasons.length
        ? candidate.conflict_reasons
        : candidate.reason
          ? [candidate.reason]
          : []
      ).map((reason) => (
        <p key={reason}>{localized[reason] ?? reason}</p>
      ))}
      {candidate.evidence.map((span) => (
        <blockquote key={span.start}>
          «{span.quote}»{" "}
          <small>
            {span.start}–{span.end}
          </small>
        </blockquote>
      ))}
      {last && (
        <details className="expand">
          <summary>
            {localized[last.decision]} · {valueText(last.reviewed_value)}
          </summary>
          <ul>
            {candidate.reviews.map((entry) => (
              <li key={entry.id}>
                Ручная проверка · {localized[entry.decision]} ·{" "}
                {valueText(entry.reviewed_value)}
                {entry.note && " · " + entry.note}
                {entry.external_source && (
                  <p>
                    {entry.external_source.reference} ·{" "}
                    {entry.external_source.checked_on} · «
                    {entry.external_source.evidence}»
                  </p>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      {!running(run.status) && (
        <>
          <label className="field">
            <span>Основание решения</span>
            <input
              maxLength={500}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          {edit && (
            <label className="field">
              <span>Исправленное значение (JSON)</span>
              <input
                value={value}
                onChange={(event) => setValue(event.target.value)}
              />
            </label>
          )}
          {verify && (
            <div className="data-stack">
              <label className="field">
                <span>Внешний источник</span>
                <input
                  maxLength={500}
                  value={reference}
                  onChange={(event) => setReference(event.target.value)}
                />
              </label>
              <label className="field">
                <span>Дата сверки</span>
                <input
                  type="date"
                  value={checkedOn}
                  onChange={(event) => setCheckedOn(event.target.value)}
                />
              </label>
              <label className="field">
                <span>Доказательство из источника</span>
                <textarea
                  maxLength={1200}
                  value={externalEvidence}
                  onChange={(event) => setExternalEvidence(event.target.value)}
                />
              </label>
            </div>
          )}
          <div className="ai-actions">
            <ActionButton
              type="button"
              className="button button--secondary"
              disabled={
                busy ||
                candidate.validation_status === "rejected" ||
                (candidate.validation_status === "conflict" && !note.trim())
              }
              onClick={() => void submit("accept")}
            >
              Подтвердить
            </ActionButton>
            <ActionButton
              type="button"
              className="button button--secondary"
              disabled={busy || (edit && !note.trim())}
              onClick={() => (edit ? void submit("correct") : setEdit(true))}
            >
              {edit ? "Сохранить исправление" : "Исправить"}
            </ActionButton>
            <ActionButton
              type="button"
              className="button button--secondary"
              disabled={busy}
              onClick={() => void submit("reject")}
            >
              Отклонить
            </ActionButton>
            {candidate.validation_status === "conflict" && (
              <ActionButton
                type="button"
                className="button button--secondary"
                disabled={busy}
                onClick={() => void submit("defer")}
              >
                Оставить конфликт открытым
              </ActionButton>
            )}
            <ActionButton
              type="button"
              className="button button--secondary"
              disabled={
                busy ||
                (verify &&
                  (!checkedOn ||
                    reference.trim().length < 3 ||
                    externalEvidence.trim().length < 3))
              }
              onClick={() => (verify ? void submit("verify") : setVerify(true))}
            >
              {verify
                ? "Сохранить внешнюю сверку"
                : "Добавить внешний источник"}
            </ActionButton>
          </div>
          {error instanceof SyntaxError ? (
            <p role="alert">Проверьте формат JSON.</p>
          ) : (
            error !== undefined && <ErrorNotice error={error} />
          )}
        </>
      )}
    </article>
  );
}

function Result({
  target,
  run,
  refresh,
}: {
  target: Target;
  run: Run;
  refresh: () => void;
}) {
  const spans = target.candidates
    .filter((item) => item.validation_status !== "rejected")
    .flatMap((item) => item.evidence);
  return (
    <Panel
      title={"Результаты · строка " + target.source_row}
      action={
        <span className="tag">
          {propertyLabels[target.property_type]} · {localized[target.status]}
        </span>
      }
    >
      {target.error_code && (
        <p className="notice" role="status">
          {localized[target.error_code] ?? target.error_code}
        </p>
      )}
      {typeof target.measurements.processing_ms === "number" && (
        <p className="panel-description">
          Обработка:{" "}
          {(target.measurements.processing_ms / 1000).toLocaleString("ru-RU")} с
        </p>
      )}
      {target.description && (
        <EvidenceText text={target.description} spans={spans} />
      )}
      {target.missing_attributes.length > 0 && (
        <p className="panel-description">
          Не определено:{" "}
          {target.missing_attributes
            .map((name) => labels[name] ?? fieldLabel(name))
            .join(", ")}
          .
        </p>
      )}
      <div className="ai-candidates">
        {target.candidates.map((item) => (
          <CandidateCard
            key={item.id}
            candidate={item}
            original={target.original_values}
            run={run}
            onReview={refresh}
          />
        ))}
      </div>
    </Panel>
  );
}

export default function AIEnrichment({ version }: { version: string }) {
  const defaultRow = new URLSearchParams(location.search).get("row") ?? "1";
  const [selection, setSelection] = useState(defaultRow);
  const [mode, setMode] = useState<Mode>("rules");
  const [runId, setRunId] = useState("");
  const [run, setRun] = useState<Run>();
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const intent = useRef<{ signature: string; key: string } | undefined>(
    undefined,
  );
  const entries = selection.trim().split(/\s*[, ]\s*/);
  const rows = entries.map(Number);
  const valid =
    entries.every((entry) => /^[1-9]\d*$/.test(entry)) &&
    rows.every(Number.isSafeInteger) &&
    rows.length <= 5 &&
    new Set(rows).size === rows.length;
  const selected = valid ? rows[0] : 0;
  const loadRecord = useCallback(
    (signal: AbortSignal) =>
      selected
        ? research.record(version, selected, signal)
        : Promise.resolve(null),
    [version, selected],
  );
  const record = useApi(version + ":" + selected, loadRecord);
  const loadHistory = useCallback(
    (signal: AbortSignal) =>
      selected
        ? ai.history(version, selected, signal)
        : Promise.resolve({ items: [] }),
    [version, selected],
  );
  const history = useApi(version + ":" + selected, loadHistory);
  const model = useApi("ai-model", ai.model);
  const refreshHistory = useRef(history.retry);
  refreshHistory.current = history.retry;

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await ai.run(runId, controller.signal);
        if (controller.signal.aborted) return;
        setRun(result);
        if (running(result.status)) timer = setTimeout(() => void poll(), 500);
        else refreshHistory.current();
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause);
      }
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [runId, revision]);

  async function start() {
    const signature = JSON.stringify({ version, rows, mode });
    if (intent.current?.signature !== signature)
      intent.current = { signature, key: crypto.randomUUID() };
    setBusy(true);
    setError(undefined);
    try {
      const created = await ai.start(version, rows, mode, intent.current.key);
      intent.current = undefined;
      setRun(undefined);
      setRunId(created.id);
      setRevision((value) => value + 1);
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    try {
      await ai.stop(runId);
      setRevision((value) => value + 1);
    } catch (cause) {
      setError(cause);
    }
  }

  return (
    <div className="data-stack">
      <Panel
        title="Анализ описаний"
        action={<span className="tag">Эксперимент</span>}
      >
        <DataView result={model}>
          {(info) => (
            <p className="panel-description">
              Qwen:{" "}
              {info.status === "configured"
                ? "локальные файлы найдены. Целостность проверяется перед запуском."
                : "локальные файлы отсутствуют. Доступны правила."}
            </p>
          )}
        </DataView>
        <div className="ai-controls">
          <label className="field">
            <span>Строки источника</span>
            <input
              value={selection}
              onChange={(event) => setSelection(event.target.value)}
              aria-describedby="ai-row-hint"
            />
          </label>
          <label className="field">
            <span>Режим обработки</span>
            <select
              value={mode}
              onChange={(event) => setMode(event.target.value as Mode)}
            >
              {Object.entries(modes).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p id="ai-row-hint" className="panel-description">
          Выберите до пяти номеров строк из реестра через запятую.
        </p>
        {valid && (
          <DataView result={record}>
            {(item) =>
              item?.description ? (
                <EvidenceText text={item.description} spans={[]} />
              ) : (
                <p className="notice">У выбранной строки нет описания.</p>
              )
            }
          </DataView>
        )}
        <div className="ai-actions">
          <ActionButton
            type="button"
            className="button button--primary"
            disabled={
              busy || !valid || (runId !== "" && (!run || running(run.status)))
            }
            onClick={() => void start()}
          >
            Запустить анализ
          </ActionButton>
          {run && running(run.status) && (
            <ActionButton
              type="button"
              className="button button--secondary"
              disabled={run.status === "stop_requested"}
              onClick={() => void stop()}
            >
              Остановить анализ
            </ActionButton>
          )}
        </div>
        {error !== undefined && (
          <ErrorNotice
            error={error}
            retry={
              runId
                ? () => {
                    setError(undefined);
                    setRevision((value) => value + 1);
                  }
                : undefined
            }
          />
        )}
        {run && (
          <p className="notice" role="status">
            {localized[run.status]} ·{" "}
            {run.targets.filter((x) => x.status !== "pending").length}/
            {run.targets.length}
            {" · Вызовы LLM: "}
            {run.llm_calls}
            {run.finished_at &&
              " · " +
                (
                  (Date.parse(run.finished_at) - Date.parse(run.created_at)) /
                  1000
                ).toLocaleString("ru-RU") +
                " с"}
          </p>
        )}
        {run?.error_code && (
          <p role="alert">{localized[run.error_code] ?? run.error_code}</p>
        )}
      </Panel>
      {run?.targets.map((target) => (
        <Result
          key={run.id + ":" + target.source_row}
          target={target}
          run={run}
          refresh={() => setRevision((value) => value + 1)}
        />
      ))}
      <Panel title="История обработки">
        <DataView result={history}>
          {({ items }) =>
            items.length ? (
              <ul className="ai-history">
                {items.map((item) => (
                  <li key={item.id}>
                    <ActionButton
                      className="button button--secondary"
                      type="button"
                      disabled={Boolean(run && running(run.status))}
                      onClick={() => {
                        setRun(undefined);
                        setRunId(item.id);
                        setRevision((value) => value + 1);
                      }}
                    >
                      {new Date(item.created_at).toLocaleString("ru-RU")} ·{" "}
                      {modes[item.mode]} · {localized[item.status]}
                    </ActionButton>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="panel-description">
                Для выбранной строки запусков пока нет.
              </p>
            )
          }
        </DataView>
      </Panel>
    </div>
  );
}

export function RecordAI({ version, row }: { version: string; row: number }) {
  const load = useCallback(
    (signal: AbortSignal) => ai.history(version, row, signal),
    [version, row],
  );
  const history = useApi(version + ":" + row, load);
  return (
    <details className="expand">
      <summary>Характеристики из описания</summary>
      <DataView result={history}>
        {({ items }) => (
          <>
            <p>История обработки: {items.length}.</p>
            {items[0] && <ReviewedAttributes runId={items[0].id} row={row} />}
            <a
              className="button button--secondary"
              href={
                "/research/ai?version=" +
                encodeURIComponent(version) +
                "&row=" +
                row
              }
            >
              Открыть AI Enrichment
            </a>
          </>
        )}
      </DataView>
    </details>
  );
}

function ReviewedAttributes({ runId, row }: { runId: string; row: number }) {
  const load = useCallback(
    (signal: AbortSignal) => ai.run(runId, signal),
    [runId],
  );
  const result = useApi(runId, load);
  return (
    <DataView result={result}>
      {(run) => {
        const reviewed =
          run.targets
            .find((item) => item.source_row === row)
            ?.candidates.flatMap((item) => {
              const review = item.reviews[0];
              return review && review.reviewed_value !== null
                ? [{ item, review }]
                : [];
            }) ?? [];
        return reviewed.length ? (
          <ul>
            {reviewed.map(({ item, review }) => (
              <li key={item.id}>
                {labels[item.attribute] ?? fieldLabel(item.attribute)} ·{" "}
                {valueText(review.reviewed_value)} ·{" "}
                {localized[review.decision]}
              </li>
            ))}
          </ul>
        ) : (
          <p>В последнем запуске пока нет подтверждённых решений.</p>
        );
      }}
    </DataView>
  );
}
