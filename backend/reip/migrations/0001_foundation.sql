CREATE TABLE reip.data_source (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_type text NOT NULL,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_type, name)
);

CREATE TABLE reip.source_permission (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL REFERENCES reip.data_source(id),
    allow_import boolean NOT NULL DEFAULT false,
    allow_analytics boolean NOT NULL DEFAULT false,
    allow_export boolean NOT NULL DEFAULT false,
    granted_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    revoked_at timestamptz,
    UNIQUE (id, source_id),
    CHECK (expires_at > granted_at),
    CHECK (revoked_at >= granted_at)
);

CREATE TABLE reip.dataset (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL REFERENCES reip.data_source(id),
    name text NOT NULL,
    dataset_class text NOT NULL CHECK (dataset_class IN ('synthetic', 'historical')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, dataset_class, name),
    UNIQUE (id, source_id)
);

CREATE TABLE reip.dataset_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id uuid NOT NULL,
    source_id uuid NOT NULL,
    permission_id uuid NOT NULL,
    version_number integer NOT NULL CHECK (version_number > 0),
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[a-f0-9]{64}$'),
    profile_sha256 text NOT NULL CHECK (profile_sha256 ~ '^[a-f0-9]{64}$'),
    profile jsonb NOT NULL CHECK (jsonb_typeof(profile) = 'object'),
    status text NOT NULL DEFAULT 'staging' CHECK (status IN ('staging', 'committed', 'failed', 'stopped')),
    created_at timestamptz NOT NULL DEFAULT now(),
    committed_at timestamptz,
    UNIQUE (dataset_id, version_number),
    UNIQUE (dataset_id, source_sha256, profile_sha256),
    FOREIGN KEY (dataset_id, source_id) REFERENCES reip.dataset(id, source_id),
    FOREIGN KEY (permission_id, source_id) REFERENCES reip.source_permission(id, source_id),
    CHECK ((status = 'committed') = (committed_at IS NOT NULL))
);

CREATE TABLE reip.import_job (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid NOT NULL UNIQUE REFERENCES reip.dataset_version(id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued', 'running', 'waiting_limit', 'stop_requested', 'stopped', 'failed', 'completed'
    )),
    attempt integer NOT NULL DEFAULT 1 CHECK (attempt > 0),
    processed bigint NOT NULL DEFAULT 0 CHECK (processed >= 0),
    accepted bigint NOT NULL DEFAULT 0 CHECK (accepted >= 0),
    quarantined bigint NOT NULL DEFAULT 0 CHECK (quarantined >= 0),
    excluded bigint NOT NULL DEFAULT 0 CHECK (excluded >= 0),
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (processed = accepted + quarantined + excluded)
);

CREATE TABLE reip.dataset_artifact (
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id),
    ordinal integer NOT NULL CHECK (ordinal > 0),
    relative_path text NOT NULL UNIQUE,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes > 0),
    row_count bigint NOT NULL CHECK (row_count >= 0),
    PRIMARY KEY (dataset_version_id, ordinal)
);

CREATE TABLE reip.data_quality_result (
    dataset_version_id uuid PRIMARY KEY REFERENCES reip.dataset_version(id),
    processed bigint NOT NULL CHECK (processed >= 0),
    accepted bigint NOT NULL CHECK (accepted >= 0),
    quarantined bigint NOT NULL CHECK (quarantined >= 0),
    excluded bigint NOT NULL CHECK (excluded >= 0),
    metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
    evaluated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (processed = accepted + quarantined + excluded)
);

CREATE TABLE reip.audit_event (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id),
    import_job_id uuid NOT NULL REFERENCES reip.import_job(id),
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX audit_event_import_job_idx ON reip.audit_event (import_job_id, occurred_at);
