-- =============================================================================
-- Migration 0010 - telemetry_samples (UP)
-- Reported interface state for the digital twin (NG-TW-04): latest sample per interface.
-- Idempotent. Kept honest against the ORM by tests/test_postgres_mapping.py.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

CREATE TABLE IF NOT EXISTS telemetry_samples (
    iface_id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (iface_id)
);

CREATE INDEX IF NOT EXISTS ix_telemetry_samples_project_id ON telemetry_samples (project_id);

COMMIT;
