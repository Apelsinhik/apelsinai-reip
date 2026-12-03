CREATE TABLE reip.math_definition (
    id uuid PRIMARY KEY,
    model_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    feature_dataset_id uuid NOT NULL REFERENCES reip.feature_dataset(id) ON DELETE RESTRICT,
    definition jsonb NOT NULL,
    definition_sha256 text NOT NULL CHECK (definition_sha256 ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(model_id,version)
);
CREATE TABLE reip.math_event (
    id uuid PRIMARY KEY,
    definition_id uuid NOT NULL REFERENCES reip.math_definition(id) ON DELETE CASCADE,
    status text NOT NULL CHECK (status IN ('draft','validated','calculated','reviewed','archived')),
    author text NOT NULL,
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX math_event_definition ON reip.math_event(definition_id,created_at,id);
CREATE TABLE reip.math_scenario (
    id uuid PRIMARY KEY,
    scenario_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    definition_id uuid NOT NULL REFERENCES reip.math_definition(id) ON DELETE RESTRICT,
    command jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(scenario_id,version)
);
CREATE TABLE reip.math_execution (
    id uuid PRIMARY KEY,
    definition_id uuid NOT NULL REFERENCES reip.math_definition(id) ON DELETE RESTRICT,
    scenario_id uuid REFERENCES reip.math_scenario(id) ON DELETE RESTRICT,
    feature_dataset_id uuid NOT NULL REFERENCES reip.feature_dataset(id) ON DELETE RESTRICT,
    command jsonb NOT NULL,
    request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[a-f0-9]{64}$'),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed','stopped')),
    progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    stop_requested boolean NOT NULL DEFAULT false,
    result jsonb,
    artifact jsonb,
    resource_usage jsonb,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE UNIQUE INDEX math_execution_unique ON reip.math_execution(request_sha256) WHERE status IN ('queued','running','completed');
CREATE INDEX math_execution_queue ON reip.math_execution(status,created_at,id);
CREATE INDEX math_execution_definition ON reip.math_execution(definition_id,created_at,id);
