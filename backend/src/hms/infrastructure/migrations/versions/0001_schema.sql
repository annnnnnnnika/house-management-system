CREATE TABLE app_user (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE CHECK (email = lower(btrim(email)) AND email <> ''),
    password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE organization (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (btrim(name) <> ''),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE house (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id) ON DELETE RESTRICT,
    address text NOT NULL CHECK (btrim(address) <> ''),
    timezone text NOT NULL DEFAULT 'Asia/Omsk',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, address),
    UNIQUE (id, organization_id)
);

CREATE TABLE unit (
    id uuid PRIMARY KEY,
    house_id uuid NOT NULL REFERENCES house(id) ON DELETE RESTRICT,
    number text NOT NULL CHECK (btrim(number) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (house_id, number),
    UNIQUE (id, house_id)
);

CREATE TABLE account (
    id uuid PRIMARY KEY,
    unit_id uuid NOT NULL,
    house_id uuid NOT NULL,
    organization_id uuid NOT NULL,
    number text NOT NULL CHECK (btrim(number) <> ''),
    closed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (unit_id, house_id) REFERENCES unit(id, house_id) ON DELETE RESTRICT,
    FOREIGN KEY (house_id, organization_id) REFERENCES house(id, organization_id) ON DELETE RESTRICT,
    UNIQUE (organization_id, number)
);
CREATE UNIQUE INDEX account_open_unit ON account(unit_id) WHERE closed_at IS NULL;
CREATE INDEX account_open_house_number ON account(house_id, number, id) WHERE closed_at IS NULL;

CREATE TABLE staff_grant (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user(id) ON DELETE RESTRICT,
    house_id uuid NOT NULL REFERENCES house(id) ON DELETE RESTRICT,
    role text NOT NULL CHECK (role IN ('representative', 'specialist')),
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX staff_grant_active
    ON staff_grant(user_id, house_id, role) WHERE revoked_at IS NULL;

CREATE TABLE membership (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user(id) ON DELETE RESTRICT,
    account_id uuid NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    CHECK (revoked_at IS NULL OR revoked_at >= created_at)
);
CREATE UNIQUE INDEX membership_active ON membership(user_id, account_id) WHERE revoked_at IS NULL;
CREATE INDEX membership_user_history ON membership(user_id);
CREATE INDEX membership_account_active ON membership(account_id, id) WHERE revoked_at IS NULL;

CREATE TABLE invitation (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    email text NOT NULL CHECK (email = lower(btrim(email)) AND email <> ''),
    token_hash text NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    used_at timestamptz,
    revoked_at timestamptz,
    CHECK (used_at IS NULL OR revoked_at IS NULL)
);
CREATE UNIQUE INDEX invitation_unspent ON invitation(account_id, email)
    WHERE used_at IS NULL AND revoked_at IS NULL;

CREATE TABLE charge (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    period date NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),
    status text NOT NULL CHECK (status IN ('draft', 'published', 'paid')),
    total_minor bigint NOT NULL CHECK (
        total_minor BETWEEN 0 AND 99999999999 AND (status = 'draft' OR total_minor > 0)
    ),
    version bigint NOT NULL CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (account_id, period)
);

CREATE TABLE charge_line (
    id uuid PRIMARY KEY,
    charge_id uuid NOT NULL REFERENCES charge(id) ON DELETE RESTRICT,
    name text NOT NULL CHECK (btrim(name) <> ''),
    normalized_name text NOT NULL CHECK (btrim(normalized_name) <> ''),
    position smallint NOT NULL CHECK (position BETWEEN 0 AND 49),
    amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND 99999999999),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (charge_id, normalized_name),
    UNIQUE (charge_id, position)
);

CREATE TABLE payment (
    id uuid PRIMARY KEY,
    charge_id uuid NOT NULL REFERENCES charge(id) ON DELETE RESTRICT,
    actor_id uuid NOT NULL REFERENCES app_user(id) ON DELETE RESTRICT,
    amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND 99999999999),
    created_at timestamptz NOT NULL,
    resolved_at timestamptz,
    status text NOT NULL CHECK (status IN ('pending', 'succeeded', 'failed')),
    reason text,
    version bigint NOT NULL CHECK (version > 0),
    CHECK (
        (status = 'pending' AND resolved_at IS NULL AND reason IS NULL)
        OR (status = 'succeeded' AND resolved_at IS NOT NULL AND reason IS NULL)
        OR (status = 'failed' AND resolved_at IS NOT NULL AND reason IS NOT NULL
            AND reason IN ('expired', 'declined'))
    ),
    CHECK (resolved_at IS NULL OR resolved_at >= created_at)
);
CREATE UNIQUE INDEX payment_active_or_success ON payment(charge_id)
    WHERE status IN ('pending', 'succeeded');
