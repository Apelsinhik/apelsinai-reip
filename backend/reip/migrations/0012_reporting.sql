CREATE TABLE reip.report_definition (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('quality','market','monitoring','spatial','ai','ml','math','passport')),
    title text NOT NULL,
    anchor jsonb NOT NULL CHECK (jsonb_typeof(anchor)='object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE reip.report_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    definition_id uuid NOT NULL REFERENCES reip.report_definition(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    document jsonb NOT NULL CHECK (jsonb_typeof(document)='object'),
    manifest jsonb NOT NULL CHECK (jsonb_typeof(manifest)='object'),
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(definition_id,version)
);
CREATE INDEX report_version_recent ON reip.report_version(created_at DESC,id);
