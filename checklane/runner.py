import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

from .checks import grade
from .providers import ProviderError, predict


def connect(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs(name TEXT PRIMARY KEY, config TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS attempts(
      seq INTEGER PRIMARY KEY, run TEXT, case_id TEXT, result TEXT, created TEXT);
    CREATE INDEX IF NOT EXISTS by_run ON attempts(run,case_id,seq);
    """)
    return db


def now():
    return datetime.now(UTC).isoformat()


def snapshot(db, name):
    header = db.execute(
        "SELECT config,created FROM runs WHERE name=?", (name,)
    ).fetchone()
    if not header:
        raise ValueError("Unknown run " + name)
    config = json.loads(header[0])
    latest = {}
    for key, raw in db.execute(
        "SELECT case_id,result FROM attempts WHERE run=? ORDER BY seq", (name,)
    ):
        row = json.loads(raw)
        row["attempts"] = latest.get(key, {}).get("attempts", 0) + 1
        latest[key] = row
    return {
        "run": name,
        "config": config,
        "created": header[1],
        "rows": dict(sorted(latest.items())),
    }


def evaluate(case, endpoint, model):
    start = time.perf_counter()
    row = {
        "question": case["question"],
        "target": case["target"],
        "day": case["day"],
        "product": case["product"],
        "errors": [],
    }
    try:
        output = predict(case, endpoint, model)
        row.update(output=output, errors=grade(case, output))
        row["status"] = "fail" if row["errors"] else "pass"
    except ProviderError as error:
        row.update(status="provider_error", reason=str(error))
    row["ms"] = round((time.perf_counter() - start) * 1000, 2)
    return row


def run(db, args, cases, digest):
    config = {
        "dataset": digest,
        "count": len(cases),
        "endpoint": args.url,
        "model": args.model,
        "revision": args.revision,
        "grader": 1,
        "split": cases[0]["split"],
    }
    db.execute(
        "INSERT OR IGNORE INTO runs VALUES(?,?,?)",
        (args.name, json.dumps(config), now()),
    )
    db.commit()
    saved = snapshot(db, args.name)
    if saved["config"] != config:
        raise ValueError(
            "Run name already used with different inputs. Choose a new name."
        )
    pending = [
        c
        for c in cases
        if saved["rows"].get(c["id"], {}).get("status") in (None, "provider_error")
    ]
    batch = pending[: args.limit]
    print(
        f"{args.name}: {len(cases) - len(pending)} already graded, "
        f"{len(batch)} queued, {sum(c['id'] in saved['rows'] for c in batch)} retries",
        flush=True,
    )
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(evaluate, c, args.url, args.model): c["id"] for c in batch}
        for index, future in enumerate(as_completed(tasks), 1):
            row = future.result()
            db.execute(
                "INSERT INTO attempts(run,case_id,result,created) VALUES(?,?,?,?)",
                (args.name, tasks[future], json.dumps(row), now()),
            )
            db.commit()
            detail = row.get("reason") or ",".join(row["errors"])
            print(
                f"[{index}/{len(batch)}]",
                tasks[future],
                row["status"],
                detail,
                row["ms"],
                "ms",
                flush=True,
            )
    return snapshot(db, args.name)


def summarize(run):
    rows = list(run["rows"].values())
    stats = {
        s: sum(r["status"] == s for r in rows)
        for s in ("pass", "fail", "provider_error")
    }
    stats["missing"] = run["config"]["count"] - len(rows)
    stats["policy"] = sum("policy" in r["errors"] for r in rows)
    stats["blocked"] = bool(
        stats["fail"] or stats["provider_error"] or stats["missing"]
    )
    return stats


def compare(base, candidate):
    a, b = base["rows"], candidate["rows"]
    if (
        base["config"]["dataset"] != candidate["config"]["dataset"]
        or base["config"]["grader"] != candidate["config"]["grader"]
        or set(a) != set(b)
        or summarize(base)["missing"]
        or summarize(candidate)["missing"]
    ):
        raise ValueError("Pairing requires complete, matching datasets and graders")
    pairs = {}
    for k in a:
        x, y = a[k]["status"], b[k]["status"]
        change = (
            "unscored"
            if "provider_error" in (x, y)
            else "unchanged"
            if x == y
            else "fixed"
            if y == "pass"
            else "regressed"
        )
        pairs[k] = {
            "change": change,
            "before": a[k]["errors"],
            "after": b[k]["errors"],
            "baseline_status": x,
        }
    return {
        "baseline": base["run"],
        "pairs": pairs,
        "totals": {
            s: sum(p["change"] == s for p in pairs.values())
            for s in ("fixed", "regressed", "unchanged", "unscored")
        },
    }
