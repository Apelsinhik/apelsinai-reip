import { useCallback, useState } from "react";
import { RecordAI } from "./AIEnrichment";
import { DataTable, DataView, InfoList, Panel, useApi } from "./data-ui";
import {
  currency,
  dispositionLabels,
  fieldLabels,
  number,
  research,
  type Field,
  type RegistryRecord,
} from "./research";

type Filter = keyof typeof dispositionLabels | "";
type Sort = "source_row" | "price" | "area" | "rooms";
const sortLabels: Record<Sort, string> = {
  source_row: "По строке источника",
  price: "По цене",
  area: "По площади",
  rooms: "По комнатности",
};
const show = (value: number | null) =>
  value === null ? "—" : number.format(value);
const showPrice = (value: number | null) =>
  value === null ? "—" : currency.format(value);

const kindLabel = (kind: string, explicitId: string | null) =>
  kind === "historical" || kind === "historical_record" || !explicitId
    ? "Запись набора"
    : "Запись с ID объявления";

function Status({ row }: { row: RegistryRecord }) {
  return (
    <span className={`tag tag--${row.disposition}`}>
      {dispositionLabels[row.disposition] ?? row.disposition}
    </span>
  );
}

function RecordDetail({
  version,
  row,
  close,
}: {
  version: string;
  row: number;
  close: () => void;
}) {
  const load = useCallback(
    (signal: AbortSignal) => research.record(version, row, signal),
    [version, row],
  );
  const result = useApi(`${version}:${row}`, load);
  return (
    <Panel
      title={`Строка источника № ${number.format(row)}`}
      action={
        <button
          className="button button--secondary"
          type="button"
          onClick={close}
        >
          Закрыть
        </button>
      }
    >
      <DataView result={result}>
        {(data) => (
          <>
            <div className="record-heading">
              <Status row={data} />
              <span>{kindLabel(data.record_kind, data.source_listing_id)}</span>
            </div>
            <div className="record-grid">
              <section>
                <h3>Нормализованные значения</h3>
                <InfoList
                  items={[
                    {
                      label: "ID объявления в источнике",
                      value: data.source_listing_id,
                    },
                    { label: "Дата публикации", value: data.published_at },
                    { label: "Цена", value: showPrice(data.price) },
                    { label: "Площадь, м²", value: show(data.area) },
                    { label: "Комнаты", value: show(data.rooms) },
                    { label: "Широта", value: show(data.latitude) },
                    { label: "Долгота", value: show(data.longitude) },
                    { label: "Категория", value: data.category },
                    ...(data.historical
                      ? [
                          {
                            label: "Дата наблюдения",
                            value: data.historical.observed_on,
                          },
                          {
                            label: "Код региона",
                            value: data.historical.region_code,
                          },
                          { label: "Этаж", value: data.historical.floor },
                          { label: "Этажность", value: data.historical.floors },
                          {
                            label: "Кухня, м²",
                            value: data.historical.kitchen_area,
                          },
                          {
                            label: "Тип здания",
                            value: data.historical.building_type,
                          },
                          {
                            label: "Почтовый индекс",
                            value: data.historical.postal_code,
                          },
                          {
                            label: "Код улицы",
                            value: data.historical.street_code,
                          },
                          {
                            label: "Код здания",
                            value: data.historical.building_code,
                          },
                        ]
                      : []),
                    {
                      label: "Описание",
                      value: (
                        <div className="multiline">
                          {data.description ?? "—"}
                        </div>
                      ),
                    },
                  ]}
                />
              </section>
              <section>
                <h3>Исходные значения</h3>
                <InfoList
                  items={Object.entries(data.raw.columns).map(
                    ([label, value]) => ({
                      label,
                      value: <div className="multiline">{value ?? "—"}</div>,
                    }),
                  )}
                />
                {data.raw.extra.length > 0 && (
                  <InfoList
                    items={[
                      {
                        label: "Дополнительные значения",
                        value: (
                          <ul>
                            {data.raw.extra.map((extra, index) => (
                              <li key={index}>{extra}</li>
                            ))}
                          </ul>
                        ),
                      },
                    ]}
                  />
                )}
              </section>
            </div>
            <details className="expand">
              <summary>Происхождение атрибутов</summary>
              <InfoList
                items={[
                  { label: "Источник", value: data.provenance.source_name },
                  {
                    label: "SHA-256 источника",
                    value: <code>{data.provenance.source_sha256}</code>,
                  },
                  {
                    label: "Строка в источнике",
                    value: number.format(data.provenance.source_row),
                  },
                ]}
              />
              {Object.keys(data.provenance.attributes).length > 0 && (
                <DataTable
                  title="Происхождение полей"
                  columns={["Атрибут", "Столбец CSV"]}
                >
                  {Object.entries(data.provenance.attributes).map(
                    ([field, column]) => (
                      <tr key={field}>
                        <th scope="row">
                          {fieldLabels[field as Field] ?? field}
                        </th>
                        <td>{column}</td>
                      </tr>
                    ),
                  )}
                </DataTable>
              )}
            </details>
            {!data.historical && (
              <>
                <RecordAI version={version} row={row} />
                {data.description && (
                  <a
                    className="button button--secondary"
                    href={
                      "/research/semantic?version=" +
                      encodeURIComponent(version) +
                      "&row=" +
                      row
                    }
                  >
                    Найти похожие объявления
                  </a>
                )}
              </>
            )}
            <details className="expand" open={data.issues.length > 0}>
              <summary>Проверки качества ({data.issues.length})</summary>
              {data.issues.length ? (
                <DataTable
                  title="Проблемы качества записи"
                  columns={["Проверка", "Поле", "Степень"]}
                >
                  {data.issues.map(({ code, field, severity }, index) => (
                    <tr key={`${code}-${index}`}>
                      <th scope="row">
                        <code>{code}</code>
                      </th>
                      <td>{field ?? "—"}</td>
                      <td>
                        {severity === "error" ? "Ошибка" : "Предупреждение"}
                      </td>
                    </tr>
                  ))}
                </DataTable>
              ) : (
                <p className="notice">Проверки не выявили проблем.</p>
              )}
            </details>
          </>
        )}
      </DataView>
    </Panel>
  );
}

