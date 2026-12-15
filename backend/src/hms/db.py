import argparse

from hms.config import Settings
from hms.infrastructure.database import build_engine, migrate
from hms.infrastructure.seed import seed_demo


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage the HMS database")
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("upgrade")
    up.add_argument("revision", nargs="?", default="head")
    down = commands.add_parser("downgrade")
    down.add_argument("revision")
    commands.add_parser("seed")
    args = parser.parse_args()
    settings = Settings()  # type: ignore[call-arg]
    engine = build_engine(settings.database_url.get_secret_value())
    try:
        if args.command == "seed":
            if settings.app_env != "development" or not settings.demo_enabled:
                parser.error("Seed requires development and DEMO_ENABLED=true")
            if settings.demo_password is None:
                parser.error("Seed requires DEMO_PASSWORD")
            seed_demo(engine, settings.demo_password.get_secret_value())
        else:
            migrate(engine, args.revision, downgrade=args.command == "downgrade")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
