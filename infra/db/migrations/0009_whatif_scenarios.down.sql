-- =============================================================================
-- Migration 0009 - whatif_scenarios (DOWN / rollback)
-- Drops the saved what-if scenarios; topologies are untouched.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

DROP TABLE IF EXISTS whatif_scenarios;

COMMIT;
