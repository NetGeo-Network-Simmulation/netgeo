-- =============================================================================
-- Migration 0004 - power_feeds (DOWN / rollback)
-- Drops power_feeds; every power feed edge is lost.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

DROP TABLE IF EXISTS power_feeds;

COMMIT;
