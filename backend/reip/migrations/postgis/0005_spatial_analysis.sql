ALTER TABLE reip.gis_layer
    ADD COLUMN coverage_bounds double precision[],
    ADD COLUMN complete_coverage boolean NOT NULL DEFAULT false,
    ADD COLUMN infrastructure_types text[] NOT NULL DEFAULT '{}',
    ADD CHECK (NOT complete_coverage OR coalesce(array_length(coverage_bounds,1),0)=4);

ALTER TABLE reip.gis_feature ADD COLUMN infrastructure_type text;
CREATE INDEX gis_feature_infrastructure_geography ON reip.gis_feature
    USING gist ((geom::public.geography)) WHERE infrastructure_type IS NOT NULL;
CREATE INDEX gis_listing_geography ON reip.gis_listing USING gist ((geom::public.geography)) WHERE geom IS NOT NULL;

CREATE TABLE reip.gis_spatial_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    source_row bigint,
    layer_ids uuid[] NOT NULL,
    result jsonb NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX gis_spatial_run_version ON reip.gis_spatial_run(dataset_version_id);
