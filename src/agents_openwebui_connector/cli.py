"""argparse front end: migrate and serve."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from agents_openwebui_connector import __version__
from agents_openwebui_connector.settings import Settings, SettingsError, load_settings

EXIT_CONFIG = 78


def _configured(func: Callable[[Settings], int | None]) -> Callable[[argparse.Namespace], int]:
    """Wrap a command that needs settings: a bad configuration prints each problem, exits 78."""

    def run(_: argparse.Namespace) -> int:
        try:
            settings = load_settings()
        except SettingsError as exc:
            for name, problem in exc.problems.items():
                print(f"{name}: {problem}", file=sys.stderr)
            return EXIT_CONFIG
        return int(func(settings) or 0)

    return run


def _migrate(settings: Settings) -> int:
    from agents_common.db.migrate import run_migrations

    for name in run_migrations(
        settings.database_url.get_secret_value(), "agents_openwebui_connector"
    ):
        print(name)
    return 0


def _serve(settings: Settings) -> int:
    from agents_openwebui_connector import runtime

    return runtime.main(settings)


COMMANDS = {
    "migrate": (_migrate, "apply the schema migrations and exit"),
    "serve": (_serve, "serve the web, service, app and artifacts listeners"),
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openwebui-connector")
    parser.add_argument("--version", action="version", version=f"openwebui-connector {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for name, (func, help_text) in COMMANDS.items():
        sub.add_parser(name, help=help_text).set_defaults(func=_configured(func))
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        raise SystemExit(2)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
