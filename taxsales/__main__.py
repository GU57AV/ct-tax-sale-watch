"""Command line:  python -m taxsales <command>

  run           daily scan (what the GitHub Action runs)
  test-notify   send one test push to your ntfy topic
  new-topic     print a random, hard-to-guess ntfy topic name
"""
from __future__ import annotations

import argparse
import logging
import secrets
import sys

from .notify import Notifier
from .pipeline import Run
from .util import ROOT, Http, load_config


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="taxsales")
    ap.add_argument("command", choices=["run", "test-notify", "new-topic"])
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of sending them")
    ap.add_argument("--no-enrich", action="store_true", help="skip due-diligence lookups")
    ap.add_argument("--config", default=None)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.command == "new-topic":
        print("ctsales-" + secrets.token_urlsafe(24).replace("_", "").replace("-", "")[:28])
        return 0

    cfg = load_config(args.config)
    ncfg = cfg.get("notify", {})
    notifier = Notifier(dry_run=args.dry_run, topic=ncfg.get("topic"), server=ncfg.get("server"))
    if args.command == "test-notify":
        if notifier.dry_run and not args.dry_run:
            print("No ntfy topic: set notify.topic in config.yaml or NTFY_TOPIC.", file=sys.stderr)
            return 1
        notifier.send("Tax sale watch: test", "If you can read this, alerts are working.", 3, ["white_check_mark"])
        print("sent")
        return 0

    summary = Run(cfg, Http(), notifier, ROOT, enrich=not args.no_enrich).run()
    print({k: len(v) for k, v in summary.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
