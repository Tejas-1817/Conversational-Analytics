-- 021_dashboard_ai_summary_and_privacy.sql
-- Enforce creator-only dashboard privacy and add AI overview summary metadata & tenant toggle

-- 1. Enforce private visibility on all existing dashboards
UPDATE dashboards SET visibility = 'private' WHERE visibility <> 'private';
ALTER TABLE dashboards ALTER COLUMN visibility SET DEFAULT 'private';

-- 2. Add AI overview summary metadata columns on dashboards
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS overview_source TEXT NOT NULL DEFAULT 'manual';
UPDATE dashboards SET overview_source = 'manual' WHERE overview_source IS NULL;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS overview_generated_at TIMESTAMPTZ;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS overview_inputs_hash TEXT;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS overview_model TEXT;

-- 3. Add tenant-level toggle for dashboard AI summaries
ALTER TABLE tenant_policies ADD COLUMN IF NOT EXISTS allow_dashboard_ai_summary BOOLEAN NOT NULL DEFAULT true;
