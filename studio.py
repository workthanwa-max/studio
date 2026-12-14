#!/usr/bin/env python3
"""Compatibility entry point; command handling is in the presentation layer."""

from src.studio.interfaces.cli.controller import main


if __name__ == "__main__":
    raise SystemExit(main())
