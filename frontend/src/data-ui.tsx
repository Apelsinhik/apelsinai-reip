import { ActionButton, BusyNotice } from "./component-ui";
import { useEffect, useState, type ReactNode } from "react";
import { Icon, type IconName } from "./icons";
import { ApiError, number } from "./research";

type DataState<T> =
  | { phase: "loading" }
  | { phase: "ready"; data: T }
  | { phase: "error"; error: unknown };

export function useApi<T>(
  key: string,
  load: (signal: AbortSignal) => Promise<T>,
) {
  const [attempt, retry] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    attempt: number;
    state: DataState<T>;
  }>();

  useEffect(() => {
    const abort = new AbortController();
    void load(abort.signal).then(
      (data) => {
        if (!abort.signal.aborted) {
          setResult({ key, attempt, state: { phase: "ready", data } });
        }
      },
      (error: unknown) => {
        if (!abort.signal.aborted) {
          setResult({ key, attempt, state: { phase: "error", error } });
        }
      },
    );
    return () => abort.abort();
  }, [key, attempt, load]);

  const state: DataState<T> =
    result?.key === key && result.attempt === attempt
      ? result.state
      : { phase: "loading" };
  return { state, retry: () => retry((value) => value + 1) };
}

const errorMessages: Record<string, string> = {
  monitoring_not_admitted:
    "Источнику требуется действующий допуск к локальной аналитике.",
  monitoring_row_limit:
    "Выбранная серия превышает предел в 10 000 исходных строк.",
  monitoring_base_period:
    "Укажите начало одного из отображаемых интервалов как базу.",
  comparison_period_unknown: "Укажите начало второго сравниваемого интервала.",
  monitoring_grid_limit: "Увеличьте ячейку или сузьте границы анализа.",
  snapshot_conflict:
    "Эта версия набора уже зарегистрирована с другими параметрами снимка.",
  report_identity_changed:
    "Для новой версии сохраните исходную запись и тип документа.",
  report_export_restricted:
    "Один из источников ограничивает экспорт документа.",
  report_future_period: "Период отчёта заканчивается после аналитической даты.",
  passport_future_observation:
    "Наблюдение ещё отсутствовало на выбранную аналитическую дату.",
  postgis_required:
    "GIS требует PostGIS и миграцию пространственной схемы. Реестр доступен отдельно.",
  gis_source_not_permitted:
    "Допуск версии к пространственной операции отсутствует.",
  gis_invalid_topology:
    "Слой содержит пустую или топологически некорректную геометрию.",
  gis_duplicate_geometry: "В слое есть повторяющаяся геометрия.",
  gis_layer_too_large:
    "Файл вместе с паспортом слоя должен помещаться в 1 МиБ.",
  gis_source_row_limit:
    "Пространственный расчёт требует полной версии объёмом до 10 000 строк.",
  cadastral_external_check_required:
    "Сначала сохраните внешнюю сверку с источником, датой и доказательством.",
  cadastral_confirmed_conflict:
    "Разрешите конфликт с ранее подтверждённым кандидатом.",
  cadastral_building_confirmation_required:
    "Сначала подтвердите кадастровую сущность здания.",
  heatmap_price_segment:
    "Укажите один вид недвижимости и валюту для расчёта цены.",
  heatmap_price_metric:
    "Выберите показатель, соответствующий сегменту недвижимости.",
  invalid_bbox: "Область карты задана неверно. Укажите границы WGS84.",
  embedding_unavailable: "Локальная модель E5 или её CPU runtime недоступны.",
  embedding_busy:
    "Идёт ещё одна тяжёлая операция. Повторите запрос после её завершения.",
  embedding_integrity: "Проверка файлов модели E5 не прошла.",
  embedding_resource_limit:
    "Для модели не хватает доступного резерва памяти или диска.",
  embedding_timeout: "Локальная модель не успела завершить обработку.",
  embedding_runtime_error: "Локальный процесс E5 не смог обработать запрос.",
  semantic_index_required: "Сначала постройте индекс выбранной версии.",
  semantic_index_stale: "Обновите индекс выбранной версии.",
  semantic_no_descriptions: "В наборе нет допущенных записей с описаниями.",
  semantic_anchor_not_indexed:
    "Для этой строки нет актуального вектора в индексе.",
  semantic_source_not_permitted:
    "Поиск доступен для допущенных синтетических версий.",
  ai_review_evidence: "Укажите основание для разрешения конфликта.",
  ai_review_note_required: "Укажите причину исправления.",
  ai_review_value: "Значение не подходит для выбранного атрибута.",
  ai_review_source_required:
    "Укажите внешний источник, дату сверки и подтверждающий фрагмент.",
  ai_review_already_resolved:
    "Сначала отклоните другое действующее решение для этого атрибута.",
  ai_source_not_permitted:
    "AI-анализ доступен только для допущенных синтетических версий.",
  ambiguous_delimiter:
    "Разделитель CSV неоднозначен. Проверьте, что для всех записей используется один разделитель.",
  connection_error:
    "Запрос не завершился. Проверьте, запущен ли локальный API.",
  empty_header: "В CSV отсутствуют заголовки столбцов.",
  invalid_columns: "Проверьте, что все заголовки CSV заполнены и различаются.",
  invalid_csv:
    "CSV не удалось прочитать. Проверьте разделитель и кавычки в значениях.",
  invalid_response: "Локальный API вернул ответ в неизвестном формате.",
  synthetic_required: "Подтвердите синтетическое происхождение CSV.",
  undetected_delimiter: "Не удалось определить разделитель CSV.",
  unsupported_encoding:
    "Не удалось прочитать кодировку CSV. Сохраните файл в UTF-8 и повторите загрузку.",
};

