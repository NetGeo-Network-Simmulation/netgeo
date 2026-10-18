-- =============================================================================
-- Migration 0002 — store_full_model (DOWN / rollback)
-- DESTRUKTIF: menghapus tabel entitas fisik/edu/RF dan kolom node/link/project tambahan.
-- Tabel projects/nodes/links/scenarios/config_artifacts milik sketsa lama dibiarkan
-- (kolom tambahan saja yang dicabut); hapus manual bila memang tidak dipakai.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

DROP TABLE IF EXISTS import_snapshots CASCADE;
DROP TABLE IF EXISTS grade_results CASCADE;
DROP TABLE IF EXISTS activities CASCADE;
DROP TABLE IF EXISTS rf_studies CASCADE;
DROP TABLE IF EXISTS fiber_paths CASCADE;
DROP TABLE IF EXISTS cables CASCADE;
DROP TABLE IF EXISTS racks CASCADE;
DROP TABLE IF EXISTS sites CASCADE;

DROP INDEX IF EXISTS ix_nodes_rack_id;
DROP INDEX IF EXISTS ix_nodes_site_id;
ALTER TABLE IF EXISTS nodes
    DROP COLUMN IF EXISTS nos_type, DROP COLUMN IF EXISTS lat, DROP COLUMN IF EXISTS lon,
    DROP COLUMN IF EXISTS radio, DROP COLUMN IF EXISTS rack_id, DROP COLUMN IF EXISTS ru_start,
    DROP COLUMN IF EXISTS ru_span, DROP COLUMN IF EXISTS site_id, DROP COLUMN IF EXISTS device_type_id,
    DROP COLUMN IF EXISTS mount, DROP COLUMN IF EXISTS installed_modules, DROP COLUMN IF EXISTS power_state;
ALTER TABLE IF EXISTS links DROP COLUMN IF EXISTS status;
ALTER TABLE IF EXISTS projects DROP COLUMN IF EXISTS mode;

COMMIT;
