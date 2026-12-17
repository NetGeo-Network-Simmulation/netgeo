-- =============================================================================
-- Migration 0009 - whatif_scenarios (UP)
-- Saved what-if scenarios (NG-TW-05): link/node up-down changes + reachability probes, re-run on
-- demand against the current twin. Document table like power_feeds (``data`` = the full model).
-- Idempotent. Kept honest against the ORM by tests/test_postgres_mapping.py.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

CREATE TABLE IF NOT EXISTS whatif_scenarios (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_whatif_scenarios_project_id ON whatif_scenarios (project_id);

COMMIT;
