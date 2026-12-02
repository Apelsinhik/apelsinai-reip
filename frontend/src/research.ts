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
} as const;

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
};

export type RegistryDetail = RegistryRecord & {
  description: string | null;
  latitude: number | null;
  longitude: number | null;
  published_at: string | null;
  historical: Record<string, number | string | null> | null;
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
  preview(file: File, signal?: AbortSignal) {
    const body = new FormData();
    body.append("file", file);
    body.append("synthetic", "true");
    return request<CsvPreview>("/uploads/preview", {
      method: "POST",
      body,
      signal,
    });
  },
  createImport(uploadId: string, name: string, mapping: Mapping) {
    return request<ImportJob>("/imports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ upload_id: uploadId, name, mapping }),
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
  analytics(version: string, signal?: AbortSignal) {
    return request<Analytics>(`${path(version)}/analytics`, { signal });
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
export const dateTime = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "medium",
  timeStyle: "short",
});
