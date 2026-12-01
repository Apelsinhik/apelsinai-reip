export type ServiceCheck = {
  available: boolean;
  httpStatus?: number;
  requestId?: string;
};

export type ReadinessCheck = ServiceCheck & {
  state: "ready" | "not_ready" | "unreachable";
  database?: string;
  storage?: string;
};

export type ConnectionSnapshot = {
  backend: ServiceCheck;
  readiness: ReadinessCheck;
  version?: string;
  checkedAt: Date;
};

type ProbeResult = ServiceCheck & {
  body?: Record<string, unknown>;
};

async function probe(path: string, signal: AbortSignal): Promise<ProbeResult> {
  try {
    const response = await fetch(path, {
      signal,
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    const value: unknown = await response.json().catch(() => null);
    const body =
      value && typeof value === "object" && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : undefined;

    return {
      available: response.ok,
      body,
      httpStatus: response.status,
      requestId: response.headers.get("x-request-id") ?? undefined,
    };
  } catch {
    return { available: false };
  }
}

function readCheck(body: ProbeResult["body"], key: string) {
  const checks = body?.checks;
  if (!checks || typeof checks !== "object") return undefined;

  const value = (checks as Record<string, unknown>)[key];
  return typeof value === "string" ? value : undefined;
}

export async function checkConnection(
  signal: AbortSignal,
): Promise<ConnectionSnapshot> {
  const [health, readiness, service] = await Promise.all([
    probe("/healthz", signal),
    probe("/readyz", signal),
    probe("/api/v1/research/status", signal),
  ]);
  const state = readiness.body?.status;
  const validReadiness =
    (readiness.httpStatus === 200 && state === "ready") ||
    (readiness.httpStatus === 503 && state === "not_ready");

  return {
    backend: {
      available: health.available && health.body?.status === "ok",
      httpStatus: health.httpStatus,
      requestId: health.requestId,
    },
    readiness: {
      available: validReadiness,
      state: validReadiness ? state : "unreachable",
      database: validReadiness
        ? readCheck(readiness.body, "database")
        : undefined,
      storage: validReadiness
        ? readCheck(readiness.body, "storage")
        : undefined,
      httpStatus: readiness.httpStatus,
      requestId: readiness.requestId,
    },
    version:
      service.available && typeof service.body?.version === "string"
        ? service.body.version
        : undefined,
    checkedAt: new Date(),
  };
}
