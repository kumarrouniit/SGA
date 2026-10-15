"""Guava Trees Agentic SEO System."""

import uvicorn


def main() -> None:
    uvicorn.run("sga.main:app", host="127.0.0.1", port=8000)
