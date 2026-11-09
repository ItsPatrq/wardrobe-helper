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
    _, header, body = path.read_text().split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
    labels = [label.strip() for label in fields.get("labels", "").split(",") if label.strip()]
    return Ticket(path, fields["title"].strip(), labels, body.strip() + "\n")


def gh(*args: str, repo: str | None) -> str:
    command = ["gh", *args, *(["--repo", repo] if repo else [])]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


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

    existing_labels = {
        label["name"]
        for label in json.loads(gh("label", "list", "--limit", "500", "--json", "name",
                                   repo=args.repo))
    }  # fmt: skip
    for label in sorted({label for t in tickets for label in t.labels} - existing_labels):
        colour = LABEL_COLOURS.get(label.split(":")[0], "ededed")
        gh("label", "create", label, "--color", colour, repo=args.repo)
        print(f"Created label {label}")

    existing_titles = {
        issue["title"]
        for issue in json.loads(gh("issue", "list", "--state", "all", "--limit", "1000",
                                   "--json", "title", repo=args.repo))
    }  # fmt: skip
    for ticket in tickets:
        if ticket.title in existing_titles:
            print(f"Skipped (exists): {ticket.title}")
            continue
        url = gh("issue", "create", "--title", ticket.title, "--body", ticket.body,
                 *[arg for label in ticket.labels for arg in ("--label", label)],
                 repo=args.repo)  # fmt: skip
        print(f"Created {url.strip()}")


if __name__ == "__main__":
    main()
