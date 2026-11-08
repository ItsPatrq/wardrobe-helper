"""Command line entry point: ``wardrobe serve`` and maintenance commands."""

import argparse


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wardrobe")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")

    sub.add_parser("refresh-prices", help="check prices of all tracked products")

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


if __name__ == "__main__":
    main()
