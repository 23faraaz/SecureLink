\set ON_ERROR_STOP on
-- Validate the retention period before deleting click detail rows.
SELECT (:'retention_days'::integer BETWEEN 1 AND 3650) AS valid_retention \gset
\if :valid_retention
DELETE FROM public.click_events
WHERE processed_at < (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')
    - make_interval(days => :'retention_days'::integer);
\else
DO $$ BEGIN RAISE EXCEPTION 'retention_days must be between 1 and 3650'; END $$;
\endif
