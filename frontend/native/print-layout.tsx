import type { ReactNode } from "react";
import {
  executiveData,
  list,
  presentationSections,
  profileTitles,
  record,
  type Presentation,
  type PrintSection,
  type PrintSource,
  type PrintValue,
} from "../src/print-source";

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
const terms: Record<string, string> = {
  apartment: "Квартира",
  residential_house: "Жилой дом",
  land_parcel: "Земельный участок",
  analytical_observation: "Аналитическая запись по объявлению",
  registry_linked: "Есть связь в реестре",
  operator_selected: "Принято оператором",
  externally_verified: "Проверено по внешнему источнику",
  evidence_validated: "Цитата сверена с исходным текстом",
  conflicting: "Противоречие",
  rejected: "Отклонено",
  listing_reported: "Положение из объявления",
  requires_verification: "Требуется проверка",
};
const captions: Record<string, string> = {
  profile: "Характеристики",
  identity: "Идентичность",
  source: "Источник",
  property_type: "Тип недвижимости",
  type: "Тип недвижимости",
  listing_id: "Идентификатор объявления",
  source_listing_id: "ID объявления в источнике",
  property_id: "Идентификатор объекта",
  identity_status: "Статус идентификации",
  observed_at: "Дата наблюдения",
  source_row: "Строка источника",
  observation_id: "ID наблюдения",
  dataset_version: "Версия набора",
  analytical_as_of: "Аналитическая дата",
  region: "Регион",
  locality: "Населённый пункт",
  area_m2: "Площадь, м²",
  house_area: "Площадь дома",
  land_area: "Площадь участка",
  living_area: "Жилая площадь",
  rooms: "Комнаты",
  offer_price: "Цена предложения",
  offer_per_m2: "Цена за м²",
  offer_per_sotka: "Цена за сотку",
  currency: "Валюта",
  attributes: "Атрибуты",
  address: "Адрес",
  raw_fields: "Исходные значения",
  normalized_value: "Нормализованное значение",
  quote: "Доказательная цитата",
  candidate_count: "Кандидатов",
  evidence: "Доказательства",
  mechanisms: "Механизмы",
  review_state: "Решение оператора",
  evidence_state: "Статус цитаты",
  validation_status: "Проверка значения",
  value: "Значение",
  unit: "Единица",
  coordinates: "Координаты WGS84 · долгота, широта",
  accuracy: "Точность",
  spatial_status: "Статус привязки",
  price_history: "История цены предложения",
  first: "Первая цена",
  last: "Последняя цена",
  absolute_change: "Абсолютное изменение",
  relative_change: "Относительное изменение",
  observation_count: "Число наблюдений",
  baseline: "Базовое значение",
  absolute: "Абсолютная разница",
  relative_pct: "Разница, %",
  method: "Методика",
  method_version: "Версия методики",
  radius_m: "Радиус, м",
  export_allowed: "Локальный экспорт разрешён",
  source_sha256: "SHA-256 источника",
  datasets: "Наборы",
  gis_layers: "Слои GIS",
  limitations: "Ограничения",
  id: "Идентификатор",
  source_id: "Идентификатор источника",
  source_version: "Версия источника",
  source_content_sha256: "SHA-256 содержимого источника",
  source_definition_id: "Идентификатор определения",
  presentation_profile: "Профиль представления",
  template_version: "Версия шаблона",
  included_sections: "Включённые разделы",
  exported_at: "Время выгрузки",
  sha256: "Контрольная сумма SHA-256",
  digest: "Контрольная сумма",
  version: "Версия",
  dataset_version_id: "Идентификатор версии набора",
  listing_count: "Число объявлений",
  run_id: "Идентификатор расчёта",
  created_at: "Время создания",
  computed_at: "Время вычисления",
  published_at: "Время публикации",
  retrieved_at: "Время получения",
  imported_at: "Время импорта",
  updated_at: "Время обновления",
  snapshot_id: "Идентификатор снимка",
  external_id: "Идентификатор в источнике",
  status: "Статус",
  description: "Описание",
  items: "Записи",
  parameters: "Параметры",
  notes: "Примечания",
  metrics: "Метрики",
  results: "Результаты",
  min: "Минимум",
  max: "Максимум",
  count: "Количество",
  mean: "Среднее",
  median: "Медиана",
  valid: "Допустимо",
  observations: "Наблюдения",
  listings: "Объявления",
  period: "Период",
  price: "Цена предложения",
  complete: "Полнота охвата",
  category: "Категория",
  kind: "Вид",
  name: "Название",
  accepted: "Принято",
  issues: "Замечания",
  algorithm: "Алгоритм",
  test_metrics: "Метрики на тестовой выборке",
  base_period: "Базовый период",
  current_period: "Текущий период",
  layers: "Слои",
  saved_runs: "Сохранённые расчёты",
  review_ids: "Идентификаторы решений",
  spatial_runs: "Пространственные расчёты",
  training_basis: "Основание обучения",
  manifest: "Манифест",
  coverage: "Охват",
  feature_versions: "Версии признаков",
  definition: "Определение",
  samples: "Примеры",
  operation: "Операция",
  market_history: "История наблюдений",
  proof: "Основание",
  proof_type: "Вид основания",
};
const printVersion = "reip-native-3";
const field = (key: string) => captions[key] ?? `Поле «${key}»`;

