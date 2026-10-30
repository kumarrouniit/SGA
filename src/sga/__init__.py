"""Guava Trees Agentic SEO System."""

import sys

import uvicorn


def main() -> None:
    arguments = sys.argv[1:]
    if arguments and arguments[0] == "auth":
        from sga.auth.cli import main as auth_main

        auth_main(arguments[1:])
        return
    if arguments:
        raise SystemExit("Usage: sga [auth <command>]")
    uvicorn.run("sga.main:app", host="127.0.0.1", port=8000)
