"""Command line entry point: ``wardrobe serve`` and maintenance commands."""

import argparse
import sys
from pathlib import Path

LAUNCHD_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.wardrobe-helper.refresh-prices</string>
  <key>ProgramArguments</key>
  <array><string>{executable}</string><string>refresh-prices</string></array>
  <key>WorkingDirectory</key><string>{workdir}</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>{workdir}/data/refresh-prices.log</string>
  <key>StandardErrorPath</key><string>{workdir}/data/refresh-prices.log</string>
</dict>
</plist>
"""  # noqa: E501


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wardrobe")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")

    sub.add_parser("refresh-prices", help="check prices of all tracked products")

    importer = sub.add_parser("import-inspirations", help="add inspiration photos from files")
    importer.add_argument("paths", nargs="+", type=Path)
    importer.add_argument("--source", default="", help="where the photos come from")
    importer.add_argument("--analyze", action="store_true", help="break down pieces with AI")

    plist = sub.add_parser("launchd-plist", help="print a macOS job running refresh-prices daily")
    plist.add_argument("--hour", type=int, default=9)

    args = parser.parse_args(argv)
    if args.command == "serve":
        import uvicorn

        uvicorn.run(
            "wardrobe.main:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            reload=args.reload,
        )
    elif args.command == "refresh-prices":
        refresh_prices()
    elif args.command == "import-inspirations":
        import_inspirations(args.paths, args.source, args.analyze)
    elif args.command == "launchd-plist":
        executable = Path(sys.argv[0]).resolve()
        print(LAUNCHD_PLIST.format(executable=executable, workdir=Path.cwd(), hour=args.hour))


def refresh_prices() -> None:
    from sqlmodel import Session

    from wardrobe.db import get_engine, init_db
    from wardrobe.pricing import refresh_all

    init_db()
    with Session(get_engine()) as session:
        for product in refresh_all(session):
            print(
                f"Price drop: {product.title} — {product.price} {product.currency} ({product.url})"
            )


def import_inspirations(paths: list[Path], source: str, analyze: bool) -> None:
    from sqlmodel import Session

    from wardrobe.ai import run_ai
    from wardrobe.db import get_engine, init_db
    from wardrobe.inspirations import analyze as analyze_look
    from wardrobe.models import Inspiration
    from wardrobe.storage import load_image, store_image

    init_db()
    with Session(get_engine()) as session:
        for path in paths:
            photo = store_image(load_image(path), "inspirations")
            inspiration = Inspiration(photo=photo, source=source)
            session.add(inspiration)
            session.commit()
            message = f"Added {path.name} as inspiration #{inspiration.id}"
            if analyze:
                _, error = run_ai(lambda ai, insp=inspiration: analyze_look(session, insp, ai))
                pieces = f"{len(inspiration.pieces)} pieces"
                message += f" — analysis failed: {error}" if error else f" — {pieces}"
            print(message)


if __name__ == "__main__":
    main()
