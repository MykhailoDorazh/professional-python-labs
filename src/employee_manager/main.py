"""Command line entry point: ``employee-manager [serve|migrate|version]``."""

from __future__ import annotations

import argparse
import logging

import uvicorn

from employee_manager import __version__
from employee_manager.config import get_settings
from employee_manager.logging_config import configure_logging

log = logging.getLogger("employee_manager")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="employee-manager", description="Employee management REST API"
    )
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the API server (default)")
    serve.add_argument("--migrate", action="store_true", help="apply migrations first")
    sub.add_parser("migrate", help="apply database migrations (alembic upgrade head)")
    sub.add_parser("version", help="print version")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)
    if args.command == "version":
        print(f"employee-manager {__version__}")
        return
    if args.command == "migrate" or getattr(args, "migrate", False):
        from employee_manager.migrate import upgrade

        log.info("Applying migrations to %s", settings.database_url.split("://")[0])
        upgrade(settings.database_url)
        if args.command == "migrate":
            return
    log.info("Starting %s %s (env=%s)", settings.app_name, __version__, settings.app_env)
    uvicorn.run(
        "employee_manager.api:app",
        host=settings.host,
        port=settings.port,
        log_config=None,
        proxy_headers=True,
    )


if __name__ == "__main__":
    main()
