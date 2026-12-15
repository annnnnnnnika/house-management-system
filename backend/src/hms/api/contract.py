from pathlib import Path
from typing import Any

import yaml


def load_contract() -> dict[str, Any]:
    candidates = (Path("openapi.yaml"), Path("../openapi.yaml"))
    for path in candidates:
        if path.is_file():
            spec = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(spec, dict):
                return spec
    raise RuntimeError("HMS OpenAPI contract is missing")
