-- =============================================================================
-- Migration 0002 — store_full_model (UP)
-- Tabel yang dipakai backend/app/store/postgres.py (PostgresRepository), kini mencakup
-- SEMUA entitas yang dipersist MemoryRepository (state.json): kolom node yang hilang
-- (nos_type, lat, lon, radio, rack_id, ru_start, ru_span, site_id, device_type_id,
-- mount, installed_modules), links.status, projects.mode, dan tabel sites, racks, cables,
-- fiber_paths, rf_studies, activities, grade_results, import_snapshots.
--
-- Nama tabel jamak milik ORM; tidak bentrok dengan project/node/link (tunggal) milik 0001.
-- Idempotent: CREATE ... IF NOT EXISTS untuk database baru, ALTER ... ADD COLUMN IF NOT
-- EXISTS untuk database yang dibuat dari sketsa ORM lama. Isi DDL di bawah dijaga
-- tests/test_postgres_mapping.py agar tidak menyimpang dari ORM.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

CREATE TABLE IF NOT EXISTS activities (
    id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS cables (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    link_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_cables_link_id ON cables (link_id);

CREATE INDEX IF NOT EXISTS ix_cables_project_id ON cables (project_id);

CREATE TABLE IF NOT EXISTS fiber_paths (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_fiber_paths_project_id ON fiber_paths (project_id);

CREATE TABLE IF NOT EXISTS grade_results (
    id VARCHAR(36) NOT NULL,
    activity_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_grade_results_activity_id ON grade_results (activity_id);

CREATE TABLE IF NOT EXISTS import_snapshots (
    node_id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (node_id)
);

CREATE INDEX IF NOT EXISTS ix_import_snapshots_project_id ON import_snapshots (project_id);

CREATE TABLE IF NOT EXISTS projects (
    id VARCHAR(36) NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    mode VARCHAR(16) NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS racks (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    site_id VARCHAR(36),
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_racks_project_id ON racks (project_id);

CREATE INDEX IF NOT EXISTS ix_racks_site_id ON racks (site_id);

CREATE TABLE IF NOT EXISTS rf_studies (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_rf_studies_project_id ON rf_studies (project_id);

CREATE TABLE IF NOT EXISTS sites (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_sites_project_id ON sites (project_id);

CREATE TABLE IF NOT EXISTS links (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    a_iface VARCHAR(36) NOT NULL,
    b_iface VARCHAR(36) NOT NULL,
    type VARCHAR(16) NOT NULL,
    bandwidth INTEGER NOT NULL,
    delay FLOAT NOT NULL,
    loss FLOAT NOT NULL,
    mtu INTEGER NOT NULL,
    status VARCHAR(16) NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_links_a_iface ON links (a_iface);

CREATE INDEX IF NOT EXISTS ix_links_b_iface ON links (b_iface);

CREATE INDEX IF NOT EXISTS ix_links_project_id ON links (project_id);

CREATE TABLE IF NOT EXISTS nodes (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(255) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    nos VARCHAR(32) NOT NULL,
    nos_type VARCHAR(64),
    mode VARCHAR(8) NOT NULL,
    x FLOAT NOT NULL,
    y FLOAT NOT NULL,
    lat FLOAT,
    lon FLOAT,
    radio JSONB,
    status VARCHAR(16) NOT NULL,
    config_ref VARCHAR(36),
    interfaces JSONB NOT NULL,
    intent JSONB,
    rack_id VARCHAR(36),
    ru_start INTEGER,
    ru_span INTEGER NOT NULL,
    site_id VARCHAR(36),
    device_type_id VARCHAR(128),
    mount JSONB,
    installed_modules JSONB,
    power_state VARCHAR(3) NOT NULL DEFAULT 'on',
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_nodes_project_id ON nodes (project_id);

CREATE INDEX IF NOT EXISTS ix_nodes_rack_id ON nodes (rack_id);

CREATE INDEX IF NOT EXISTS ix_nodes_site_id ON nodes (site_id);

CREATE TABLE IF NOT EXISTS scenarios (
    id VARCHAR(36) NOT NULL,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(255) NOT NULL,
    steps JSONB NOT NULL,
    expected_outcomes JSONB NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_scenarios_project_id ON scenarios (project_id);

CREATE TABLE IF NOT EXISTS config_artifacts (
    id VARCHAR(36) NOT NULL,
    node_id VARCHAR(36) NOT NULL,
    vendor VARCHAR(32) NOT NULL,
    format VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    generated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(node_id) REFERENCES nodes (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_config_artifacts_node_id ON config_artifacts (node_id);

-- Database yang sudah punya tabel dari sketsa lama: tambahkan kolom yang dulu hilang.
ALTER TABLE projects ADD COLUMN IF NOT EXISTS mode VARCHAR(16) NOT NULL DEFAULT 'pure-sim';
ALTER TABLE links ADD COLUMN IF NOT EXISTS status VARCHAR(16) NOT NULL DEFAULT 'up';
ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS nos_type VARCHAR(64),
    ADD COLUMN IF NOT EXISTS lat FLOAT,
    ADD COLUMN IF NOT EXISTS lon FLOAT,
    ADD COLUMN IF NOT EXISTS radio JSONB,
    ADD COLUMN IF NOT EXISTS rack_id VARCHAR(36),
    ADD COLUMN IF NOT EXISTS ru_start INTEGER,
    ADD COLUMN IF NOT EXISTS ru_span INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS site_id VARCHAR(36),
    ADD COLUMN IF NOT EXISTS device_type_id VARCHAR(128),
    ADD COLUMN IF NOT EXISTS mount JSONB,
    ADD COLUMN IF NOT EXISTS installed_modules JSONB,
    ADD COLUMN IF NOT EXISTS power_state VARCHAR(3) NOT NULL DEFAULT 'on';
CREATE INDEX IF NOT EXISTS ix_nodes_rack_id ON nodes (rack_id);
CREATE INDEX IF NOT EXISTS ix_nodes_site_id ON nodes (site_id);

COMMIT;
