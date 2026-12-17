from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE platform_operator (
            user_id uuid PRIMARY KEY REFERENCES app_user(id)
        );
        CREATE TABLE subscription (
            organization_id uuid PRIMARY KEY REFERENCES organization(id),
            tariff integer NOT NULL CHECK (tariff BETWEEN 0 AND 100000),
            enabled boolean NOT NULL
        );
        CREATE TABLE contact (
            organization_id uuid PRIMARY KEY REFERENCES organization(id),
            phone text NOT NULL, email text NOT NULL, office text NOT NULL, hours text NOT NULL,
            details text NOT NULL, site text NOT NULL, description text NOT NULL
        );
        CREATE TABLE inquiry (
            id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES account(id),
            author uuid NOT NULL REFERENCES app_user(id),
            body text NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 2000),
            created_at timestamptz NOT NULL DEFAULT now(),
            reply text CHECK (length(btrim(reply)) BETWEEN 1 AND 2000),
            answered_at timestamptz, responder uuid REFERENCES app_user(id),
            CHECK ((reply IS NULL) = (answered_at IS NULL) AND
                   (reply IS NULL) = (responder IS NULL))
        );
        CREATE INDEX inquiry_account ON inquiry(account_id, created_at DESC);
        CREATE TABLE notification_seen (
            user_id uuid NOT NULL REFERENCES app_user(id),
            event_key text NOT NULL,
            PRIMARY KEY(user_id,event_key)
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE notification_seen, inquiry, contact, subscription, platform_operator")
