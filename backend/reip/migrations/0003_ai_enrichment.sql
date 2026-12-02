CREATE TABLE reip.ai_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_key uuid NOT NULL UNIQUE,
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id),
    mode text NOT NULL CHECK (mode IN ('rules', 'enhanced')),
    status text NOT NULL CHECK (status IN ('queued', 'running', 'stop_requested', 'completed', 'stopped', 'failed')),
    catalogue_version text NOT NULL,
    model_version jsonb,
    prompt_version text,
    prompt_sha256 text,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE INDEX ai_run_queue ON reip.ai_run(created_at, id) WHERE status = 'queued';
CREATE INDEX ai_run_history ON reip.ai_run(dataset_version_id, created_at DESC);

CREATE TABLE reip.ai_target (
    run_id uuid NOT NULL REFERENCES reip.ai_run(id) ON DELETE CASCADE,
    source_row bigint NOT NULL CHECK (source_row > 0),
    source_listing_id text,
    description text,
    description_sha256 text,
    original_values jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processed', 'skipped', 'stopped', 'failed')),
    missing_attributes jsonb NOT NULL DEFAULT '[]',
    error_code text,
    llm_attempted boolean NOT NULL DEFAULT false,
    measurements jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (run_id, source_row)
);

CREATE TABLE reip.ai_candidate (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL,
    source_row bigint NOT NULL,
    attribute text NOT NULL,
    extracted_value jsonb NOT NULL,
    normalized_value jsonb NOT NULL,
    mechanisms jsonb NOT NULL,
    validation_status text NOT NULL CHECK (validation_status IN ('reviewable', 'conflict', 'rejected')),
    reason text,
    FOREIGN KEY (run_id, source_row) REFERENCES reip.ai_target(run_id, source_row) ON DELETE CASCADE
);

CREATE INDEX ai_candidate_target ON reip.ai_candidate(run_id, source_row, attribute);

CREATE TABLE reip.ai_evidence (
    candidate_id uuid NOT NULL REFERENCES reip.ai_candidate(id) ON DELETE CASCADE,
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL CHECK (end_offset > start_offset),
    quote text NOT NULL,
    PRIMARY KEY (candidate_id, start_offset, end_offset),
    CHECK (char_length(quote) = end_offset - start_offset)
);

CREATE TABLE reip.ai_review (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES reip.ai_candidate(id) ON DELETE CASCADE,
    decision text NOT NULL CHECK (decision IN ('accept', 'correct', 'reject')),
    reviewed_value jsonb,
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ai_review_history ON reip.ai_review(candidate_id, created_at DESC, id);
