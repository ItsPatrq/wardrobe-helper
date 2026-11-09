import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("create_issues", ROOT / "scripts/create_issues.py")
create_issues = importlib.util.module_from_spec(spec)
spec.loader.exec_module(create_issues)


def test_every_ticket_parses_and_is_indexed():
    roadmap = (ROOT / "docs/ROADMAP.md").read_text()
    tickets = [create_issues.parse_ticket(p) for p in sorted(create_issues.ISSUES_DIR.glob("*.md"))]
    assert tickets
    titles = [t.title for t in tickets]
    assert len(titles) == len(set(titles))
    for ticket in tickets:
        assert "## Acceptance criteria" in ticket.body
        assert any(label.startswith("priority: ") for label in ticket.labels)
        assert any(label.startswith("roadmap: ") for label in ticket.labels)
        row = next(line for line in roadmap.splitlines() if f"(issues/{ticket.path.name})" in line)
        area, priority = (cell.strip() for cell in row.strip("|").split("|")[1:])
        assert f"priority: {priority}" in ticket.labels
        assert all(f"area: {a}" in ticket.labels for a in area.split(", ") if a != "—")


def test_bad_header_names_the_file(tmp_path):
    bad = tmp_path / "999-bad.md"
    bad.write_text("no header here")
    try:
        create_issues.parse_ticket(bad)
    except ValueError as exc:
        assert "999-bad.md" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_dry_run_lists_tickets(capsys):
    create_issues.main(["--dry-run"])
    out = capsys.readouterr().out
    assert "tickets" in out and "001-" in out
