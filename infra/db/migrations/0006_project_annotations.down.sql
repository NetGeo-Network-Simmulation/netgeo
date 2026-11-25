-- =============================================================================
-- Migration 0006 - project_annotations (DOWN / rollback)
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE IF EXISTS projects DROP COLUMN IF EXISTS annotations;

COMMIT;
