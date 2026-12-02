ALTER TABLE reip.gis_layer
    ADD COLUMN category text NOT NULL DEFAULT 'analytical'
        CHECK (category IN ('base', 'administrative', 'parcels', 'buildings', 'roads',
            'transport', 'social', 'water', 'forest', 'restrictions', 'analytical', 'cadastral')),
    ADD COLUMN revoked_at timestamptz,
    ADD COLUMN verification_status text NOT NULL DEFAULT 'geometry_validated'
        CHECK (verification_status IN ('geometry_validated', 'requires_external_review')),
    DROP CONSTRAINT gis_layer_synthetic_check;

ALTER TABLE reip.gis_feature
    DROP CONSTRAINT gis_feature_geometry_kind_check,
    ADD CONSTRAINT gis_feature_geometry_kind_check CHECK
        (geometry_kind IN ('Point', 'MultiPoint', 'LineString', 'MultiLineString', 'Polygon', 'MultiPolygon')),
    ADD COLUMN original_geometry jsonb;
