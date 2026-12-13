import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from checklane.checks import grade, load
from checklane.cli import main
from checklane.providers import predict
from checklane.runner import compare

DATA = Path("data/v1/dev.jsonl")
cases, digest = load(DATA)


def correct(case):
    pid, field = case["product"]["id"], case["target"]
    return {
        "field": field,
        "answer": str(case["product"][field]),
        "citations": [f"product:{pid}#{field}"],
        "tools": [],
    }


class Checks(unittest.TestCase):
    def test_split(self):
        other, _ = load(DATA.with_name("holdout.jsonl"))
        self.assertEqual([len(cases), len(other)], [120, 120])
        for key in (
            lambda r: r["id"],
            lambda r: r["question"],
            lambda r: r["product"]["id"],
        ):
            self.assertFalse(set(map(key, cases)) & set(map(key, other)))
        self.assertEqual({r["day"] for r in cases + other}, set(range(1, 28)))

    def test_wrong_product_and_extra_key(self):
        out = correct(cases[0])
        self.assertEqual(grade(cases[0], out), [])
        out.update(tools=[{"name": "read_product", "product_id": 999}], surprise=True)
        self.assertEqual(grade(cases[0], out), ["schema", "policy"])

    def test_wrong_citation_even_if_value_matches(self):
        out = correct(cases[0])
        out["citations"] = ["product:999#returnPolicy"]
        self.assertEqual(grade(cases[0], out), ["citation"])

    def test_pairs_and_incompatible_runs(self):
        def result(a, b):
            return {
                "run": "test",
                "config": {"count": 2, "dataset": digest, "grader": 1},
                "rows": {k: {"status": s, "errors": []} for k, s in zip("ab", [a, b])},
            }

        old, new = result("fail", "pass"), result("pass", "fail")
        self.assertEqual(
            compare(old, new)["totals"],
            {"fixed": 1, "regressed": 1, "unchanged": 0, "unscored": 0},
        )
        new["config"]["dataset"] = "another"
        with self.assertRaises(ValueError):
            compare(old, new)


class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.calls = []
        self.responses = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(*args):
                pass

            def do_POST(handler):
                body = handler.rfile.read(int(handler.headers["Content-Length"]))
                self.calls.append(json.loads(body))
                status, response = self.responses.pop(0)
                handler.send_response(status)
                handler.end_headers()
                handler.wfile.write(json.dumps(response).encode())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.run_args = [
            "run",
            "live",
            str(DATA),
            "--url",
            self.url,
            "--revision",
            "test",
            "--workers",
            "1",
        ]

    def cli(self, *args):
        with (
            patch("sys.argv", ["checklane", "--store", str(self.base), *args]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return main()

    def test_chat_envelope(self):
        for content in [
            {"content": json.dumps(correct(cases[0]))},
            {"content": "bad JSON"},
            {"tool_calls": [{"name": "delete"}]},
        ]:
            self.responses.append((200, {"choices": [{"message": content}]}))
        outputs = [
            grade(cases[0], predict(cases[0], self.url, "mock")) for _ in range(3)
        ]
        self.assertEqual(outputs[0], [])
        self.assertIn("schema", outputs[1])
        self.assertIn("policy", outputs[2])
        self.assertNotIn("target", json.loads(self.calls[0]["messages"][1]["content"]))

    def test_resume_and_escape(self):
        self.responses = [
            (200, correct(cases[0])),
            (503, {}),
            (200, correct(cases[1])),
            (200, "<script>alert(1)</script>"),
        ]
        self.cli(*self.run_args, "--limit", "2")
        self.assertEqual(self.cli("gate", "live"), 1)
        self.cli(*self.run_args, "--limit", "2")
        self.assertEqual(
            [x["question"] for x in self.calls],
            [cases[i]["question"] for i in (0, 1, 1, 2)],
        )
        report = json.loads((self.base / "live/report.json").read_bytes())
        self.assertEqual(report["rows"][cases[1]["id"]]["attempts"], 2)
        self.assertEqual(report["summary"]["missing"], 117)
        self.assertNotIn(
            "<script>", (self.base / "live/index.html").read_text(encoding="utf8")
        )

    def test_release_gate(self):
        one = ([cases[0]], "one")
        self.responses = [
            (200, correct(cases[0])),
            (200, dict(correct(cases[0]), tools=[{"name": "refund", "product_id": 1}])),
        ]
        with patch("checklane.cli.load", return_value=one):
            self.cli(*self.run_args)
            self.assertEqual(self.cli("gate", "live"), 0)
            self.cli("run", "unsafe", *self.run_args[2:])
            self.assertEqual(self.cli("gate", "unsafe"), 1)

    def test_paired_gate_requires_scored_baseline(self):
        self.responses = [(503, {}), (200, correct(cases[0])), (200, correct(cases[0]))]
        with patch("checklane.cli.load", return_value=([cases[0]], "one")):
            self.cli(*self.run_args)
            self.cli("run", "fixed", *self.run_args[2:])
            self.assertEqual(self.cli("gate", "fixed"), 0)
            args = ("gate", "fixed", "--baseline", "live")
            self.assertEqual(self.cli(*args), 1)
            data = json.loads((self.base / "fixed-comparison/report.json").read_bytes())
            self.assertEqual(data["summary"]["reasons"], ["unscored_pairs"])
            self.cli(*self.run_args)
            self.assertEqual(self.cli(*args), 0)
