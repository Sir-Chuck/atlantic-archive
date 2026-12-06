"""Command line: python -m archiver {poll,verify-feeds,build}."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .config import Paths
from .feeds import verify_feeds
from .http import Fetcher
from .poll import run_poll
from .render import build_site
from .store import Store


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="archiver", description=__doc__)
    ap.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: current)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("poll", help="fetch feeds and sitemaps, store new articles, rebuild the site")
    p.add_argument("--force", action="store_true", help="ignore the once-an-hour guard")
    sub.add_parser("verify-feeds", help="probe candidate feeds and rewrite feeds.json")
    sub.add_parser("build", help="rebuild site/ from data/ without fetching")
    args = ap.parse_args(argv)
    paths = Paths(args.root.resolve())

    if args.cmd == "verify-feeds":
        verify_feeds(Fetcher(), paths.feeds_json)
        return 0

    if args.cmd == "poll":
        report = run_poll(paths, force=args.force)
        if report.skipped_reason:
            print(f"Skipped: {report.skipped_reason}")
            return 0
        print(report.table())
        print()
        print(report.summary_line())
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(report.markdown())
        if report.weeks_written:
            print(f"Weeks updated: {', '.join(report.weeks_written)}")

    n = build_site(Store(paths.weeks_dir).by_week(), paths.site_dir)
    print(f"Site: {n} file(s) written to {paths.site_dir}")

    if args.cmd == "poll" and report.sources and len(report.failed) == len(report.sources):
        print("Every source failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
