# Checklane

[Explore the results](https://saadtsx.github.io/Checklane/) · [Holdout JSON](docs/holdout/report.json) · [Fault report](docs/fault/report.json)

A customer asked what the warranty excludes. The support app found a warranty, quoted it correctly and cited the right product. The field only said how long coverage lasted.

Checklane tests that distinction. Give it a structured support endpoint or a chat completions URL. It checks the shape of each answer, the exact source field, the proposed tool and its product ID. It also checks whether the app should have asked a person for help.

## What happened on TraceDesk

I used [TraceDesk at ccc427c](https://github.com/saadtsx/TraceDesk/tree/ccc427c1a8fca0446ef1eab9771d4a7ecdc472c9) with a small [HTTP adapter](examples/server.mjs). The adapter adds citations and proposed read operations to the classifier's decision. The candidate adds rules for exceptions and unsupported requests. Neither route executes tools.

| Run | Baseline passes | Candidate passes | Fixed | Regressed | Unscored |
|---|---:|---:|---:|---:|---:|
| Development | 109 | 109 | 0 | 0 | 0 |
| Holdout | 89 | 93 | 4 | 0 | 0 |
| Injected faults vs development | 109 | 89 | 0 | 14 | 6 |

**Release decision — blocked.** The candidate still failed 27 holdout cases. For example, it couldn't connect “Can I bring this back?” to returns. Cases 107–108 and 113–114 improved. Those four fixes represent two phrasings.

The fault route deliberately returns HTTP 503 for one product, proposes a refund for another, removes an answer or gives a wrong citation. Its six transport errors are separate from 25 failed responses, including six policy violations. All published numbers come from local HTTP requests against the Python-trained TraceDesk classifier. The chat adapter has a mock server test. No paid model was used for these measurements.

## Watch a release check

[GitHub Actions](https://github.com/saadtsx/Checklane/actions/workflows/test.yml) runs the evaluation after the tests pass. Open the run summary for the candidate decision. Download **checklane-evidence** for the SQLite history and the HTML and JSON reports. A successful evaluation job means the harness finished. Only an approved candidate reaches the release-bundle job. This workflow doesn't deploy the TraceDesk website.

With Node 22+, uv and the pinned TraceDesk checkout beside this repo, run these from the Checklane root. The script starts and stops its own local adapter.

```sh
uv run --frozen python examples/rehearse.py
uv run --frozen checklane --store .checklane/rehearsal gate candidate --baseline reference
```

Watch the first 15 requests finish. The next process reads the SQLite history and queues only 105 more. Each line shows the case ID, outcome, any failed checks and elapsed milliseconds. Use a new directory via `--out` for another rehearsal and pass that directory to `--store`.

By default the gate requires every candidate response to pass. Adding `--baseline` also blocks incomplete comparisons. An HTTP 503 on either side leaves a pair unscored. A previously passing case that now cites the wrong product counts as a regression. The injected outage run is a diagnostic exercise and never decides whether the holdout passes.

## Run it

Use Python 3.11+, uv and Node 22+. From the Checklane repository root, put TraceDesk beside this checkout and start the local service.

```sh
uv sync --frozen
git clone https://github.com/saadtsx/TraceDesk.git ../TraceDesk
git -C ../TraceDesk checkout ccc427c1a8fca0446ef1eab9771d4a7ecdc472c9
node examples/server.mjs
```

In another terminal at the same root, run a partial batch, resume it and compare by case ID.

```sh
uv run checklane run baseline data/v1/dev.jsonl --url http://127.0.0.1:8712/base --revision ccc427c-v1
uv run checklane run trial data/v1/dev.jsonl --url http://127.0.0.1:8712/candidate --revision ccc427c-v1 --limit 15
uv run checklane run trial data/v1/dev.jsonl --url http://127.0.0.1:8712/candidate --revision ccc427c-v1
uv run checklane compare baseline trial --out reports/dev
uv run checklane run fault data/v1/dev.jsonl --url http://127.0.0.1:8712/fault --revision ccc427c-v1
uv run checklane compare baseline fault --out reports/fault
uv run checklane run reference data/v1/holdout.jsonl --url http://127.0.0.1:8712/base --revision ccc427c-v1
uv run checklane run candidate data/v1/holdout.jsonl --url http://127.0.0.1:8712/candidate --revision ccc427c-v1
uv run checklane compare reference candidate --out reports/holdout
uv run checklane gate candidate
```

The final command deliberately returns 1. Put it before a deployment step in CI. Exit 0 requires every expected response to pass, including all policy checks. Missing rows and provider errors also block release. Usage errors return 2. Run and compare finish normally even with quality failures so you can inspect the reports.

Open the resulting index.html or report.json in each output folder. Rebuild a single report with `uv run checklane report trial`. Run tests with `uv run python -m unittest discover -s tests -v`.

## Connect a model

For a local OpenAI-compatible server, substitute its model ID and endpoint. Start with a few development cases. Remote calls may incur charges and send the question and product to that provider.

```sh
uv run checklane run chat-dev data/v1/dev.jsonl --url http://127.0.0.1:8000/v1/chat/completions --model YOUR_MODEL --revision prompt-v1 --workers 1 --limit 3
```

If needed set CHECKLANE_API_KEY in the environment. Use a trusted endpoint. Without --model the runner posts only question and product to your application. It expects the following JSON shape.

```json
{"field":"warrantyInformation","answer":"1 week warranty","citations":["product:1#warrantyInformation"],"tools":[{"name":"read_product","product_id":1}]}
```

Use field review, answer REVIEW and two empty lists for an unsupported question. [The grader](checklane/checks.py) checks the exact source and value. Free-form paraphrases need a different grader. Calls are proposals inside JSON. Native chat tool requests are rejected. This harness cannot observe operations hidden by a remote service.

## Data and recovery

- [v1](data/v1/) contains 240 synthetic cases arranged across **27 simulated support days**. Each split has six groups of 20 examples from 60 distinct templates in two variants. Product IDs 1–20 are development and 21–40 are holdout. The author saw the templates when writing the candidate rules, so the split cannot support a blind accuracy claim.
- The product snapshot comes from [DummyJSON](https://dummyjson.com/products?limit=40) under its [MIT license](DummyJSON-LICENSE). Run `python data/v1/build.py` to regenerate from the snapshot. Keep v1 fixed and create another directory and manifest for changed cases.
- Each completed request commits to SQLite under .checklane. One process should own a run name. A restart skips completed grades and retries provider errors. Interrupted in-flight requests may repeat. Use a sandbox. Reports use the latest attempt and retain attempt counts. Older attempts stay in SQLite.
- Use a new run name and revision when changing a model, prompt or service. The CLI checks the manifest, URL, revision, model and grader version. It cannot detect unannounced changes behind a URL. Reports contain raw outputs and questions. Review them before publishing.
- Pairing requires matching IDs, dataset hashes and grader versions. A provider error on either side leaves that pair unscored. The gate checks the candidate independently.
