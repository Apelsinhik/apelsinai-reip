import { ActionButton } from "./component-ui";
import { useCallback, useState, type FormEvent } from "react";
import { DataView, ErrorNotice, Panel, useApi } from "./data-ui";
import { number, propertyLabels, request, type PropertyType } from "./research";

type Reference = {
  cadastral_number: string | null;
  raw_value: string;
  object_type: PropertyType;
  status: string;
  source_reference: string;
  checked_on: string | null;
};
type Candidate = {
  layer_id: string;
  ordinal: number;
  source_reference: string;
  observed_on: string;
  attributes: {
    number: string;
    object_type: PropertyType;
    address: string | null;
    area_m2: number | null;
    land_category: string | null;
    permitted_use: string | null;
    cadastral_value: number | null;
  };
  heuristic_score: number;
  signals: {
    number_match: boolean;
    point_covered: boolean;
    boundary_distance_m: number | null;
    address_match: boolean;
    area_relative_difference: number | null;
    listing_area_m2: number | null;
    type_match: boolean;
  };
};
type History = {
  id: string;
  number?: string;
  building_number?: string;
  parcel_number?: string;
  status: string;
  checked_on: string;
  source_reference: string;
  evidence: string;
  source_revoked: boolean;
};
type Resolution = {
  portal: string;
  listing: {
    type: PropertyType;
    address: string | null;
    accuracy: string;
    area_m2: number | null;
    land_area_m2: number | null;
  };
  references: Reference[];
  candidates: Candidate[];
  candidate_count: number;
  reviews: History[];
  relationships: History[];
};
const statusLabels: Record<string, string> = {
  mentioned: "Упомянут",
  format_valid: "Формат проверен",
  format_validated: "Формат проверен",
  format_checked: "Формат проверен",
  review_required: "Требуется сверка",
  externally_verified: "Внешняя сверка выполнена",
  object_matched: "Решение по исходной ссылке",
  externally_checked: "Внешняя сверка выполнена",
  operator_confirmed: "Оператор подтвердил",
  candidate: "Кандидат",
  rejected: "Отклонён",
  conflict: "Конфликт открыт",
  not_verified: "Не проверено",
};
const key = (item: Candidate) => item.layer_id + ":" + item.ordinal;
const readable = (value: number | null, unit: string) =>
  value === null ? "—" : number.format(value) + " " + unit;

function HistoryList({ title, items }: { title: string; items: History[] }) {
  return (
    <section>
      <h4>{title}</h4>
      {items.length ? (
        <ol>
          {items.map((item) => (
            <li key={item.id}>
              <strong>
                {item.number ??
                  [item.building_number, item.parcel_number].join(" → ")}{" "}
                · {statusLabels[item.status]}
              </strong>
              {item.source_revoked && " · Допуск источника отозван"}
              <p>
                {item.checked_on} · {item.source_reference} · {item.evidence}
              </p>
            </li>
          ))}
        </ol>
      ) : (
        <p>Решений пока нет.</p>
      )}
    </section>
  );
}

