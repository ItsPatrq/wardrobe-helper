"""Command line entry point: ``wardrobe serve`` and maintenance commands."""

import argparse
from pathlib import Path


def serve(args: argparse.Namespace) -> None:
    import logging

    import uvicorn

    # The app's own progress lines (offers found per piece, transcripts) next to uvicorn's.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s:     %(message)s")
    logging.getLogger("wardrobe").setLevel(logging.INFO)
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


def check_shops(args: argparse.Namespace) -> None:
    from wardrobe.config import get_settings
    from wardrobe.pricing import http_client
    from wardrobe.shops import check_link, shops_for

    settings = get_settings()
    failed = unverified = 0
    with http_client() as client:
        for shop in shops_for(settings.country, settings.shops_file):
            result = check_link(shop, args.query, client)
            failed += not result.ok
            unverified += result.ok and not result.verified
            mark = "BAD" if not result.ok else "OK " if result.verified else "???"
            print(f"{mark}  {shop.name:<18} {result.detail}  {result.url}")
    print(
        f"{failed} broken and {unverified} unverified search link(s) for {settings.country}"
        " (??? = the shop blocks automated checks; open those links in a browser)"
    )
    raise SystemExit(1 if failed else 0)


def shop_the_look(session, inspirations, ai, label: str) -> None:
    """Print each new inspiration, running the shop-the-look pipeline first when ``ai``."""
    from wardrobe.config import get_settings
    from wardrobe.look import look_total, process_one

    for inspiration in inspirations:
        outcome = "saved"
        if ai is not None:
            process_one(session, inspiration, ai, shop=get_settings().auto_shop)
            products = sum(len(piece.products) for piece in inspiration.pieces)
            outcome = f"{len(inspiration.pieces)} pieces, {products} products"
            if total := look_total(inspiration):
                outcome += f", whole look from {total.cheapest:.2f} {total.currency}"
            if inspiration.status_detail:
                outcome += f" ({inspiration.status_detail})"
        print(f"{label} as inspiration #{inspiration.id} — {outcome}")


def pipeline_ai(analyze: bool):
    """The AI client for ``--analyze`` (None, with a notice, when AI is not configured)."""
    from wardrobe.ai import NOT_CONFIGURED, get_ai

    ai = get_ai() if analyze else None
    if analyze and ai is None:
        print(f"{NOT_CONFIGURED} Importing without analysis.")
    return ai


def import_inspirations(args: argparse.Namespace) -> None:
    from wardrobe.db import session_scope
    from wardrobe.inspirations import add_inspiration
    from wardrobe.storage import save_file

    ai = pipeline_ai(args.analyze)
    with session_scope() as session:
        for path in args.paths:
            photo = save_file(path, "inspirations")
            inspiration = add_inspiration(session, photo, args.source)
            shop_the_look(session, [inspiration], ai, f"Added {path.name}")


def import_url(args: argparse.Namespace) -> None:
    from wardrobe.db import session_scope
    from wardrobe.url_import import URLImportError, import_from_url

    ai = pipeline_ai(args.analyze)
    with session_scope() as session:
        for url in args.urls:
            try:
                created = import_from_url(session, url, args.notes, args.every_photo)
            except URLImportError as exc:
                print(f"Skipped {url} — {exc}")
                continue
            shop_the_look(session, created, ai, f"Imported {url}")


def link_shared(args: argparse.Namespace) -> None:
    from wardrobe.ai import NOT_CONFIGURED, get_ai
    from wardrobe.db import session_scope
    from wardrobe.shared import link_shared_pieces

    ai = get_ai()
    if ai is None:
        raise SystemExit(NOT_CONFIGURED)
    with session_scope() as session:
        groups = link_shared_pieces(session, ai)
        for group in groups:
            base, *others = group
            looks = ", ".join(f"#{p.inspiration_id}" for p in others)
            print(f"{base.name} (look #{base.inspiration_id}) is shared with looks {looks}")
        print(f"{len(groups)} shared pieces")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wardrobe")
    sub = parser.add_subparsers(dest="command", required=True)
    shop_the_look_flag = argparse.ArgumentParser(add_help=False)
    shop_the_look_flag.add_argument(
        "--analyze", action="store_true", help="break down pieces and find them in shops with AI"
    )

    cmd = sub.add_parser("serve", help="run the web app")
    cmd.add_argument("--host", default="127.0.0.1")
    cmd.add_argument("--port", type=int, default=8000)
    cmd.add_argument("--reload", action="store_true")
    cmd.set_defaults(run=serve)

    cmd = sub.add_parser("refresh-prices", help="check prices of all tracked products")
    cmd.set_defaults(run=refresh_prices)

    cmd = sub.add_parser(
        "import-inspirations",
        help="add inspiration photos from files",
        parents=[shop_the_look_flag],
    )
    cmd.add_argument("paths", nargs="+", type=Path)
    cmd.add_argument("--source", default="", help="where the photos come from")
    cmd.set_defaults(run=import_inspirations)

    cmd = sub.add_parser(
        "import-url",
        help="add inspirations from Instagram posts or pages",
        parents=[shop_the_look_flag],
    )
    cmd.add_argument("urls", nargs="+")
    cmd.add_argument("--notes", default="", help="notes instead of the post's caption")
    cmd.add_argument("--every-photo", action="store_true", help="import all carousel photos")
    cmd.set_defaults(run=import_url)

    cmd = sub.add_parser("check-shops", help="verify every shop's search link really searches")
    cmd.add_argument("--query", default="stussy", help="test search phrase")
    cmd.set_defaults(run=check_shops)

    cmd = sub.add_parser(
        "link-shared-pieces", help="find the same piece in several looks and search it once"
    )
    cmd.set_defaults(run=link_shared)

    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
