\set ON_ERROR_STOP on
BEGIN;

-- Run in a freshly migrated database dedicated to the benchmark.
CREATE TEMP TABLE load_size AS SELECT :accounts::integer AS accounts;
DO $$
BEGIN
    IF EXISTS (SELECT FROM account) OR EXISTS (SELECT FROM organization) THEN
        RAISE EXCEPTION 'A fresh benchmark database is required';
    END IF;
    IF (SELECT accounts FROM load_size) NOT IN (10000, 100000) THEN
        RAISE EXCEPTION 'Use 10000 or 100000 accounts';
    END IF;
    IF NOT EXISTS (SELECT FROM app_user WHERE email = 'load@hms.example' AND active) THEN
        RAISE EXCEPTION 'Register load@hms.example before seeding';
    END IF;
END $$;

INSERT INTO organization (id, name)
VALUES (md5('load:org')::uuid, 'Нагрузочные данные');

INSERT INTO house (id, organization_id, address)
SELECT md5('load:house:' || n)::uuid, md5('load:org')::uuid, 'Тестовый дом ' || n
FROM load_size CROSS JOIN LATERAL generate_series(1, accounts / 100) AS n;

INSERT INTO unit (id, house_id, number)
SELECT md5('load:unit:' || n)::uuid, md5('load:house:' || ((n - 1) / 100 + 1))::uuid,
       n::text
FROM load_size CROSS JOIN LATERAL generate_series(1, accounts) AS n;

INSERT INTO account (id, unit_id, house_id, organization_id, number)
SELECT md5('load:account:' || number)::uuid, id, house_id, md5('load:org')::uuid, number
FROM unit;

-- One benchmark user accesses the same 100 accounts at both dataset sizes.
INSERT INTO membership (id, user_id, account_id)
SELECT md5('load:membership:' || a.number)::uuid, u.id, a.id
FROM app_user u CROSS JOIN account a
WHERE u.email = 'load@hms.example' AND a.house_id = md5('load:house:1')::uuid;

INSERT INTO charge (id, account_id, period, status, total_minor, version)
SELECT md5('load:charge:' || a.number || ':' || m)::uuid, a.id,
       (date_trunc('month', now() AT TIME ZONE 'Asia/Omsk') - make_interval(months => m))::date,
       'published', 160050, 1
FROM account a CROSS JOIN generate_series(0, 9) AS m;

INSERT INTO charge_line (id, charge_id, name, normalized_name, position, amount_minor)
SELECT md5(c.id::text || ':' || l.position)::uuid, c.id, l.name, lower(l.name), l.position, l.amount
FROM charge c CROSS JOIN (VALUES (0, 'Отопление', 125000), (1, 'Содержание жилья', 35050))
    AS l(position, name, amount);

COMMIT;
ANALYZE;
SELECT (SELECT count(*) FROM account) AS accounts, (SELECT count(*) FROM charge) AS charges;
