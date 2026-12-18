# Practice Desk

Practice Desk helps accountants inspect client documents and ask questions with page citations. It reads selectable PDFs, scans and single images, preserves rows and printed amounts, and flags discrepancies for a person to review. A firm can create its own practice and assign people to client workspaces without changing the code.

[Reviewer walkthrough](docs/REVIEWER.md) · [Evaluation report](docs/Evaluation.pdf) · [Test evidence](docs/EVALUATION.md) · [Implementation decisions](docs/DECISIONS.md) · [HLD](HLD/README.md) · [LLD](LLD/README.md) · [API and output](LLD/API.md)

## Try a local instance

### Docker Compose

From the project root with Docker Compose v2 installed, run

```sh
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:3000/healthz
```

Once healthy, open [Practice Desk](https://practice-desk-production-81785a5f.up.railway.app/), choose **Create a practice** and add a client. Local Compose binds to loopback, permits local HTTP cookies and mounts the named `desk-data` volume at `/data`. Stop with `docker compose down` and preserve the volume. The image excludes fixtures, credentials, tests and Git history. The build needs trusted access to Debian packages and PyPI. The checked-in Dockerfile has no custom CA secret mount. See the [evaluation](docs/EVALUATION.md) for the local proxy caveat.

### Python on Linux

Use Python 3.12 with SQLite 3.35 or later and FTS5. Install the OS dependencies using your distribution's package manager. On Debian or Ubuntu with Python 3.12 and its venv module available, use

```sh
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd libgl1 libglib2.0-0 libgomp1 chromium
git clone https://github.com/h-sharma9/Practice-Desk.git
cd Practice-Desk
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python run.py
```

The install uses pinned development dependencies including the runtime. For the application only use `requirements.txt`. Alternatively run `uv venv .venv --python 3.12` and `uv pip sync requirements-dev.txt`, then activate the environment. Chromium is used for browser tests. `python run.py` starts both web and worker on [localhost](http://127.0.0.1:3000). Stop with Ctrl+C. Run one local method at a time on port 3000.

### Optional synthetic demo

With the Python environment active and the app stopped, start with an empty private data directory. The demo creates Alder Accounting with Juniper Transit and Meridian Venue Works, plus Birch Advisory with Cedar Fulfilment.

```sh
export DESK_DATA="$PWD/work/demo-$(date +%s)"
python -m desk.demo
python run.py
```

Use the private generated manifest `$DESK_DATA/demo-credentials.json` to sign in. Roles and the five demonstration steps are in the [reviewer guide](docs/REVIEWER.md). If the separate synthetic fixtures are available, use `python -m desk.demo --fixtures` before starting to enqueue the ten PDFs in folders 01 through 03. Repeating this command preserves existing accounts and grants. Keep folder 04 in a separate recovery workspace. To start over, stop both processes and choose another empty data directory. Keep the previous directory intact.

## How to use it

1. **Create or select a workspace.** The sidebar shows the firm and active client. An admin uses **Add client** and **Team & access** to create an accountant or client login. Share the one-time displayed password privately. **Edit access** replaces the grants. Clearing them revokes access.
2. **Upload files.** Select a batch or drop it on the workspace. Each file returns an ID and progresses through Queued, Processing and Ready or Failed. The listing refreshes every 2.5 seconds. Staff can inspect the failed stage and retry after resolving a temporary problem.
3. **Review a Ready file.** Staff can compare **Overview**, **Tables**, **Text** and **Review**, open a highlighted line, zoom, download the original or export JSON. Compare OCR identifiers and handwritten amounts against the displayed page before relying on them.
4. **Ask documents.** Choose one document or all Ready documents. Read the supporting quotes and open their page links. A new chat changes the transcript. Each question is evaluated independently. The cache badge indicates actual reuse. Historical answers retain their original scope and content.

For Juniper, try “Show the combined grand total of all three invoices including GST.” The three printed amounts total INR 818,859.30. The timber amount exceeds the cited subtotal plus charges by INR 75.00. Inspect the freight annotation before investigating further. For Cedar, ask “What is the claim deadline for a delayed temperature-controlled shipment?” and compare the specific and general clauses.

## Architecture and tools

A single Linux host runs FastAPI and a supervised polling worker. Upload admission stores the original privately before returning an ID. An attempt extracts pages and rows, then publishes the complete index and client version together. Searches use the authorised Ready snapshot. The server rechecks access before saving an answer and before serving a citation.

| Component | Tools and purpose |
|---|---|
| UI and server | Jinja2, HTML, CSS, vanilla JavaScript, Python 3.12, FastAPI and Uvicorn |
| State and search | SQLite WAL, foreign keys, FTS5 and BM25, with local rules for parties, arithmetic and deadlines |
| Document extraction | PyMuPDF, Pillow, NumPy, OpenCV, Tesseract English and orientation data, RapidOCR through ONNX Runtime |
| Reliability | Durable jobs, per-attempt subprocesses, leases, bounded retries, versioned publication and an in-memory TTL/LRU answer cache |
| Verification and hosting | Pytest, Playwright, Chromium, httpx2, Ruff, Docker Compose and a Railway configuration |

OCR and retrieval run locally. There is no hosted LLM call, external inference API, vector service or GPU requirement. Package installation and hosting require their own infrastructure. OpenAI Codex assisted development, testing and documentation. Mermaid was used for the editable diagrams. See the [system design](HLD/README.md) and [evidence pipeline](LLD/Evidence.md).

## Configuration

[.env.example](.env.example) lists local values. Export settings in the shell before starting. The Python application does not automatically read a dotenv file.

| Variable | Python default | Docker image default | Purpose |
|---|---|---|---|
| `DESK_DATA` | `./data` | `/data/desk` | Database, originals, page files and heartbeat. Container startup requires this exact container path. |
| `HOST` | `127.0.0.1` | `0.0.0.0` | HTTP listener. Compose publishes only to host loopback. |
| `PORT` | 3000 | 3000 | Accept Railway's injected value when hosted. |
| `COOKIE_SECURE` | 0 | 1 | Keep enabled for HTTPS. Local Compose overrides it to 0. |
| `DESK_JOBS` | 2 | 1 | One or two active jobs globally, at most one per firm. |
| `DESK_REQUIRE_WORKER` | 0 | 1 | Health requires a worker heartbeat less than 30 seconds old when enabled. |
| `DESK_LOGIN_LIMIT` | 0 | 60 | Process-wide authentication attempts per 60 seconds. When positive, each normalised email is also limited to 10. |

### Input and processing limits

- One PDF, single-frame PNG, JPEG or JPG per request, up to 24 MiB. Batch selection uses multiple requests. The extension and file signature must agree. PDF page count is 1 to 60. Checked rasters must have sides of 8 to 12,000 pixels and at most 18 million pixels.
- Each client can hold 50 distinct PDFs including failed jobs. Images do not consume PDF slots. The current UI has no deletion workflow. Exact repeats reuse the same ID within the firm and client. Changed bytes retain a separate identity even under the same name.
- Tesseract has a 35-second call limit. An attempt has 180 seconds, 3 GiB of virtual address space and a 185-second lease. Transient errors can retry after two and four seconds, with a three-attempt cap. A manual retry resets that budget. Permanent input errors require a corrected file.
- All history and file data persist on the same volume. Cache entries live up to 300 seconds, limited to 128 per process. Publication changes the client version. Replacing grants changes the user's access revision.

## API overview

Obtain the login page CSRF value, authenticate, keep the cookie and read the new CSRF value from the authenticated page. Use `X-CSRF` for writes. The client prefix is `/api/c/{cid}`.

| Action | Route |
|---|---|
| Create a workspace or manage people | POST `/api/clients` and GET or POST `/api/people` |
| List jobs, upload and poll | GET client prefix, POST `/upload` with field `file`, GET `/d/{did}` under the prefix |
| Inspect evidence | GET `/json`, `/original` or `/page/{page}?crop={line}` under the client prefix plus `/d/{did}` |
| Ask and review history | POST `/ask` with query, scope and thread, GET `/history` under the client prefix |

See the [full contract](LLD/API.md) for permissions, exact paths, examples and failures. The JSON export includes transcription, line and table anchors, normalised fields, charges, reconciliation, notes and warnings.

## Repeat the checks

```sh
python -m pytest -q tests/test_portable.py
python -m ruff check desk tests tools run.py container_init.py
```

The portable suite builds its own test data. For the full suite, privately extract the supplied fixture folders to this layout. Keep the original numbered folder and file names.

```text
inputs/UBI_SDE_Dense_Demo_Fixtures/
  01_Juniper_Transit/
  02_Meridian_Venue_Works/
  03_Cedar_Fulfilment/
  04_OCR_And_Recovery/
```

```sh
python -m pytest -q
python docs/check_evidence.py
```

Use local defaults and an available Chromium executable. Set `CHROMIUM_BIN` if required. The full suite uses isolated data, and the browser test runs its own server. Fixture-dependent tests skip when the folder is absent. Keep `work/latest.json` and the test databases private. The [evaluation](docs/EVALUATION.md) records 26 passing checks on the stated source revision and explains the additional evidence audit.

## Railway deployment procedure

Public deployment is unverified in the recorded evaluation. The repository provides [Dockerfile](Dockerfile), [railway.toml](railway.toml) and a [container initialiser](container_init.py).

1. Choose the intended Git revision and root Dockerfile in Railway. Check resource and storage allowances before deploying. Keep one replica and the default command. The service must have enough memory and CPU for actual OCR samples.
2. Attach a persistent volume **at `/data`**. With `RAILWAY_PROJECT_ID` present, startup expects `RAILWAY_VOLUME_MOUNT_PATH=/data` and `COOKIE_SECURE=1`. Keep `DESK_DATA=/data/desk`. Use Railway's supplied port. Publish only the HTTPS web endpoint.
3. Verify `/healthz` returns 200, the login page loads and an independent browser can sign in. Use synthetic data only. Verify an upload progresses to Ready and its cited page opens. Keep the same volume through a restart and check again.
4. On a trusted operator machine with development dependencies use the following commands after setting `ORIGIN` to the verified HTTPS origin. Use `--fixtures` only with permission to upload the ten synthetic PDFs. Omit it for empty workspaces.

```sh
python tools/review.py "$ORIGIN" --days 30 --fixtures
python tools/review.py "$ORIGIN" --check-only
```

The tool creates two review practices and six randomised logins, saves the private manifest under `work/` and checks access. Use the same origin and manifest for repeat checks. The tool expects exact document counts in the three primary clients and creates review messages. Use separate workspaces for extra uploads. Review expiry of 1 to 90 days denies access, including live sessions, and retains data. Regular signup has no automatic expiry. Share only the necessary temporary credentials privately.

## Security and limitations

Passwords use salted scrypt. Sessions are server-side and expire after 12 hours. Cookies are HttpOnly and SameSite=Lax. The server checks firm, role and grant, and constrains every document read. Assigned clients can load Ready pages and crops within their workspace. Full extraction, original bytes and retry are for staff. Uploaded content is treated as data and rendered as text.

Use synthetic or authorised redacted data. The application does not encrypt stored files itself. Keep storage outside public paths and back up the entire volume while stopped. Before handling sensitive documents, add encryption, hardened parsing, audited retention and deletion, stronger abuse prevention and account recovery. Do not commit credentials, assignment material, fixtures, uploads or private test logs.

English labels, complicated layouts, handwriting and dense scans can lead to missed or incorrect readings. Search uses bounded, rule-based retrieval and may miss a paraphrase or ambiguous amendment. It cannot determine legal priority in every case. Priorities are a reviewer correction history, broader evaluation with unseen layouts, and load testing before scaling past one host.
