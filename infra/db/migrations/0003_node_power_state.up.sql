-- =============================================================================
-- Migration 0003 - node_power_state (UP)
-- Node.power_state ("on" | "off", default "on") for the hot-swap guard (UX-BE, C7-A).
-- Additive and idempotent; existing rows read as powered on. Kept honest against the ORM by
-- tests/test_postgres_mapping.py.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS power_state VARCHAR(3) NOT NULL DEFAULT 'on';

COMMIT;
