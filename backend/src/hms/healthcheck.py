import os
from urllib.error import URLError
from urllib.request import urlopen


def main() -> int:
    port = os.environ.get("PORT", "8000")
    try:
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            return 0 if response.status == 200 else 1
    except (OSError, URLError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
