CREATE TABLE reip.market_snapshot (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid NOT NULL UNIQUE REFERENCES reip.dataset_version(id) ON DELETE RESTRICT,
    series text NOT NULL,
    dataset_class text NOT NULL CHECK (dataset_class IN ('synthetic','user_local')),
    observed_at timestamptz,
    retrieved_at timestamptz,
    coverage text NOT NULL CHECK (coverage IN ('complete','partial','unavailable')),
    scope jsonb NOT NULL CHECK (jsonb_typeof(scope)='object'),
    removal_evidence jsonb NOT NULL CHECK (jsonb_typeof(removal_evidence)='object'),
    registered_at timestamptz NOT NULL DEFAULT now(),
    CHECK (retrieved_at IS NULL OR observed_at IS NULL OR retrieved_at>=observed_at)
);
CREATE INDEX market_snapshot_series ON reip.market_snapshot(dataset_class,series,observed_at,id);
