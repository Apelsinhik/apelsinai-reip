CREATE TABLE reip.ml_experiment (
    id uuid PRIMARY KEY,
    feature_dataset_id uuid NOT NULL REFERENCES reip.feature_dataset(id) ON DELETE CASCADE,
    command jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed','stopped')),
    progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    stop_requested boolean NOT NULL DEFAULT false,
    result jsonb,
    model_artifact jsonb,
    resource_usage jsonb,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);
CREATE INDEX ml_experiment_queue ON reip.ml_experiment(status,created_at,id);
CREATE INDEX ml_experiment_dataset ON reip.ml_experiment(feature_dataset_id,created_at,id);