function checksumText(value: string) {
  return value.split(/\b([a-f0-9]{64})\b/gi).map((piece, index) =>
    index % 2 === 0 ? (
      piece
    ) : (
      <code key={index} className="checksum" aria-label={piece}>
        {piece.match(/.{16}/g)?.map((group, position) => (
          <span key={position}>
            {position > 0 && <wbr />}
            <span>{group}</span>
          </span>
        ))}
      </code>
    ),
  );
}

type Atom = string | number | boolean | null;
const isAtom = (value: PrintValue): value is Atom =>
  value === null || typeof value !== "object";

function display(value: Atom) {
  if (value === null) return "Нет данных";
  if (typeof value === "boolean") return value ? "Да" : "Нет";
  if (typeof value === "number") return String(value).replace(".", ",");
  return terms[value] ?? value;
}

type Row = { name: string; value: string };
function flatten(
  value: PrintValue,
  path: string[] = [],
  rows: Row[] = [],
): Row[] {
  const name = path.join(" / ") || "Значение";
  if (isAtom(value)) rows.push({ name, value: display(value) });
  else if (Array.isArray(value)) {
    if (!value.length) rows.push({ name, value: "Нет записей" });
    else if (
      value.every(isAtom) &&
      value.every((item) => item === null || String(item).length < 45)
    ) {
      rows.push({ name, value: value.map(display).join(" · ") });
    } else
      value.forEach((item, index) =>
        flatten(item, [...path, String(index + 1)], rows),
      );
  } else {
    const fields = Object.entries(value);
    if (!fields.length) rows.push({ name, value: "Нет полей" });
    else
      for (const [key, child] of fields)
        flatten(child, [...path, field(key)], rows);
  }
  return rows;
}

