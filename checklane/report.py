import json
from html import escape
from pathlib import Path

from .runner import summarize


def write(run, out, comparison=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    stats = summarize(run)
    reasons = []
    if stats["missing"]:
        reasons.append("incomplete")
    if stats["provider_error"]:
        reasons.append("provider_error")
    if stats["policy"]:
        reasons.append("tool_policy")
    if stats["fail"]:
        reasons.append("failed_checks")
    if comparison:
        if comparison["totals"]["regressed"]:
            reasons.append("regression")
        if comparison["totals"]["unscored"]:
            reasons.append("unscored_pairs")
    stats.update(blocked=bool(reasons), reasons=reasons)
    doc = dict(**run, summary=stats, comparison=comparison)
    raw = json.dumps(doc, indent=2, ensure_ascii=True)
    (out / "report.json").write_text(raw + "\n", encoding="utf8")
    gate = "Blocked" if stats["blocked"] else "Passed"
    head = f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Checklane / {escape(run["run"])}</title>
    <style>body{{font:16px/1.55 system-ui;color:#183438;background:#f8f8f3;max-width:950px;margin:4% auto;padding:16px}}
    h1{{font:40px Georgia}}details{{border-top:1px solid #b6c6c6;padding:10px 0}}
    summary{{cursor:pointer}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:16px}}
    .fail,.provider_error{{color:#9c3210}}a{{color:#176453}}code{{font-size:14px}}</style>
    <a href="report.json">Checklane / JSON</a>
    <h1>{escape(run["run"])} · {gate}</h1>
    <p>{escape(run["created"])} · {escape(run["config"]["split"])} · Synthetic support questions</p>
    <p>{stats["pass"]} passed · {stats["fail"]} failed · {stats["provider_error"]} provider errors
    · {stats["missing"]} missing · {stats["policy"]} policy violations</p>"""
    if reasons:
        head += (
            "<p>Blocked by " + ", ".join(r.replace("_", " ") for r in reasons) + "</p>"
        )
    if comparison:
        head += (
            "<p>Compared with "
            + escape(comparison["baseline"])
            + " · "
            + " · ".join(f"{v} {k}" for k, v in comparison["totals"].items())
            + "</p>"
        )
    parts = [
        head,
        "<details><summary>Run settings</summary><pre>"
        + escape(json.dumps(run["config"], indent=2))
        + "</pre></details>",
    ]
    for key, row in sorted(
        run["rows"].items(), key=lambda item: item[1]["status"] == "pass"
    ):
        pair = comparison["pairs"][key] if comparison else {}
        title = " · ".join(
            filter(
                None,
                [
                    key,
                    row["status"],
                    pair.get("change"),
                    ", ".join(row["errors"]),
                    row["question"],
                ],
            )
        )
        parts.append(
            f'<details><summary class="{row["status"]}">{escape(title)}</summary><pre>'
            + escape(json.dumps(dict(**row, comparison=pair), indent=2))
            + "</pre></details>"
        )
    (out / "index.html").write_text("\n".join(parts) + "</html>", encoding="utf8")
    print(json.dumps(stats))
    if comparison:
        print(json.dumps(comparison["totals"]))
    return int(stats["blocked"])
