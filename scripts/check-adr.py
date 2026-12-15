from pathlib import Path
import re
import sys

directory = Path("docs/adr")
index = (directory / "README.md").read_text(encoding="utf-8")
required = {
    "Контекст",
    "Движущие факторы",
    "Альтернативы",
    "Решение",
    "Последствия",
    "Условие пересмотра",
}
entries = sorted(directory.glob("[0-9]*.md"))
numbers = set()
errors = []
if not entries:
    errors.append("No ADR files found")
for path in entries:
    name = re.fullmatch(r"(\d{4})-[a-z0-9-]+\.md", path.name)
    if not name or name[1] in numbers:
        errors.append(f"{path}: invalid or duplicate number")
    else:
        numbers.add(name[1])
    text = path.read_text(encoding="utf-8")
    headings = set(re.findall(r"^## (.+)$", text, re.MULTILINE))
    missing = required - headings
    if missing:
        errors.append(f"{path}: missing sections {', '.join(sorted(missing))}")
    if not re.search(r"^\*\*Статус\*\*\s+\S", text, re.MULTILINE):
        errors.append(f"{path}: missing status")
    if f"({path.name})" not in index:
        errors.append(f"{path}: missing from ADR index")
if errors:
    sys.exit("\n".join(errors))
print(f"Verified {len(entries)} ADR entries")
