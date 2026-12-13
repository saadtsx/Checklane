"""Run the CLI against TraceDesk and leave a trace of the release decision."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--desk", default="../TraceDesk/docs")
    parser.add_argument("--out", type=Path, default=Path(".checklane/rehearsal"))
    args = parser.parse_args()
    store = args.out.resolve()
    if (store / "runs.sqlite").exists():
        parser.error("Use a fresh --out directory to keep the earlier evidence.")
    store.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "checklane.cli", "--store", str(store)]

    def cli(*parts):
        subprocess.run([*command, *parts], check=True)

    with subprocess.Popen(
        ["node", "examples/server.mjs", args.desk, "0"],
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            url = server.stdout.readline().strip()
            if not url.startswith("http://127.0.0.1:"):
                raise RuntimeError("TraceDesk adapter failed to start")

            def run(name, split, route, *options):
                cli(
                    "run",
                    name,
                    f"data/v1/{split}.jsonl",
                    "--revision",
                    "ccc427c-v1",
                    "--url",
                    f"{url}/{route}",
                    *options,
                )

            run("base", "dev", "base", "--limit", "15")
            run("base", "dev", "base")
            run("trial", "dev", "candidate")
            cli("compare", "base", "trial")
            run("outage", "dev", "fault")
            cli("compare", "base", "outage")
            run("reference", "holdout", "base")
            run("candidate", "holdout", "candidate")
            cli("compare", "reference", "candidate")
        finally:
            server.terminate()

    with (store / "summary.md").open("w", encoding="utf8") as summary:
        print("## TraceDesk release check\n", file=summary)
        for name in ("trial", "outage", "candidate"):
            doc = json.loads((store / f"{name}-comparison/report.json").read_bytes())
            stats = doc["summary"]
            changes = doc["comparison"]["totals"]
            print(
                f"- **{name}** — {stats['pass']} passed, {stats['fail']} failed, "
                f"{stats['provider_error']} provider errors, {stats['policy']} policy violations. "
                f"{changes['fixed']} fixed, {changes['regressed']} regressed, "
                f"{changes['unscored']} unscored.",
                file=summary,
            )
        print(
            "\n**Candidate decision**",
            "Blocked" if stats["blocked"] else "Passed",
            ", ".join(stats["reasons"]),
            file=summary,
        )


if __name__ == "__main__":
    main()
