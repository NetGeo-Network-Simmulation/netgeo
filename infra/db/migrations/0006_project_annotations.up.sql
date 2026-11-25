-- =============================================================================
-- Migration 0006 - project_annotations (UP)
-- Project-owned canvas annotations. Additive and idempotent; old projects get [].
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS annotations JSONB NOT NULL DEFAULT '[]'::jsonb;

COMMIT;
