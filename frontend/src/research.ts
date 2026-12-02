const base = "/api/v1/research";

export const fieldLabels = {
  price: "Цена, ₽",
  area: "Площадь, м²",
  rooms: "Комнаты",
  latitude: "Широта",
  longitude: "Долгота",
  description: "Описание",
  category: "Категория",
  source_listing_id: "ID объявления в источнике",
  published_at: "Дата публикации",
  currency: "Валюта",
  observed_at: "Дата наблюдения",
  acquired_at: "Дата получения",
  operation: "Тип операции",
  region: "Регион",
  locality: "Населённый пункт",
  address: "Адрес",
  spatial_accuracy: "Точность геопривязки",
  coordinate_crs: "Система координат",
  coordinate_order: "Порядок координат",
  source_url: "URL источника",
  house_area: "Площадь дома, м²",
  living_area: "Жилая площадь, м²",
  land_area: "Площадь участка",
  land_area_unit: "Единица площади участка",
  floors: "Этажность",
  built_year: "Год постройки",
  wall_material: "Материал стен",
  foundation: "Фундамент",
  roof: "Кровля",
  heating: "Отопление",
  electricity: "Электроснабжение",
  gas: "Газоснабжение",
  water: "Водоснабжение",
  sewer: "Канализация",
  building_condition: "Состояние здания",
  access_road: "Подъездная дорога",
  building_cadastral: "Кадастровый номер дома",
  land_cadastral: "Кадастровый номер участка",
  cadastral_number: "Кадастровый номер",
  land_category: "Категория земель по источнику",
  permitted_use: "ВРИ по источнику",
  use_claim: "Назначение со слов продавца",
  buildings: "Строения",
  fence: "Ограждение",
  terrain: "Рельеф",
  restrictions: "Ограничения",
  location_description: "Описание местоположения",
  offer_scope: "Состав предложения",
} as const;

export const propertyLabels = {
  apartment: "Квартиры",
  residential_house: "Жилые дома",
  land_parcel: "Земельные участки",
  unknown: "Тип не определён",
} as const;
export type PropertyType = keyof typeof propertyLabels;
export type AreaUnit = "m2" | "sotka" | "ha";
export type ImportProfile = {
  default_type?: Exclude<PropertyType, "unknown">;
  land_area_unit?: AreaUnit;
  store_source_url: boolean;
};
export type Admission = {
  source_name: string;
  acquired_on: string;
  provenance: string;
  usage_basis: string;
  attest_local: boolean;
  external_ai: "restricted" | "attested";
  public_distribution: "restricted" | "attested";
};

export type Field = keyof typeof fieldLabels;
export type Mapping = Partial<Record<Field, string>>;

export type CsvPreview = {
  upload_id: string;
  filename: string;
  encoding: string;
  delimiter: string;
  columns: string[];
  sample: string[][];
  suggested_mapping: Mapping;
  dataset_class: "synthetic" | "user_local";
};

type JobStatus =
  | "queued"
  | "running"
  | "stop_requested"
  | "waiting_limit"
  | "committed"
  | "failed"
  | "stopped";

export type ImportJob = {
  job_id: string;
  dataset_version_id: string;
  status: JobStatus;
  reused?: boolean;
  attempt: number;
  processed: number;
  accepted: number;
  quarantined: number;
  excluded: number;
  input_count: number | null;
  error_code?: string | null;
};

export type Quality = {
  input_count: number;
  accepted: number;
  quarantined: number;
  excluded: number;
  warning_rows: number;
  duplicate_rows: number;
  issues: Record<string, number>;
  property_counts: Record<string, Record<string, number>>;
};

export type Dataset = {
  dataset_id: string;
  dataset_version_id: string;
  name: string;
  version: number;
  status: string;
  source_name: string;
  dataset_class: string;
  created_at: string;
  committed_at?: string | null;
  quality: Quality | null;
};

export type DatasetDetails = Dataset & {
  columns: string[];
  mapping: Mapping;
  source_sha256: string;
  encoding: string;
  delimiter: string;
  property_profile: ImportProfile | null;
  source_admission: Omit<Admission, "attest_local"> | null;
};

export const dispositionLabels = {
  accepted: "Принято",
  quarantined: "Карантин",
  excluded: "Исключено",
} as const;

export type Disposition = keyof typeof dispositionLabels;

export type RegistryRecord = {
  source_row: number;
  price: number | null;
  area: number | null;
  rooms: number | null;
  category: string | null;
  disposition: Disposition;
  issues: {
    code: string;
    field: string | null;
    severity: "warning" | "error";
  }[];
  record_kind: string;
  source_listing_id: string | null;
  property_type: PropertyType;
  currency: string | null;
};