export function ErrorNotice({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  const status = error instanceof ApiError ? error.status : undefined;
  const code = error instanceof ApiError ? error.code : undefined;
  const description =
    (code && errorMessages[code]) ||
    (status === 413 &&
      "Файл превышает лимит загрузки. Выберите меньший файл.") ||
    ((status === 400 || status === 422) &&
      "Проверьте структуру CSV, обязательные поля и сопоставление столбцов.") ||
    (status === 404 && "Запрошенная версия или запись недоступна.") ||
    (status === 409 &&
      "Состояние изменилось. Проверьте статус перед повторным действием.") ||
    (status === 503 && "Локальный сервис временно недоступен.") ||
    "Операция завершилась с ошибкой.";
  return (
    <div className="notice notice--error" role="alert">
      <Icon name="info" size={19} />
      <div>
        <strong>{description}</strong>
        {error instanceof ApiError && (
          <p>
            {[
              error.status && `HTTP ${error.status}`,
              error.code,
              error.requestId,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        )}
      </div>
      {retry && (
        <ActionButton
          className="button button--secondary"
          type="button"
          onClick={retry}
        >
          Повторить запрос
        </ActionButton>
      )}
    </div>
  );
}

export function DataView<T>({
  result,
  children,
}: {
  result: ReturnType<typeof useApi<T>>;
  children: (data: T) => ReactNode;
}) {
  if (result.state.phase === "loading") {
    return <BusyNotice label="Загружаем данные" />;
  }
  if (result.state.phase === "error") {
    return <ErrorNotice error={result.state.error} retry={result.retry} />;
  }
  return children(result.state.data);
}

export function Panel({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card data-panel">
      <div className="section-heading">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Metrics({
  items,
}: {
  items: { label: string; value: number | string; icon?: IconName }[];
}) {
  return (
    <dl className="metric-grid">
      {items.map(({ label, value, icon }) => (
        <div className="card metric" key={label}>
          <dt>
            {icon && <Icon name={icon} size={17} />}
            {label}
          </dt>
          <dd>{typeof value === "number" ? number.format(value) : value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function DataTable({
  title,
  columns,
  children,
}: {
  title: string;
  columns: string[];
  children: ReactNode;
}) {
  return (
    <div className="table-wrap" role="region" aria-label={title} tabIndex={0}>
      <table>
        <caption className="sr-only">{title}</caption>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column} scope="col">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function InfoList({
  items,
}: {
  items: { label: string; value: ReactNode }[];
}) {
  return (
    <dl className="info-list">
      {items.map(({ label, value }) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