CREATE INDEX payment_charge_history ON payment(charge_id, created_at DESC, id DESC);

CREATE TABLE report (
    id uuid PRIMARY KEY,
    house_id uuid NOT NULL REFERENCES house(id) ON DELETE RESTRICT,
    period date NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),
    revision int NOT NULL CHECK (revision > 0),
    version bigint NOT NULL CHECK (version > 0),
    status text NOT NULL CHECK (status IN ('draft', 'published', 'superseded')),
    previous_report_id uuid,
    replacement_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    UNIQUE (house_id, period, revision),
    UNIQUE (id, house_id, period),
    FOREIGN KEY (previous_report_id, house_id, period)
        REFERENCES report(id, house_id, period) ON DELETE RESTRICT,
    CHECK (previous_report_id IS DISTINCT FROM id),
    CHECK ((previous_report_id IS NULL AND replacement_reason IS NULL) OR
           (previous_report_id IS NOT NULL AND replacement_reason IS NOT NULL
            AND btrim(replacement_reason) <> '')),
    CHECK ((status = 'draft') = (published_at IS NULL))
);
CREATE UNIQUE INDEX report_active ON report(house_id, period) WHERE status = 'published';

CREATE TABLE expense (
    id uuid PRIMARY KEY,
    report_id uuid NOT NULL REFERENCES report(id) ON DELETE RESTRICT,
    category text NOT NULL CHECK (btrim(category) <> ''),
    normalized_category text NOT NULL CHECK (btrim(normalized_category) <> ''),
    explanation text NOT NULL,
    position int NOT NULL CHECK (position >= 0),
    amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND 99999999999),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (report_id, normalized_category),
    UNIQUE (report_id, position)
);

CREATE TABLE announcement (
    id uuid PRIMARY KEY,
    house_id uuid NOT NULL REFERENCES house(id) ON DELETE RESTRICT,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 120),
    body text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 4000),
    version bigint NOT NULL CHECK (version > 0),
    status text NOT NULL CHECK (status IN ('draft', 'published', 'archived')),
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    archived_at timestamptz,
    CHECK ((status = 'draft') = (published_at IS NULL)),
    CHECK ((status = 'archived') = (archived_at IS NOT NULL)),
    CHECK (archived_at IS NULL OR archived_at >= published_at)
);
CREATE INDEX announcement_published_feed ON announcement(house_id, published_at DESC, id DESC)
    WHERE status = 'published';
CREATE INDEX announcement_house ON announcement(house_id);

CREATE TABLE session (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user(id) ON DELETE RESTRICT,
    family_id uuid NOT NULL,
    refresh_hash text NOT NULL UNIQUE CHECK (refresh_hash ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    replaced_at timestamptz,
    revoked_at timestamptz
);
CREATE INDEX session_family ON session(family_id);

CREATE TABLE login_limit (
    scope text PRIMARY KEY,
    started_at timestamptz NOT NULL,
    failures int NOT NULL CHECK (failures >= 0)
);

CREATE TABLE audit_log (
    id uuid PRIMARY KEY,
    actor_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
    resource_id uuid NOT NULL,
    action text NOT NULL CHECK (btrim(action) <> ''),
    outcome text NOT NULL DEFAULT 'success',
    created_at timestamptz NOT NULL,
    request_id text
);

CREATE TABLE idempotency_record (
    actor_id uuid NOT NULL REFERENCES app_user(id) ON DELETE RESTRICT,
    operation text NOT NULL CHECK (operation <> ''),
    key text NOT NULL CHECK (key ~ '^[A-Za-z0-9._-]{1,128}$'),
    fingerprint text NOT NULL CHECK (fingerprint <> ''),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    result_type text NOT NULL CHECK (result_type IN ('Charge', 'Payment', 'Report', 'Announcement')),
    result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    PRIMARY KEY (actor_id, operation, key)
);

CREATE TABLE outbox (
    id uuid PRIMARY KEY,
    aggregate_id uuid NOT NULL,
    aggregate_version bigint NOT NULL CHECK (aggregate_version > 0),
    event_type text NOT NULL CHECK (event_type <> ''),
    schema_version int NOT NULL CHECK (schema_version > 0),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    delivered_at timestamptz
);
CREATE INDEX outbox_pending ON outbox(created_at, id) WHERE delivered_at IS NULL;

CREATE TABLE inbox (
    id uuid PRIMARY KEY,
    consumer text NOT NULL CHECK (consumer <> ''),
    event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL CHECK (status IN ('processed', 'ignored')),
    UNIQUE (consumer, event_id)
);
