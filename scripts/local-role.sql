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

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hms_relay') THEN
        CREATE ROLE hms_relay LOGIN PASSWORD 'relay-local-only';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'hms_worker') THEN
        CREATE ROLE hms_worker LOGIN PASSWORD 'worker-local-only';
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO hms_relay, hms_worker;
GRANT SELECT, UPDATE (delivered_at) ON outbox TO hms_relay;
GRANT SELECT ON outbox TO hms_worker;
GRANT SELECT, INSERT, UPDATE (status) ON inbox TO hms_worker;
GRANT SELECT (id,email,active) ON app_user TO hms_worker;
GRANT SELECT (user_id,account_id,created_at,revoked_at) ON membership TO hms_worker;
GRANT SELECT (id,house_id,closed_at) ON account TO hms_worker;
GRANT SELECT (id,account_id,version) ON charge TO hms_worker;
GRANT SELECT (id,actor_id,charge_id,status) ON payment TO hms_worker;
GRANT SELECT (id,house_id,status,version) ON report TO hms_worker;

GRANT SELECT ON platform_operator TO hms_api;
GRANT SELECT, INSERT, UPDATE ON contact, subscription TO hms_api;
GRANT SELECT, INSERT ON notification_seen, organization, unit TO hms_api;
GRANT SELECT, INSERT, UPDATE(reply, responder, answered_at) ON inquiry TO hms_api;
GRANT INSERT ON house, account, staff_grant TO hms_api;
GRANT UPDATE(revoked_at) ON staff_grant TO hms_api;
