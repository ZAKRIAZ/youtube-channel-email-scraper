"""Command line: python -m youtube_email_scraper --channel @handle"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import textwrap
from typing import Any, Dict, IO, List, Optional, Sequence

from . import __version__
from .client import (
    ACTOR_ID,
    ACTOR_URL,
    DATASET_VIEWS,
    DEFAULT_MAX_CREATORS,
    DEFAULT_RUN_TIMEOUT_SECS,
    TERMINAL_STATUSES,
    TOKEN_ENV_VAR,
    ApifyError,
    CreatorLeadsClient,
    MissingTokenError,
    build_input,
)

EXIT_OK = 0
EXIT_API_ERROR = 1
EXIT_USAGE = 2
EXIT_RUN_NOT_SUCCEEDED = 3
EXIT_INTERRUPTED = 130

DESCRIPTION = (
    "YouTube channel email finder. Look up YouTube channels by @handle, URL or keyword and get "
    "one row per channel: the email the creator published (About text, recent video "
    "descriptions or linked website, MX-checked), subscribers, links, socials and a lead score. "
    f"This tool starts the Creator Leads Scraper actor ({ACTOR_ID}) on Apify with YOUR Apify "
    f"API token from the {TOKEN_ENV_VAR} environment variable; Apify bills the run to your "
    "account at the actor's per-row price."
)

EPILOG = f"""\
examples:
  python -m youtube_email_scraper --channel @LinusTechTips --max-creators 1
  python -m youtube_email_scraper -k "home barista" -k "espresso" -n 30 --only-with-email --format csv -o leads.csv
  python -m youtube_email_scraper --channels-file channels.txt -n 50 --view email_ready
  python -m youtube_email_scraper --channel @mkbhd --dry-run   (prints the input, no Apify call)

exit codes: 0 run succeeded (also with zero rows: read the status message),
  1 Apify API error, 2 bad arguments or no token,
  3 run ended FAILED/ABORTED/TIMED-OUT (rows it delivered are still written), 130 interrupted.

pricing: {ACTOR_URL}/pricing
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m youtube_email_scraper",
        description=textwrap.fill(DESCRIPTION, width=88, break_on_hyphens=False),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    target = parser.add_argument_group("what to look up (at least one)")
    target.add_argument("-c", "--channel", action="append", default=[], metavar="CHANNEL",
                        help="YouTube channel: @handle, channel URL, UC... id or a video link "
                             "(repeatable)")
    target.add_argument("--channels-file", metavar="FILE",
                        help="text file with one channel per line (lines starting with # are skipped)")
    target.add_argument("-k", "--keyword", action="append", default=[], metavar="KEYWORD",
                        help="YouTube search keyword; each finds about 30 channels (repeatable)")

    volume = parser.add_argument_group("volume and filters (filtered-out channels are not billed)")
    volume.add_argument("-n", "--max-creators", type=int, default=None, metavar="N",
                        help=f"channels to deliver and pay for, 1-300 (default {DEFAULT_MAX_CREATORS}); "
                             "the run stops here and never looks up the rest of a longer list")
    volume.add_argument("--per-keyword", type=int, default=None, metavar="N",
                        help="channels per keyword on the first search, 1-40 (actor default 20)")
    volume.add_argument("--only-with-email", action="store_true",
                        help="deliver only channels where an email was found")
    volume.add_argument("--only-verified-email", action="store_true",
                        help="deliver only channels whose email graded deliverable, risky or unknown "
                             "in the MX check")
    volume.add_argument("--min-subscribers", type=int, default=0, metavar="N",
                        help="minimum subscribers (YouTube rounds the count)")
    volume.add_argument("--max-subscribers", type=int, default=0, metavar="N",
                        help="maximum subscribers (0 = no cap)")
    volume.add_argument("--active-within-days", type=int, default=0, metavar="DAYS",
                        help="drop channels whose latest dated upload is older than DAYS (approximate; "
                             "channels that show no dated uploads are kept)")
    volume.add_argument("--only-new", action="store_true",
                        help="watch mode: skip channels that an earlier --only-new run of the same search "
                             "already delivered")
    volume.add_argument("--no-website-crawl", action="store_true",
                        help="do not visit the channel's linked website for emails (fewer emails)")
    volume.add_argument("--input", metavar="FILE",
                        help="JSON object with any other actor input fields, merged over the options above")

    run = parser.add_argument_group("run and output")
    run.add_argument("--timeout", type=int, default=DEFAULT_RUN_TIMEOUT_SECS, metavar="SECONDS",
                     help=f"run timeout in seconds (default {DEFAULT_RUN_TIMEOUT_SECS}; use 300 or more, "
                          "raise it for big keyword runs; 0 = the actor's own default, 3600)")
    run.add_argument("--max-charge-usd", type=float, default=None, metavar="USD",
                     help="ask Apify to cap what this run may charge, in US dollars")
    run.add_argument("--view", choices=DATASET_VIEWS, default=None,
                     help="download only the columns of one of the actor's views")
    run.add_argument("--format", choices=("json", "jsonl", "csv"), default="json",
                     help="output format (default json)")
    run.add_argument("-o", "--output", metavar="FILE", help="write rows to FILE instead of stdout")
    run.add_argument("--dry-run", action="store_true",
                     help="print the actor input that would be sent and exit (no Apify call, no cost)")
    run.add_argument("--actor", default=ACTOR_ID, metavar="ACTOR",
                     help=f"Apify actor to call (default {ACTOR_ID})")
    run.add_argument("-q", "--quiet", action="store_true", help="no progress messages on stderr")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _read_channels_file(path: str) -> List[str]:
    channels: List[str] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#"):
                channels.append(line)
    return channels


