"""Command-line entry point for Data Monster."""

from __future__ import annotations

import argparse

from data_monster import __version__


def main() -> None:
    parser = argparse.ArgumentParser(prog="datamonster")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    args = parser.parse_args()

    if args.version:
        print(__version__)
        return

    parser.print_help()


if __name__ == "__main__":
    main()
