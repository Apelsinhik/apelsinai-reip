CREATE TABLE reip.feature_formula (
    feature_id text NOT NULL CHECK (feature_id ~ '^f_[a-z][a-z0-9_]{1,45}$'),
    version integer NOT NULL CHECK (version > 0),
    definition jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(feature_id,version)
);
CREATE TABLE reip.feature_dataset (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    property_type text NOT NULL CHECK(property_type IN ('apartment','residential_house','land_parcel')),
    recipe_sha256 text NOT NULL CHECK(recipe_sha256 ~ '^[a-f0-9]{64}$'),
    manifest jsonb NOT NULL,
    artifact jsonb NOT NULL,
    quality jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(dataset_version_id,recipe_sha256)
);
CREATE INDEX feature_dataset_version ON reip.feature_dataset(dataset_version_id,created_at,id);