export default function Registry({ version }: { version: string }) {
  const [filter, setFilter] = useState<Filter>("");
  const [sort, setSort] = useState<Sort>("source_row");
  const [direction, setDirection] = useState("asc");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number | undefined>(() => {
    const row = Number(new URLSearchParams(location.search).get("row"));
    return Number.isSafeInteger(row) && row > 0 ? row : undefined;
  });
  const pageSize = 25;
  const query = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
    sort,
    direction,
  });
  if (filter) query.set("disposition", filter);
  const queryKey = query.toString();
  const load = useCallback(
    (signal: AbortSignal) =>
      research.records(version, new URLSearchParams(queryKey), signal),
    [version, queryKey],
  );
  const result = useApi(`${version}:${queryKey}`, load);

  function resetPage() {
    setPage(1);
    setSelected(undefined);
  }

  return (
    <>
      <Panel title="Записи выбранной версии">
        <div className="record-filters">
          <label className="field">
            <span>Статус качества</span>
            <select
              value={filter}
              onChange={(event) => {
                setFilter(event.target.value as Filter);
                resetPage();
              }}
            >
              <option value="">Все записи</option>
              {Object.entries(dispositionLabels).map(([value, label]) => (
                <option value={value} key={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Сортировка</span>
            <select
              value={sort}
              onChange={(event) => {
                setSort(event.target.value as Sort);
                resetPage();
              }}
            >
              {Object.entries(sortLabels).map(([value, label]) => (
                <option value={value} key={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Порядок</span>
            <select
              value={direction}
              onChange={(event) => {
                setDirection(event.target.value);
                resetPage();
              }}
            >
              <option value="asc">По возрастанию</option>
              <option value="desc">По убыванию</option>
            </select>
          </label>
        </div>
        <DataView result={result}>
          {({ items, total }) =>
            items.length ? (
              <>
                <DataTable
                  title="Реестр исходных записей"
                  columns={[
                    "Строка CSV",
                    "Цена, ₽",
                    "Площадь, м²",
                    "Комнаты",
                    "Категория",
                    "Статус",
                  ]}
                >
                  {items.map((item) => (
                    <tr key={item.source_row}>
                      <th scope="row">
                        <button
                          className="text-button"
                          type="button"
                          aria-pressed={selected === item.source_row}
                          onClick={() => setSelected(item.source_row)}
                        >
                          Строка {number.format(item.source_row)}
                        </button>
                      </th>
                      <td className="numeric">{show(item.price)}</td>
                      <td className="numeric">{show(item.area)}</td>
                      <td className="numeric">{show(item.rooms)}</td>
                      <td>{item.category ?? "—"}</td>
                      <td>
                        <Status row={item} />
                      </td>
                    </tr>
                  ))}
                </DataTable>
                <div className="pagination" aria-label="Пагинация реестра">
                  <p>
                    Записи {number.format((page - 1) * pageSize + 1)}–
                    {number.format((page - 1) * pageSize + items.length)} из{" "}
                    {number.format(total)}
                  </p>
                  <div>
                    <button
                      className="button button--secondary"
                      type="button"
                      disabled={page === 1}
                      onClick={() => {
                        setPage(page - 1);
                        setSelected(undefined);
                      }}
                    >
                      Назад
                    </button>
                    <button
                      className="button button--secondary"
                      type="button"
                      disabled={page * pageSize >= total}
                      onClick={() => {
                        setPage(page + 1);
                        setSelected(undefined);
                      }}
                    >
                      Вперёд
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <p className="notice">Записей по выбранным условиям нет.</p>
            )
          }
        </DataView>
      </Panel>
      {selected !== undefined && (
        <RecordDetail
          key={selected}
          version={version}
          row={selected}
          close={() => setSelected(undefined)}
        />
      )}
    </>
  );
}