function ResolutionRecord({
  endpoint,
  show,
}: {
  endpoint: string;
  show: (id: string) => void;
}) {
  const get = useCallback(
    (signal: AbortSignal) => request<Resolution>(endpoint, { signal }),
    [endpoint],
  );
  const result = useApi(endpoint, get);
  const [mode, setMode] = useState("reviews");
  const [candidateKey, setCandidateKey] = useState("");
  const [parcelKey, setParcelKey] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function submit(
    event: FormEvent<HTMLFormElement>,
    candidates: Candidate[],
  ) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const candidate = candidates.find((item) => key(item) === candidateKey);
    const parcel = candidates.find((item) => key(item) === parcelKey);
    if (!candidate || (mode === "relationships" && !parcel)) return;
    const stage =
      mode === "relationships" && parcel
        ? {
            building_layer_id: candidate.layer_id,
            building_ordinal: candidate.ordinal,
            parcel_layer_id: parcel.layer_id,
            parcel_ordinal: parcel.ordinal,
          }
        : { layer_id: candidate.layer_id, ordinal: candidate.ordinal };
    setBusy(true);
    setError(undefined);
    setNotice("");
    try {
      await request(endpoint + "/" + mode, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...stage,
          status: fields.get("status"),
          checked_on: fields.get("date"),
          source_reference: fields.get("source"),
          evidence: fields.get("evidence"),
        }),
      });
      setNotice("Решение сохранено");
      result.retry();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }
  return (
    <DataView result={result}>
      {(data) => (
        <div className="data-stack">
          <p>
            {propertyLabels[data.listing.type]} ·{" "}
            {data.listing.address ?? "Адрес отсутствует"} ·{" "}
            {readable(data.listing.area_m2, "м²")} · Точность{" "}
            {data.listing.accuracy}
          </p>
          <a href={data.portal} target="_blank" rel="noopener noreferrer">
            Открыть НСПД для ручной сверки
          </a>
          <section>
            <h4>Кадастровые ссылки объявления</h4>
            {data.references.length ? (
              <ul>
                {data.references.map((item, index) => (
                  <li key={index}>
                    {item.cadastral_number ?? item.raw_value} ·{" "}
                    {statusLabels[item.status] ?? item.status} ·{" "}
                    {propertyLabels[item.object_type]} · {item.source_reference}{" "}
                    {item.checked_on ?? ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p>Кадастровые номера отсутствуют.</p>
            )}
          </section>
          <section>
            <h4>Кандидаты · {number.format(data.candidate_count)}</h4>
            {data.candidate_count > 1 && (
              <p>
                Есть конкурирующие варианты. Решение требует отдельного
                доказательства.
              </p>
            )}
            <p>
              Баллы выражают набор совпавших признаков. Точность координат
              указана в объявлении.
            </p>
            {data.candidates.length ? (
              <ul>
                {data.candidates.map((item) => (
                  <li key={key(item)}>
                    <strong>
                      {item.attributes.number} ·{" "}
                      {propertyLabels[item.attributes.object_type]} ·{" "}
                      {item.heuristic_score} баллов
                    </strong>
                    <p>
                      {item.attributes.address ?? "Адрес отсутствует"} · Площадь
                      источника {readable(item.attributes.area_m2, "м²")} ·
                      Площадь объявления{" "}
                      {readable(item.signals.listing_area_m2, "м²")}
                    </p>
                    <p>
                      {item.signals.number_match
                        ? "Номер совпал"
                        : "Нет совпадения номера"}{" "}
                      ·{" "}
                      {item.signals.point_covered
                        ? "Точка входит в контур"
                        : "Вхождение не установлено"}{" "}
                      · До границы{" "}
                      {readable(item.signals.boundary_distance_m, "м")} ·{" "}
                      {item.signals.address_match
                        ? "Адрес совпал"
                        : "Нет совпадения адреса"}{" "}
                      · {item.signals.type_match ? "Тип совпал" : "Другой тип"}
                    </p>
                    <p>
                      {[
                        item.attributes.land_category,
                        item.attributes.permitted_use,
                        item.attributes.cadastral_value === null
                          ? null
                          : readable(item.attributes.cadastral_value, "₽"),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    <p>
                      {item.source_reference} · {item.observed_on}
                    </p>
                    <ActionButton
                      type="button"
                      className="button button--secondary"
                      onClick={() => show(item.layer_id)}
                    >
                      Показать геометрию кандидата
                    </ActionButton>
                  </li>
                ))}
              </ul>
            ) : (
              <p>Допущенных кандидатов не найдено.</p>
            )}
          </section>
          {!!data.candidates.length && (
            <form
              className="data-stack"
              onSubmit={(e) => void submit(e, data.candidates)}
            >
              <div className="mapping-grid">
                <label className="field">
                  Действие
                  <select
                    value={mode}
                    onChange={(e) => {
                      setMode(e.target.value);
                      setCandidateKey("");
                      setParcelKey("");
                    }}
                  >
                    <option value="reviews">Решение по кандидату</option>
                    {data.listing.type === "residential_house" && (
                      <option value="relationships">
                        Связь дома и участка
                      </option>
                    )}
                  </select>
                </label>
                <label className="field">
                  {mode === "relationships" ? "Кадастровое здание" : "Кандидат"}
                  <select
                    required
                    value={candidateKey}
                    onChange={(e) => setCandidateKey(e.target.value)}
                  >
                    <option value="">Выберите объект</option>
                    {data.candidates
                      .filter(
                        (item) =>
                          mode === "reviews" ||
                          item.attributes.object_type === "residential_house",
                      )
                      .map((item) => (
                        <option value={key(item)} key={key(item)}>
                          {item.attributes.number} · {item.source_reference}
                        </option>
                      ))}
                  </select>
                </label>
                {mode === "relationships" && (
                  <label className="field">
                    Кадастровый участок
                    <select
                      required
                      value={parcelKey}
                      onChange={(e) => setParcelKey(e.target.value)}
                    >
                      <option value="">Выберите участок</option>
                      {data.candidates
                        .filter(
                          (item) =>
                            item.attributes.object_type === "land_parcel",
                        )
                        .map((item) => (
                          <option value={key(item)} key={key(item)}>
                            {item.attributes.number} · {item.source_reference}
                          </option>
                        ))}
                    </select>
                  </label>
                )}
                <label className="field">
                  Статус решения
                  <select key={mode} name="status">
                    {(mode === "reviews"
                      ? [
                          "externally_checked",
                          "operator_confirmed",
                          "rejected",
                          "conflict",
                          "not_verified",
                        ]
                      : ["candidate", "operator_confirmed", "rejected"]
                    ).map((item) => (
                      <option key={item} value={item}>
                        {statusLabels[item]}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Дата сверки
                  <input name="date" type="date" required />
                </label>
                <label className="field">
                  Источник сверки
                  <input name="source" minLength={5} maxLength={400} required />
                </label>
                <label className="field">
                  Доказательство
                  <textarea
                    name="evidence"
                    minLength={10}
                    maxLength={1200}
                    required
                  />
                </label>
              </div>
              <div>
                <ActionButton
                  className="button button--primary"
                  disabled={busy}
                  type="submit"
                >
                  Сохранить решение
                </ActionButton>
              </div>
              {notice && <p role="status">{notice}</p>}
              {error !== undefined && <ErrorNotice error={error} />}
            </form>
          )}
          <HistoryList title="История сверки" items={data.reviews} />
          <HistoryList
            title="История связей здания и участка"
            items={data.relationships}
          />
        </div>
      )}
    </DataView>
  );
}

export default function CadastralStudio({
  endpoint,
  selected,
  show,
}: {
  endpoint: string;
  selected: number | null;
  show: (id: string) => void;
}) {
  const [row, setRow] = useState(selected);
  return (
    <Panel title="Кадастровое сопоставление">
      <form
        className="gis-toolbar"
        onSubmit={(e) => {
          e.preventDefault();
          const fields = new FormData(e.currentTarget);
          setRow(Number(fields.get("row")));
        }}
      >
        <label className="field">
          Строка объявления
          <input
            type="number"
            name="row"
            min={1}
            max={10000}
            required
            defaultValue={selected ?? undefined}
          />
        </label>
        <ActionButton className="button button--secondary" type="submit">
          Найти кандидатов
        </ActionButton>
      </form>
      {row && (
        <ResolutionRecord
          key={row}
          endpoint={endpoint + "/cadastral/" + row}
          show={show}
        />
      )}
    </Panel>
  );
}
