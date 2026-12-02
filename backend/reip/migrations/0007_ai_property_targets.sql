ALTER TABLE reip.ai_target ADD COLUMN property_type text NOT NULL DEFAULT 'apartment'
    CHECK (property_type IN ('apartment','residential_house','land_parcel','unknown'));
