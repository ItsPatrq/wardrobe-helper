"""Post the tickets in docs/issues/ as GitHub issues using the `gh` CLI.

Usage: python scripts/create_issues.py [--dry-run] [--repo OWNER/NAME]
"""

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

ISSUES_DIR = Path(__file__).resolve().parent.parent / "docs" / "issues"
LABEL_COLOURS = {
    "roadmap": "5319e7",
    "type": "1d76db",
    "area": "0e8a16",
    "priority": "d93f0b",
}


@dataclass
class Ticket:
    path: Path
    title: str
    labels: list[str]
    body: str


def parse_ticket(path: Path) -> Ticket:
    """Read a ticket file: a ``---`` header with ``title`` and ``labels``, then the body."""
    try:
        _, header, body = path.read_text().split("---\n", 2)
        fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
        title = fields["title"].strip()
    except (ValueError, KeyError) as exc:
        raise ValueError(f"{path.name}: expected a '---' header with 'title: ...'") from exc
    labels = [label.strip() for label in fields.get("labels", "").split(",") if label.strip()]
    return Ticket(path, title, labels, body.strip() + "\n")


def gh(*args: str, repo: str | None, stdin: str | None = None) -> str:
    command = ["gh", *args, *(["--repo", repo] if repo else [])]
    result = subprocess.run(command, input=stdin, check=True, capture_output=True, text=True)
    return result.stdout


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print what would be created")
    parser.add_argument("--repo", help="target repository (default: current directory's)")
    args = parser.parse_args(argv)

    tickets = [parse_ticket(p) for p in sorted(ISSUES_DIR.glob("*.md"))]
    if args.dry_run:
        for ticket in tickets:
            print(f"{ticket.path.name}: {ticket.title}  [{', '.join(ticket.labels)}]")
        print(f"{len(tickets)} tickets")
        return

    for label in sorted({label for t in tickets for label in t.labels}):
        colour = LABEL_COLOURS.get(label.split(":")[0], "ededed")
        gh("label", "create", label, "--color", colour, "--force", repo=args.repo)

    listed = gh("issue", "list", "--state", "all", "--limit", "1000", "--json", "title",
                repo=args.repo)  # fmt: skip
    existing = {issue["title"] for issue in json.loads(listed)}
    for ticket in tickets:
        if ticket.title in existing:
            print(f"Skipped (exists): {ticket.title}")
            continue
        labels = [arg for label in ticket.labels for arg in ("--label", label)]
        url = gh("issue", "create", "--title", ticket.title, "--body-file", "-", *labels,
                 repo=args.repo, stdin=ticket.body)  # fmt: skip
        print(f"Created {url.strip()}")


if __name__ == "__main__":
    main()