def _read_input_file(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a JSON object")
    return data


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value


def prefer_utf8(stream: IO[str]) -> None:
    """Switch a real text stream (stdout) to UTF-8 before rows are written to it.

    Rows carry emoji and accented text from channel names and bios, and on Windows (Python 3.14
    or older) a redirected stdout defaults to a legacy code page such as cp1252: an emoji would
    then crash the CLI after the run was billed, and accented text would not be valid UTF-8.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
    if reconfigure is not None and encoding != "utf8":
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):  # pragma: no cover - a stream that cannot switch keeps its own
            pass


def write_rows(rows: Sequence[Dict[str, Any]], fmt: str, stream: IO[str]) -> None:
    """Write rows as json, jsonl or csv (columns in first-seen order)."""
    if fmt == "json":
        json.dump(list(rows), stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    elif fmt == "jsonl":
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    elif fmt == "csv":
        columns: List[str] = []
        for row in rows:
            for key in row:
                if key not in columns:
                    columns.append(key)
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _csv_cell(row.get(key)) for key in columns})
    else:
        raise ValueError(f"unknown format {fmt!r}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    def say(message: str) -> None:
        if not args.quiet:
            print(message, file=sys.stderr, flush=True)

    channels = list(args.channel)
    try:
        if args.channels_file:
            channels += _read_channels_file(args.channels_file)
        extra = _read_input_file(args.input) if args.input else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    max_creators = args.max_creators if args.max_creators is not None else DEFAULT_MAX_CREATORS
    try:
        run_input = build_input(
            channels,
            args.keyword,
            max_creators=max_creators,
            channels_per_keyword=args.per_keyword,
            only_with_email=args.only_with_email,
            only_verified_email=args.only_verified_email,
            min_subscribers=args.min_subscribers,
            max_subscribers=args.max_subscribers,
            active_within_days=args.active_within_days,
            crawl_websites=not args.no_website_crawl,
            only_new=args.only_new,
            extra=extra,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.timeout < 0:
        parser.error("--timeout must be 0 or more")
    if 0 < args.timeout < 300:
        say(f"warning: --timeout {args.timeout} is short. The actor keeps up to 90 s of the run "
            "timeout for its final push, so little time is left to fetch channels; use 300 or more.")
    if args.max_charge_usd is not None and args.max_charge_usd <= 0:
        parser.error("--max-charge-usd must be more than 0")

    listed = len(run_input.get("channels") or [])
    if listed > run_input.get("maxCreators", DEFAULT_MAX_CREATORS):
        say(f"warning: {listed} channels listed but --max-creators is {run_input.get('maxCreators')}; "
            f"the run stops at {run_input.get('maxCreators')} and never looks up the rest. "
            f"Pass --max-creators {min(listed, 300)} to look them all up.")

    if args.dry_run:
        prefer_utf8(sys.stdout)
        json.dump(run_input, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return EXIT_OK

    try:
        client = CreatorLeadsClient(actor_id=args.actor)
    except MissingTokenError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    run_id = None
    try:
        run = client.start_run(run_input, timeout_secs=args.timeout or None,
                               max_total_charge_usd=args.max_charge_usd)
        run_id = run["id"]
        say(f"Started run {run_id}: https://console.apify.com/actors/runs/{run_id}")

        def on_status(current: Dict[str, Any]) -> None:
            say(f"  status: {current.get('status')}")

        if run.get("status") not in TERMINAL_STATUSES:
            run = client.wait_for_run(run_id, on_status=on_status)
        dataset_id = run.get("defaultDatasetId")
        rows = client.get_items(dataset_id, view=args.view) if dataset_id else []
    except KeyboardInterrupt:
        if run_id:
            print(f"\nInterrupted. Run {run_id} keeps going on Apify; abort it at "
                  f"https://console.apify.com/actors/runs/{run_id} if you do not want it.",
                  file=sys.stderr)
        return EXIT_INTERRUPTED
    except ApifyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_API_ERROR

    if args.output:
        newline = "" if args.format == "csv" else None
        with open(args.output, "w", encoding="utf-8", newline=newline) as handle:
            write_rows(rows, args.format, handle)
    else:
        prefer_utf8(sys.stdout)
        write_rows(rows, args.format, sys.stdout)
        sys.stdout.flush()

    status = run.get("status")
    with_email = sum(1 for row in rows if row.get("email"))
    where = f" to {args.output}" if args.output else ""
    say(f"Run {status}: {len(rows)} row(s){where}, {with_email} with an email.")
    if run.get("statusMessage"):
        say(f"Status message: {run['statusMessage']}")
    return EXIT_OK if status == "SUCCEEDED" else EXIT_RUN_NOT_SUCCEEDED


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
