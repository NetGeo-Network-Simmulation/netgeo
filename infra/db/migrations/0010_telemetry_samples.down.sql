-- =============================================================================
-- Migration 0010 - telemetry_samples (DOWN / rollback)
-- Drops the reported telemetry; topologies are untouched.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

DROP TABLE IF EXISTS telemetry_samples;

COMMIT;
