-- =============================================================================
-- Migration 0004 - power_feeds (UP)
-- Power feed graph edges (PWR-2a): outlet of a power device (or a named utility) -> inlet of a
-- consumer, with side A|B and phase. Document table like cables/racks (``data`` = the full model).
-- Idempotent. Kept honest against the ORM by tests/test_postgres_mapping.py.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

CREATE TABLE IF NOT EXISTS power_feeds (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_power_feeds_project_id ON power_feeds (project_id);

COMMIT;