function Fields({ data, title }: { data: PrintValue; title: string }) {
  const entries = list(data);
  const objects = entries.map(record);
  const columns = Object.keys(objects[0] ?? {});
  const comparable =
    entries.length > 1 &&
    columns.length > 0 &&
    objects.every(
      (row) =>
        Object.keys(row).length === columns.length &&
        columns.every((key) => Object.hasOwn(row, key) && isAtom(row[key]!)),
    );
  if (comparable) {
    const tables = [];
    for (let start = 0; start < columns.length; start += 5) {
      const segment = columns.slice(start, start + 5);
      tables.push(
        <table className="print-series" aria-label={title} key={start}>
          <thead>
            <tr>
              <th scope="col">№</th>
              {segment.map((key) => (
                <th key={key} scope="col">
                  {field(key)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {objects.map((row, index) => (
              <tr key={index}>
                <th scope="row">{index + 1}</th>
                {segment.map((key) => {
                  const value = row[key] ?? null;
                  return (
                    <td key={key}>
                      {isAtom(value) ? checksumText(display(value)) : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>,
      );
    }
    return <>{tables}</>;
  }
  if (
    entries.length > 1 &&
    entries.every((item) => Array.isArray(item) && item.every(isAtom))
  ) {
    return (
      <table className="print-series" aria-label={title}>
        <thead>
          <tr>
            <th scope="col">№</th>
            <th scope="col">Значения в порядке источника</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry, index) => (
            <tr key={index}>
              <th scope="row">{index + 1}</th>
              <td>
                {list(entry)
                  .map((value) => (isAtom(value) ? display(value) : ""))
                  .join(" · ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if (
    entries.length &&
    objects.some((item) =>
      Object.values(item).some(
        (child) => !isAtom(child) && flatten(child).length > 18,
      ),
    )
  ) {
    return (
      <>
        {entries.map((item, index) => (
          <div key={index} className="appendix-group">
            {entries.length > 1 && (
              <h3>
                {title} · {index + 1}
              </h3>
            )}
            <Fields data={item} title={title} />
          </div>
        ))}
      </>
    );
  }
  const value = record(data);
  const groups = Object.entries(value);
  const nested = groups.filter(
    ([, item]) => !isAtom(item) && flatten(item).length > 5,
  );
  const keys = new Set(nested.map(([key]) => key));
  const base = nested.length
    ? Object.fromEntries(groups.filter(([key]) => !keys.has(key)))
    : data;
  const rows =
    nested.length && !Object.keys(record(base)).length ? [] : flatten(base);
  function table(items: Row[], label: string) {
    return (
      <table className="fields" aria-label={label}>
        <thead>
          <tr>
            <th scope="col">Поле</th>
            <th scope="col">Значение</th>
          </tr>
        </thead>
        <tbody>
          {items.map(({ name, value }, index) => (
            <tr key={index}>
              <th scope="row">{name}</th>
              <td>{checksumText(value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <>
      {rows.length > 0 && table(rows, title)}
      {nested.map(([key, item]) => (
        <div key={key} className="appendix-group">
          <h3>{field(key)}</h3>
          {typeof item === "object" && item !== null ? (
            <Fields data={item} title={field(key)} />
          ) : (
            table(flatten(item), field(key))
          )}
        </div>
      ))}
    </>
  );
}

function Monitoring({ data }: { data: PrintValue }) {
  const periods = list(record(data).items).map(record);
  const currency = record(record(data).parameters).currency;
  const maximum = Math.max(
    0,
    ...periods.map((row) => Number(record(row.price).median) || 0),
  );
  if (!periods.length) return null;
  return (
    <figure aria-label="Сохранённые ряды цен предложения">
      <figcaption>
        Медиана цены предложения ·{" "}
        {typeof currency === "string" ? currency : "валюта источника"}
      </figcaption>
      <table aria-label="Сравнение зафиксированных периодов">
        <thead>
          <tr>
            {[
              "Период",
              "Наблюдения",
              "Объявления",
              "Медиана",
              "Индекс",
              "Охват",
            ].map((title) => (
              <th scope="col" key={title}>
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {periods.map((row, index) => {
            const median = record(row.price).median;
            const value = typeof median === "number" ? median : null;
            const indicator = record(row.index).value;
            return (
              <tr key={index}>
                <th scope="row">{String(row.period)}</th>
                <td>{String(row.observations)}</td>
                <td>{String(row.listings)}</td>
                <td>
                  {display(value)}
                  {value !== null && maximum > 0 && (
                    <svg
                      className="data-bar"
                      viewBox="0 0 100 4"
                      preserveAspectRatio="none"
                      aria-hidden="true"
                    >
                      <rect
                        width={Math.max(0, (100 * value) / maximum)}
                        height="4"
                      />
                    </svg>
                  )}
                </td>
                <td>
                  {typeof indicator === "number" ? display(indicator) : "—"}
                </td>
                <td>{row.complete ? "Полный" : "Ограничен"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="caption">
        Длины полос отсчитаны от нуля по наибольшей сохранённой медиане. Медиана
        относится к наблюдаемым предложениям. Прочие величины приведены в
        приложении.
      </p>
    </figure>
  );
}

function GeographicReference({ data }: { data: PrintValue }) {
  const coordinates =
    record(data).coordinates ?? record(list(data)[0]).anchor_wgs84;
  if (
    !Array.isArray(coordinates) ||
    coordinates.length !== 2 ||
    !coordinates.every((value) => typeof value === "number")
  ) {
    return null;
  }
  const [lng, lat] = coordinates as number[];
  if (
    lng === undefined ||
    lat === undefined ||
    !Number.isFinite(lng) ||
    !Number.isFinite(lat)
  )
    return null;
  return (
    <figure className="coordinate-reference">
      <figcaption>Координаты из сохранённого источника · WGS84</figcaption>
      <svg
        viewBox="0 0 250 70"
        role="img"
        aria-label="Координатная схема положения по исходным данным"
      >
        <path d="M20 12v45h200M120 12v45M20 33h200" />
        <circle cx="120" cy="33" r="6" />
      </svg>
      <p className="caption">
        Долгота {display(lng)}° · широта {display(lat)}°. Точка привязки без
        картографической подложки и границ участка.
      </p>
    </figure>
  );
}

export function PrintLayout({
  source,
  choice,
  signature,
  stylesheet,
}: {
  source: PrintSource;
  choice: Presentation;
  signature: ReactNode;
  stylesheet: string;
}) {
  const doc = source.document;
  const passport = doc.kind === "passport";
  const profile = passport ? choice.profile : "report";
  const mode = passport ? profileTitles[choice.profile] : "Аналитический отчёт";
  const selected = presentationSections(source, choice);
  const optional = selected.filter((part) => part.key !== "limitations");
  const limitations = [
    ...new Set([
      ...doc.limitations,
      ...selected
        .filter((part) => part.key === "limitations")
        .flatMap((part) =>
          list(part.data).filter(
            (item): item is string => typeof item === "string",
          ),
        ),
    ]),
  ];
  const exported = new Date().toISOString();
  const manifest = {
    source_id: source.id,
    source_version: source.version,
    source_content_sha256: source.sha256,
    source_definition_id: source.definition_id,
    analytical_as_of: doc.as_of,
    presentation_profile: profile,
    template_version: printVersion,
    included_sections: selected.map((part) => part.key),
    exported_at: exported,
  };
  function sectionContent(part: PrintSection) {
    const executive = passport && choice.profile === "executive";
    const value = executive ? executiveData(part) : part.data;
    return (
      <>
        {part.key === "monitoring" && <Monitoring data={part.data} />}
        {(part.key === "gis" || part.key === "spatial") && (
          <GeographicReference data={part.data} />
        )}
        {value !== null &&
          (part.key === "monitoring" ? (
            <>
              <Fields
                title="Метаданные ряда"
                data={Object.fromEntries(
                  Object.entries(record(value)).filter(
                    ([key]) => key !== "items",
                  ),
                )}
              />
              <h3>Приложение · сохранённые ряды</h3>
              {list(record(value).items).map((row, index) => (
                <div className="appendix-group" key={index}>
                  <h4>{String(record(row).period ?? index + 1)}</h4>
                  <Fields data={row} title="Показатели периода" />
                </div>
              ))}
            </>
          ) : (
            <Fields data={value} title={part.title} />
          ))}
      </>
    );
  }
  return (
    <html
      lang="ru"
      data-apelsinai=""
      data-theme="light"
      data-profile="enterprise"
      data-presentation={printVersion}
      data-print-profile={profile}
    >
      <head>
        <meta charSet="utf-8" />
        <meta
          httpEquiv="Content-Security-Policy"
          content="default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; form-action 'none'"
        />
        <title>{doc.title}</title>
        <style>{stylesheet}</style>
      </head>
      <body>
        <header>
          {signature}
          <p className="eyebrow">{mode}</p>
          <h1>{doc.title}</h1>
          <p className="meta">
            Версия источника {source.version} · аналитическая дата {doc.as_of} ·
            сохранено {source.created_at}
          </p>
          <p className="meta">
            Источник {source.id} · SHA-256 {checksumText(source.sha256)}
          </p>
          <p className="meta">
            Шаблон {printVersion} · экспорт {exported}
          </p>
        </header>
        <main>
          {doc.identity && (
            <section id="identity">
              <h2>Идентичность</h2>
              <Fields data={doc.identity} title="Идентичность" />
            </section>
          )}
          {optional.length > 4 && profile !== "executive" && (
            <nav aria-label="Содержание">
              <h2>Содержание</h2>
              <ol>
                {optional.map((part, index) => (
                  <li key={part.key}>
                    <a href={"#part-" + index}>{part.title}</a>
                  </li>
                ))}
              </ol>
            </nav>
          )}
          {optional.map((part, index) => (
            <section key={part.key} id={"part-" + index}>
              <h2>
                {part.title === doc.title
                  ? "Результаты и исходные показатели"
                  : part.title}
              </h2>
              <p className="status">{states[part.status] ?? part.status}</p>
              {sectionContent(part)}
            </section>
          ))}
          <section id="sources">
            <h2>Источники и разрешения</h2>
            <Fields data={source.manifest} title="Допуск и источники" />
          </section>
          <section id="limitations">
            <h2>Ограничения</h2>
            {passport && (
              <p>
                Аналитическое представление APELSINAI не заменяет выписку ЕГРН,
                кадастровый документ или профессиональный отчёт об оценке. Цены
                предложения не подтверждают факт сделки.
              </p>
            )}
            {limitations.length > 0 && (
              <ul>
                {limitations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
          </section>
          {profile === "full" && (
            <section>
              <h2>Приложение · параметры исходной версии</h2>
              <Fields data={doc.parameters} title="Параметры" />
            </section>
          )}
          <section id="manifest">
            {profile === "executive" ? (
              <p className="caption">
                Манифест представления · Дефиниция{" "}
                {manifest.source_definition_id}. Разделы:{" "}
                {selected.map((part) => part.title).join(" · ")}.
              </p>
            ) : (
              <>
                <h2>Манифест представления</h2>
                <Fields
                  data={{
                    ...manifest,
                    included_sections: selected.map((part) => part.title),
                  }}
                  title="Версии и состав"
                />
              </>
            )}
          </section>
        </main>
        <template id="reip-export-manifest">
          {JSON.stringify(manifest)}
        </template>
      </body>
    </html>
  );
}
