"""Command line entry point: ``wardrobe serve`` and maintenance commands."""

import argparse
from pathlib import Path


def serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run(
        "wardrobe.main:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


def refresh_prices(_: argparse.Namespace) -> None:
    from wardrobe.db import session_scope
    from wardrobe.pricing import refresh_all

    with session_scope() as session:
        for p in refresh_all(session):
            print(f"Price drop: {p.title} — {p.price} {p.currency} ({p.url})")


def import_inspirations(args: argparse.Namespace) -> None:
    from wardrobe.db import session_scope
    from wardrobe.inspirations import add_inspiration
    from wardrobe.storage import load_image, store_image

    with session_scope() as session:
        for path in args.paths:
            photo = store_image(load_image(path), "inspirations")
            inspiration, error = add_inspiration(session, photo, args.source, analyse=args.analyze)
            outcome = f"analysis failed: {error}" if error else f"{len(inspiration.pieces)} pieces"
            print(f"Added {path.name} as inspiration #{inspiration.id} — {outcome}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wardrobe")
    sub = parser.add_subparsers(dest="command", required=True)

    cmd = sub.add_parser("serve", help="run the web app")
    cmd.add_argument("--host", default="127.0.0.1")
    cmd.add_argument("--port", type=int, default=8000)
    cmd.add_argument("--reload", action="store_true")
    cmd.set_defaults(run=serve)

    cmd = sub.add_parser("refresh-prices", help="check prices of all tracked products")
    cmd.set_defaults(run=refresh_prices)

    cmd = sub.add_parser("import-inspirations", help="add inspiration photos from files")
    cmd.add_argument("paths", nargs="+", type=Path)
    cmd.add_argument("--source", default="", help="where the photos come from")
    cmd.add_argument("--analyze", action="store_true", help="break down pieces with AI")
    cmd.set_defaults(run=import_inspirations)

    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
