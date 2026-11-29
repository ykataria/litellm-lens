"""Command line: ``litellm-lens serve | export | verify``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from litellm_lens import __version__


def _serve(args: argparse.Namespace) -> int:
    from litellm_lens.config import ConfigError
    from litellm_lens.server import run

    try:
        run(args.transport, args.host, args.port)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _export(args: argparse.Namespace) -> int:
    from litellm_lens import export
    from litellm_lens.config import ConfigError, load_settings
    from litellm_lens.db import DatabaseError

    try:
        settings = load_settings()
        if args.sample:
            from litellm_lens.sample import build_sample

            data = build_sample(settings)
        else:
            data = export.build_data(settings)
    except (ConfigError, DatabaseError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    out = args.out or (None if args.site else "out/dashboard.html")
    if out:
        path = export.write_file(Path(out), data, fragment=args.fragment)
        print(f"wrote {path}")
    if args.site:
        index, data_path = export.write_site(Path(args.site), data, fragment=args.fragment)
        print(f"wrote {index} and {data_path}")
    if args.json:
        export.write_json(Path(args.json), data)
        print(f"wrote {args.json}")
    return 0


def _verify(args: argparse.Namespace) -> int:
    from litellm_lens.verify import run

    return run()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="litellm-lens", description="Read-only MCP server and dashboard for LiteLLM proxy spend."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="run the MCP server")
    s.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="stdio for local clients such as Claude Code (default); http for a server",
    )
    s.add_argument("--host", default="127.0.0.1", help="HTTP bind address (default 127.0.0.1)")
    s.add_argument("--port", type=int, default=8000, help="HTTP port (default 8000)")
    s.set_defaults(func=_serve)

    e = sub.add_parser("export", help="build the dashboard from the database (or from sample data)")
    e.add_argument(
        "--out",
        metavar="FILE",
        help="one self-contained HTML file (default out/dashboard.html when --site is not given)",
    )
    e.add_argument(
        "--site", metavar="DIR", help="a folder with index.html and data.json, for hosting; combines with --out"
    )
    e.add_argument("--json", metavar="PATH", help="also write the data on its own")
    e.add_argument("--sample", action="store_true", help="use invented sample data; no database needed")
    e.add_argument(
        "--fragment",
        action="store_true",
        help="write the page without <html>/<head>/<body>, as a claude.ai artifact expects",
    )
    e.set_defaults(func=_export)

    v = sub.add_parser("verify", help="start the MCP server and check every tool against the database")
    v.set_defaults(func=_verify)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    sys.exit(args.func(args))
