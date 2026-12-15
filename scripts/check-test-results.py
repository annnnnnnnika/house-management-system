"""Enforce measured test results and link Must criteria to executed tests."""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_BRANCH_PERCENT = 70
MIN_MUTATION_PERCENT = 70


def check_branches(report: Path) -> None:
    data = json.loads(report.read_text(encoding="utf-8"))
    covered, total = 0, 0
    for package in ("domain", "application"):
        files = [
            entry["summary"]
            for name, entry in data["files"].items()
            if f"/hms/{package}/" in f"/{name}"
        ]
        hits = sum(entry["covered_branches"] for entry in files)
        branches = sum(entry["num_branches"] for entry in files)
        if not branches:
            raise ValueError(f"No branch coverage for {package}")
        print(f"{package}: {hits}/{branches} branches ({hits / branches:.2%})")
        covered += hits
        total += branches
    print(f"Fast business tests: {covered}/{total} branches ({covered / total:.2%})")
    if 100 * covered < MIN_BRANCH_PERCENT * total:
        raise ValueError(f"Fast branch coverage must be at least {MIN_BRANCH_PERCENT}%")


def check_mutation(report: Path) -> None:
    data = json.loads(report.read_text(encoding="utf-8"))
    killed, total = data["killed"], data["total"]
    if not total or total != sum(data[key] for key in ("killed", "survived", "no_tests")):
        raise ValueError("Mutation run is empty or contains inconclusive results")
    print(f"Billing mutation score: {killed}/{total} ({killed / total:.2%})")
    if 100 * killed < MIN_MUTATION_PERCENT * total:
        raise ValueError(f"Mutation score must be at least {MIN_MUTATION_PERCENT}%")


def check_traceability(report: Path) -> None:
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    matrix = (ROOT / "docs" / "traceability.md").read_text(encoding="utf-8")
    sections = re.split(r"^### (FR-\d+) · [^\n]+$", requirements, flags=re.M)
    must = {
        key
        for key, body in zip(sections[1::2], sections[2::2], strict=True)
        if re.search(r"^\*\*Приоритет\*\* Must\.", body, re.M)
    }
    if not must:
        raise ValueError("No Must stories found in requirements")
    declared = set(re.findall(r"^\| (FR-\d+\.\d+) \|", requirements, re.M))
    criteria = {key for key in declared if key.split(".")[0] in must}
    if {key.split(".")[0] for key in criteria} != must:
        raise ValueError("Every Must story needs acceptance criteria")

    table = re.findall(r"^\| (FR-\d+\.\d+) \| ([^|]+) \|", matrix, re.M)
    linked: dict[str, set[str]] = {}
    for key, cell in table:
        if key in linked:
            raise ValueError(f"Duplicate evidence row for {key}")
        linked[key] = set(re.findall(r"`(tests/[^ `]+\.py::test_[A-Za-z0-9_]+)`", cell))

    all_nodes: set[str] = set()
    nonpassing: set[str] = set()
    for case in ET.parse(report).iter("testcase"):
        module = case.attrib["classname"].replace(".", "/")
        name = case.attrib["name"].split("[", 1)[0]
        node = f"{module}.py::{name}"
        all_nodes.add(node)
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            nonpassing.add(node)

    passed = all_nodes - nonpassing
    unverified = []
    for key in sorted(criteria):
        tests = linked.get(key, set())
        if not tests or tests - passed:
            unverified.append(f"{key}: {', '.join(sorted(tests - passed)) or 'no evidence'}")
    print(f"Must criteria verified: {len(criteria) - len(unverified)}/{len(criteria)}")
    if unverified:
        raise ValueError("Missing or nonpassing test evidence:\n" + "\n".join(unverified))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["branches", "mutation", "traceability"])
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    checks = {
        "branches": check_branches,
        "mutation": check_mutation,
        "traceability": check_traceability,
    }
    try:
        checks[args.check](args.report)
    except (OSError, ValueError, KeyError, ET.ParseError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
