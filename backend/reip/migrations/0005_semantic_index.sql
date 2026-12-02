CREATE TABLE reip.semantic_index (
    dataset_version_id uuid PRIMARY KEY REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    source_sha256 text NOT NULL CHECK (length(source_sha256) = 64),
    profile text NOT NULL,
    dimensions int NOT NULL CHECK (dimensions = 384),
    records int NOT NULL CHECK (records BETWEEN 1 AND 200),
    measurements jsonb NOT NULL,
    built_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reip.semantic_vector (
    dataset_version_id uuid NOT NULL REFERENCES reip.semantic_index(dataset_version_id) ON DELETE CASCADE,
    source_row bigint NOT NULL CHECK (source_row > 0),
    text_sha256 text NOT NULL CHECK (length(text_sha256) = 64),
    vector bytea NOT NULL CHECK (octet_length(vector) = 1536),
    PRIMARY KEY (dataset_version_id, source_row)
);