export type RegistryDetail = RegistryRecord & {
  description: string | null;
  latitude: number | null;
  longitude: number | null;
  published_at: string | null;
  historical: Record<string, number | string | null> | null;
  listing_id: string;
  listing_version_id: string;
  property_data: {
    classification: {
      method: string;
      raw: string | null;
      column: string | null;
    };
    common: Record<string, string>;
    attributes: Record<
      string,
      { value: string | number; raw: string; unit?: string; raw_unit?: string }
    >;
    cadastral: {
      number: string;
      raw: string;
      object_type: PropertyType;
      status: string;
      source: string;
    }[];
  } | null;
  relationships: {
    id: string;
    status: string;
    source_reference: string;
    evidence: string;
    checked_on?: string;
  }[];
  cadastral_reviews: {
    id: string;
    cadastral_number: string;
    status: string;
    source_reference: string;
    checked_on: string;
  }[];
  raw: { columns: Record<string, string | null>; extra: string[] };
  provenance: {
    source_name: string;
    source_sha256: string;
    source_row: number;
    attributes: Record<string, string>;
  };
};

type RegistryPage = {
  items: RegistryRecord[];
  total: number;
  page: number;
  page_size: number;
};

export type Bin = { label: string; count: number };
export type Analytics = {
  count: number;
  mean_price: number | null;
  median_price: number | null;
  mean_price_per_m2: number | null;
  price_distribution: Bin[];
  area_distribution: Bin[];
  rooms_distribution: Bin[];
  population: string;
  property_type: PropertyType | null;
  property_counts: Partial<Record<PropertyType, number>>;
  currency: string | null;
  mean_price_per_sotka: number | null;
  median_price_per_sotka: number | null;
  attributes: Record<string, Bin[]>;
};

export const jobLabels: Record<JobStatus, string> = {
  queued: "В очереди",
  running: "Обработка",
  stop_requested: "Остановка запрошена",
  waiting_limit: "Достигнут лимит хранилища",
  committed: "Импорт завершён",
  failed: "Сбой импорта",
  stopped: "Импорт остановлен",
};

export const terminal = (status: JobStatus) =>
  status === "committed" || status === "stopped" || status === "failed";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly requestId?: string,
  ) {
    super("Research API request failed");
  }
}

const safeToken = (value: unknown) =>
  typeof value === "string" && /^[a-z0-9_-]{1,80}$/i.test(value)
    ? value
    : undefined;

export async function request<T>(
  path: string,
  init?: RequestInit,
  timeout = 30_000,
): Promise<T> {
  const signal = init?.signal
    ? AbortSignal.any([init.signal, AbortSignal.timeout(timeout)])
    : AbortSignal.timeout(timeout);
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      cache: "no-store",
      ...init,
      signal,
      headers: { Accept: "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "connection_error");
  }

  const requestId = safeToken(response.headers.get("x-request-id"));
  const body = await response.json().catch(() => undefined);
  if (!response.ok) {
    throw new ApiError(
      response.status,
      safeToken(body?.code) ?? "request_failed",
      requestId,
    );
  }
  if (body === undefined) {
    throw new ApiError(response.status, "invalid_response", requestId);
  }
  return body as T;
}

const path = (version: string) => `/datasets/${encodeURIComponent(version)}`;
const job = (id: string) => `/imports/${encodeURIComponent(id)}`;

export const research = {
  preview(file: File, admission?: Admission, signal?: AbortSignal) {
    const body = new FormData();
    body.append("file", file);
    body.append("synthetic", admission ? "false" : "true");
    if (admission) body.append("admission", JSON.stringify(admission));
    return request<CsvPreview>("/uploads/preview", {
      method: "POST",
      body,
      signal,
    });
  },
  createImport(
    uploadId: string,
    name: string,
    mapping: Mapping,
    profile: ImportProfile,
  ) {
    return request<ImportJob>("/imports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        upload_id: uploadId,
        name,
        mapping,
        property_profile: profile,
      }),
    });
  },
  importStatus(id: string, signal?: AbortSignal) {
    return request<ImportJob>(job(id), { signal });
  },
  importAction(id: string, action: "stop" | "restart") {
    return request<ImportJob>(`${job(id)}/${action}`, { method: "POST" });
  },
  datasets(signal?: AbortSignal) {
    return request<{ items: Dataset[] }>("/datasets", { signal });
  },
  dataset(version: string, signal?: AbortSignal) {
    return request<DatasetDetails>(path(version), { signal });
  },
  quality(version: string, signal?: AbortSignal) {
    return request<Quality>(`${path(version)}/quality`, { signal });
  },
  records(version: string, query: URLSearchParams, signal?: AbortSignal) {
    return request<RegistryPage>(`${path(version)}/records?${query}`, {
      signal,
    });
  },
  record(version: string, row: number, signal?: AbortSignal) {
    return request<RegistryDetail>(`${path(version)}/records/${row}`, {
      signal,
    });
  },
  analytics(
    version: string,
    signal?: AbortSignal,
    propertyType?: PropertyType,
  ) {
    const suffix = propertyType
      ? `?property_type=${encodeURIComponent(propertyType)}`
      : "";
    return request<Analytics>(`${path(version)}/analytics${suffix}`, {
      signal,
    });
  },
};

export const number = new Intl.NumberFormat("ru-RU", {
  maximumFractionDigits: 2,
});
export const currency = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
export const offerPrice = (value: number | null, unit: string | null) =>
  value === null
    ? "—"
    : unit === "RUB"
      ? currency.format(value)
      : [number.format(value), unit].filter(Boolean).join(" ");
export const dateTime = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "medium",
  timeStyle: "short",
});
