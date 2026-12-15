import ast
import re
import sys
from importlib.util import resolve_name
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PACKAGE = BACKEND / "src" / "hms"
GLOSSARY = BACKEND.parent / "docs" / "domain" / "glossary.md"
ALLOWED = {
    "domain": {"hms.domain"},
    "application": {"hms.application", "hms.domain"},
}


def import_targets(path: Path) -> set[str]:
    parts = path.relative_to(PACKAGE).with_suffix("").parts
    package = ".".join(("hms", *parts[:-1]))
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.update(item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = resolve_name("." * node.level + (node.module or ""), package)
                if node.module is None:
                    targets.update(f"{base}.{item.name}" for item in node.names)
                    continue
            else:
                base = node.module or ""
            targets.add(base)
    return targets


def test_domain_and_application_depend_only_on_inner_layers() -> None:
    violations = []
    for layer, permitted in ALLOWED.items():
        for path in (PACKAGE / layer).rglob("*.py"):
            for name in import_targets(path):
                standard = name.split(".", 1)[0] in sys.stdlib_module_names
                allowed = any(
                    name == prefix or name.startswith(prefix + ".") for prefix in permitted
                )
                if not standard and not allowed:
                    violations.append(f"{path.relative_to(PACKAGE)}: {name}")
    assert not violations, "\n".join(sorted(violations))


def test_domain_class_names_follow_glossary() -> None:
    documented: set[str] = set()
    prohibited: set[str] = set()
    entries = GLOSSARY.read_text(encoding="utf-8").split("## Слова, которые не используются", 1)
    for line in entries[0].splitlines():
        if match := re.match(r"^\| [^|]+ \| ([A-Z][A-Za-z]+) \|", line):
            documented.add(match[1])
    for line in entries[1].splitlines():
        if match := re.match(r"^\| ([A-Z][A-Za-z]+) \|", line):
            prohibited.add(match[1])
    classes = {
        node.name
        for path in (PACKAGE / "domain").glob("*.py")
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.ClassDef)
    }
    assert len(documented) == 15
    assert documented <= classes, f"Missing domain names: {documented - classes}"
    assert not prohibited & classes, f"Prohibited names: {prohibited & classes}"
