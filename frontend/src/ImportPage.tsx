import { useEffect, useState, type FormEvent } from "react";
import { DataTable, ErrorNotice, Metrics, Panel } from "./data-ui";
import { Icon } from "./icons";
import {
  fieldLabels,
  jobLabels,
  number,
  research,
  terminal,
  type CsvPreview,
  type Field,
  type ImportJob,
  type Mapping,
} from "./research";

const fields = Object.keys(fieldLabels) as Field[];
const required = (field: Field) => field === "price" || field === "area";
const labelDelimiter = (delimiter: string) =>
  delimiter === "\t" ? "Табуляция" : delimiter;

function Preview({
  preview,
  submitting,
  setSubmitting,
  onImport,
}: {
  preview: CsvPreview;
  submitting: boolean;
  setSubmitting: (value: boolean) => void;
  onImport: (job: ImportJob) => void;
}) {
  const [name, setName] = useState(
    preview.filename.replace(/\.csv$/i, "").slice(0, 120),
  );
  const [mapping, setMapping] = useState<Mapping>(preview.suggested_mapping);
  const [error, setError] = useState<unknown>();
  const selected = Object.values(mapping).filter(Boolean);
  const duplicate = new Set(selected).size < selected.length;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!mapping.price || !mapping.area || duplicate || submitting) return;
    setSubmitting(true);
    setError(undefined);
    try {
      const mapped = Object.fromEntries(
        Object.entries(mapping).filter(([, value]) => value),
      );
      onImport(
        await research.createImport(preview.upload_id, name.trim(), mapped),
      );
    } catch (cause) {
      setError(cause);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <Panel
        title="Предпросмотр CSV"
        action={<span className="tag">Синтетический CSV</span>}
      >
        <p className="panel-description">
          Кодировка <code>{preview.encoding}</code> · Разделитель{" "}
          <code>{labelDelimiter(preview.delimiter)}</code>
        </p>
        {preview.sample.length ? (
          <DataTable
            title="Предпросмотр первых записей"
            columns={preview.columns}
          >
            {preview.sample.map((row, index) => (
              <tr key={index}>
                {preview.columns.map((column, offset) => (
                  <td className="preview-cell" key={column}>
                    {row[offset] || "—"}
                  </td>
                ))}
              </tr>
            ))}
          </DataTable>
        ) : (
          <p className="notice">
            Файл содержит заголовки. В предпросмотре нет строк данных.
          </p>
        )}
      </Panel>
      <Panel title="Сопоставление столбцов">
        <form onSubmit={submit}>
          <label className="field dataset-name">
            <span>Название набора</span>
            <input
              disabled={submitting}
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              maxLength={120}
            />
          </label>
          <div className="mapping-grid">
            {fields.map((field) => (
              <label className="field" key={field}>
                <span>
                  {fieldLabels[field]}
                  {required(field) && <span aria-hidden="true"> *</span>}
                </span>
                <select
                  disabled={submitting}
                  value={mapping[field] ?? ""}
                  required={required(field)}
                  onChange={(event) =>
                    setMapping({ ...mapping, [field]: event.target.value })
                  }
                >
                  <option value="">
                    {required(field) ? "Выберите столбец" : "Пропустить поле"}
                  </option>
                  {preview.columns.map((column) => (
                    <option key={column}>{column}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {duplicate && (
            <p className="notice notice--error" role="alert">
              Каждый столбец CSV можно сопоставить только одному полю.
            </p>
          )}
          {error !== undefined && <ErrorNotice error={error} />}
          <div className="form-actions">
            <button
              className="button button--primary"
              type="submit"
              disabled={
                !mapping.price ||
                !mapping.area ||
                !name.trim() ||
                duplicate ||
                submitting
              }
            >
              {submitting ? "Создаём задание…" : "Запустить импорт"}
            </button>
          </div>
        </form>
      </Panel>
    </>
  );
}

function Progress({
  id,
  initial,
}: {
  id: string;
  initial: ImportJob | undefined;
}) {
  const [job, setJob] = useState(initial);
  const [refresh, setRefresh] = useState(0);
  const [pollError, setPollError] = useState<unknown>();
  const [actionError, setActionError] = useState<unknown>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (busy) return;
    const controller = new AbortController();
    let timer: number | undefined;

    async function poll() {
      try {
        const result = await research.importStatus(id, controller.signal);
        if (controller.signal.aborted) return;
        setJob(result);
        setPollError(undefined);
        if (!terminal(result.status))
          timer = window.setTimeout(() => void poll(), 1000);
      } catch (cause) {
        if (!controller.signal.aborted) setPollError(cause);
      }
    }

    void poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [busy, id, refresh]);

  async function send(action: "stop" | "restart") {
    setBusy(true);
    setActionError(undefined);
    try {
      setJob(await research.importAction(id, action));
    } catch (cause) {
      setActionError(cause);
    } finally {
      setBusy(false);
      setRefresh((value) => value + 1);
    }
  }

  return (
    <Panel
      title="Прогресс импорта"
      action={<span className="tag">Синтетические данные</span>}
    >
      {pollError !== undefined && (
        <ErrorNotice
          error={pollError}
          retry={() => setRefresh((value) => value + 1)}
        />
      )}
      {actionError !== undefined && <ErrorNotice error={actionError} />}
      {!job && pollError === undefined && (
        <p className="notice" role="status">
          Проверяем задание…
        </p>
      )}
      {job && (
        <>
          <div className="job-heading" role="status">
            <strong>{jobLabels[job.status] ?? job.status}</strong>
            <span>Попытка {number.format(job.attempt)}</span>
          </div>
          {initial?.reused && (
            <p className="notice">
              Задание для этого файла и сопоставления уже существует. Показан
              его результат.
            </p>
          )}
          {!terminal(job.status) && (
            <progress
              aria-label="Доля обработанных записей"
              max={job.input_count && job.input_count > 0 ? job.input_count : 1}
              value={
                job.input_count && job.input_count > 0
                  ? job.processed
                  : undefined
              }
            />
          )}
          <Metrics
            items={[
              { label: "Обработано", value: job.processed },
              { label: "Принято", value: job.accepted },
              { label: "В карантине", value: job.quarantined },
              { label: "Исключено", value: job.excluded },
            ]}
          />
          {(job.status === "failed" || job.status === "waiting_limit") &&
            job.error_code && (
              <p className="notice notice--error">
                Код состояния <code>{job.error_code}</code>
              </p>
            )}
          <div className="form-actions">
            {(job.status === "queued" ||
              job.status === "running" ||
              job.status === "waiting_limit") && (
              <button
                className="button button--secondary"
                type="button"
                disabled={busy}
                onClick={() => void send("stop")}
              >
                Остановить импорт
              </button>
            )}
            {(job.status === "failed" || job.status === "stopped") && (
              <button
                className="button button--secondary"
                type="button"
                disabled={busy}
                onClick={() => void send("restart")}
              >
                Запустить заново
              </button>
            )}
            {job.status === "committed" && (
              <a
                className="button button--primary"
                href={`/research/datasets?version=${encodeURIComponent(job.dataset_version_id)}`}
              >
                Открыть версию <Icon name="chevron" size={15} />
              </a>
            )}
            {terminal(job.status) && (
              <a className="button button--secondary" href="/research/sources">
                Новый импорт
              </a>
            )}
          </div>
          {(job.status === "failed" || job.status === "stopped") && (
            <p className="panel-description">
              При новом запуске обработка файла начнётся с первой строки.
            </p>
          )}
        </>
      )}
    </Panel>
  );
}

export default function ImportPage() {
  const [id, setId] = useState(() =>
    new URLSearchParams(window.location.search).get("job"),
  );
  const [initial, setInitial] = useState<ImportJob>();
  const [file, setFile] = useState<File>();
  const [attested, setAttested] = useState(false);
  const [preview, setPreview] = useState<CsvPreview>();
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<unknown>();

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!file || !attested || loading || submitting) return;
    setLoading(true);
    setPreview(undefined);
    setError(undefined);
    try {
      setPreview(await research.preview(file));
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }

  if (id) return <Progress key={id} id={id} initial={initial} />;

  return (
    <div className="data-stack">
      <Panel
        title="Импорт локального CSV"
        action={<span className="tag">Синтетические данные</span>}
      >
        <p className="panel-description">
          Для этого сценария подготовьте тестовый CSV с ценой предложения в
          рублях и площадью в м². Лимиты загрузки — 16 МиБ и 10 000 записей.
        </p>
        <form onSubmit={upload}>
          <label className="field">
            <span>Выберите CSV-файл</span>
            <input
              type="file"
              accept=".csv,text/csv"
              required
              disabled={loading || submitting}
              onChange={(event) => {
                setFile(event.currentTarget.files?.item(0) ?? undefined);
                setPreview(undefined);
                setError(undefined);
              }}
            />
          </label>
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={attested}
              disabled={loading || submitting}
              onChange={(event) => {
                setAttested(event.currentTarget.checked);
                setPreview(undefined);
                setError(undefined);
              }}
            />
            <span>
              Подтверждаю, что CSV содержит только синтетические данные
            </span>
          </label>
          {error !== undefined && <ErrorNotice error={error} />}
          <div className="form-actions">
            <button
              className="button button--primary"
              disabled={!file || !attested || loading || submitting}
              type="submit"
            >
              <Icon name="source" size={16} />
              {loading ? "Читаем CSV…" : "Предпросмотр"}
            </button>
          </div>
        </form>
      </Panel>
      {preview && (
        <Preview
          key={preview.upload_id}
          preview={preview}
          submitting={submitting}
          setSubmitting={setSubmitting}
          onImport={(next) => {
            window.history.replaceState(
              null,
              "",
              `?job=${encodeURIComponent(next.job_id)}`,
            );
            setInitial(next);
            setId(next.job_id);
          }}
        />
      )}
    </div>
  );
}
