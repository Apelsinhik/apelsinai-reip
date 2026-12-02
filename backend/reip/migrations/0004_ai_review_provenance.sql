ALTER TABLE reip.ai_review DROP CONSTRAINT ai_review_decision_check;
ALTER TABLE reip.ai_review ADD COLUMN external_source jsonb;
ALTER TABLE reip.ai_review ADD CONSTRAINT ai_review_decision_check
    CHECK (decision IN ('accept', 'correct', 'reject', 'defer', 'verify'));
ALTER TABLE reip.ai_review ADD CONSTRAINT ai_review_external_provenance
    CHECK ((decision = 'verify') = (external_source IS NOT NULL));

ALTER TABLE reip.ai_candidate ADD COLUMN conflict_reasons jsonb NOT NULL DEFAULT '[]';
UPDATE reip.ai_candidate SET conflict_reasons = jsonb_build_array(reason)
WHERE validation_status = 'conflict' AND reason IS NOT NULL;
