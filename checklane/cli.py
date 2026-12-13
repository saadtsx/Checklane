import argparse
import re
from pathlib import Path
from urllib.parse import urlsplit

from .checks import load
from .report import write
from .runner import compare, connect, run, snapshot


def main():
    parser = argparse.ArgumentParser(prog="checklane")
    parser.add_argument("--store", type=Path, default=Path(".checklane"))
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ["run", "report", "compare", "gate"]:
        p = commands.add_parser(command)
        if command == "compare":
            p.add_argument("baseline")
        if command == "gate":
            p.add_argument(
                "--baseline", help="Require a fully scored paired comparison"
            )
        p.add_argument("name")
        p.add_argument("--out", type=Path)
        if command == "run":
            p.add_argument("dataset")
            p.add_argument("--url", required=True)
            p.add_argument(
                "--model", help="Use a chat completions endpoint with this model ID"
            )
            p.add_argument(
                "--revision",
                required=True,
                help="Version of the application under test",
            )
            p.add_argument("--workers", type=int, default=4)
            p.add_argument("--limit", type=int)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.name):
        parser.error("Invalid run name")
    args.store.mkdir(exist_ok=True, parents=True)
    db = connect(args.store / "runs.sqlite")
    try:
        paired = None
        if args.command == "run":
            url = urlsplit(args.url)
            if (
                url.scheme not in ("http", "https")
                or not url.hostname
                or url.username
                or url.query
                or url.fragment
            ):
                parser.error(
                    "Provide a plain HTTP endpoint without credentials or query parameters"
                )
            if not 1 <= args.workers <= 32 or (
                args.limit is not None and args.limit < 1
            ):
                parser.error("Expected 1-32 workers and a positive limit")
            result = run(db, args, *load(args.dataset))
        else:
            result = snapshot(db, args.name)
            if getattr(args, "baseline", None):
                paired = compare(snapshot(db, args.baseline), result)
        out = args.out or args.store / (args.name + ("-comparison" if paired else ""))
        blocked = write(result, out, paired)
        return blocked if args.command == "gate" else 0
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
