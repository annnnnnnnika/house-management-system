-- Run as the local Compose owner after upgrade, including on existing volumes.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hms_api') THEN
        CREATE ROLE hms_api LOGIN PASSWORD 'api-local-only';
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO hms_api;
GRANT SELECT ON alembic_version, house, unit, account, staff_grant TO hms_api;
-- SELECT FOR UPDATE requires UPDATE on at least one column.
GRANT UPDATE (id) ON house, account, app_user TO hms_api;
GRANT SELECT, INSERT ON app_user TO hms_api;
GRANT SELECT, INSERT, UPDATE ON membership, invitation, charge, payment,
    report, announcement, session, idempotency_record TO hms_api;
GRANT SELECT, INSERT, DELETE ON charge_line, expense TO hms_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON login_limit TO hms_api;
GRANT INSERT ON audit_log, outbox TO hms_api;
