\set ON_ERROR_STOP on
\getenv api_password SECURELINK_API_DB_PASSWORD
\getenv worker_password SECURELINK_WORKER_DB_PASSWORD
\getenv dashboard_password SECURELINK_DASHBOARD_DB_PASSWORD

-- The local bootstrap job provisions logins. grants.sql controls their access.
SELECT format(
    '%s ROLE %I LOGIN PASSWORD %L',
    CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name)
        THEN 'ALTER' ELSE 'CREATE' END,
    role_name,
    role_password
)
FROM (VALUES
    ('securelink_api', :'api_password'),
    ('securelink_worker', :'worker_password'),
    ('securelink_dashboard', :'dashboard_password')
) AS runtime_roles(role_name, role_password)
\gexec
