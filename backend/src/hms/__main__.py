import re
import sys

import uvicorn
from pydantic import ValidationError

from hms.api.app import create_app
from hms.config import Settings
from hms.logging import configure_logging


def main() -> int:
    try:
        settings = Settings()  # type: ignore[call-arg]  # Required fields are read from the environment.
    except ValidationError as error:
        for issue in error.errors(include_input=False, include_context=False):
            field = str(issue["loc"][0]) if issue["loc"] else "settings"
            label = field.upper() if re.fullmatch(r"[a-zA-Z_]{1,64}", field) else "SETTINGS"
            print(f"Invalid configuration: {label} ({issue['type']})", file=sys.stderr)
        return 2

    configure_logging(settings.log_level)
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",
        port=settings.port,
        log_config=None,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
