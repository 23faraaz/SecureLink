\set ON_ERROR_STOP on
BEGIN;

-- Use a dedicated database and fresh, non-owner runtime login roles.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"api_role", :"worker_role", :"dashboard_role";

-- Restrict each login to the columns and sequences its own queries use.
GRANT SELECT (id, url, url_key, clicks), INSERT (id, url, url_key), UPDATE (clicks)
    ON public.urls TO :"api_role";
GRANT USAGE ON SEQUENCE public.url_code_id_seq TO :"api_role";

GRANT INSERT (short_code, clicked_at)
    ON public.click_events TO :"worker_role";
GRANT USAGE ON SEQUENCE public.click_events_id_seq TO :"worker_role";
GRANT INSERT (event_key) ON public.processed_click_events TO :"worker_role";
GRANT SELECT (short_code, hour, clicks),
    INSERT (short_code, hour, clicks), UPDATE (clicks)
    ON public.click_stats_hourly TO :"worker_role";

GRANT SELECT (id, url, clicks, created_at) ON public.urls TO :"dashboard_role";
GRANT SELECT (short_code, hour, clicks) ON public.click_stats_hourly TO :"dashboard_role";
GRANT SELECT (short_code, clicked_at)
    ON public.click_events TO :"dashboard_role";

COMMIT;
