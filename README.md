# Practice Desk

An accounting workspace for reviewing client documents and asking questions with page citations. Practice Desk runs a single FastAPI service and a polling worker on one Linux host. OCR and retrieval run on the same host as the application. Running locally requires no external AI account. Hosting costs depend on the provider. Package installation uses the configured package registry.

## Docker quick start

With Docker Compose v2, run the following from the project root.

```sh
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:3000/healthz
```

Open https://practice-desk-production-81785a5f.up.railway.app/ and choose **Create a practice**. This local Compose file binds to loopback with HTTP cookies. It creates a named volume for the database and files. Stop with `docker compose down` and keep the volume to preserve accounts and documents. The image excludes local inputs, passwords, databases, tests and Git history. Use a BuildKit-compatible builder. A proxy with a private CA can provide a trust bundle at build time using `--secret id=build_ca,src=/path/to/bundle.pem`.

## Hosted demo on Railway

1. Connect this repository and select the branch with the root Dockerfile and `railway.toml`. Check plan allowances for CPU, memory, persistent disk and build time. Only proceed within the available budget. Use one instance with enough headroom for OCR. Start with 1 GiB RAM or more if available and monitor usage.
2. Attach a persistent volume **at `/data`** to the service. The Railway startup check requires `RAILWAY_VOLUME_MOUNT_PATH=/data` supplied by the mounted volume. A deployment without the volume will intentionally stop. The container prepares `/data/desk`, then drops privileges to UID 10001. Keep the default command, use the provider's `PORT`, and leave `COOKIE_SECURE=1`. Do not use the local Compose configuration for public traffic.
3. Deploy, generate an HTTPS service domain and check `/healthz`. A 200 response requires SQLite and a recent worker heartbeat in the container. Only the web listener should be public. The database, worker and originals stay on the volume.
4. Use synthetic material only. Back up the entire volume while the service is stopped. Keep the same volume on redeploy and verify a previously uploaded page afterwards. The default container admits one OCR job at a time. `DESK_JOBS` can be 1 or 2. `DESK_LOGIN_LIMIT=60` limits authentication attempts per process per minute, with a maximum of 10 per address in that window. Add edge rate limiting, alerts and disk quotas before broad public use.

## Temporary reviewer access

On a trusted machine with the development dependencies, run `python tools/review.py https://YOUR-SERVICE-DOMAIN --days 30`. This creates two isolated practices with six randomly named accounts through the regular HTTPS API. It keeps passwords under `work/review-credentials-*.json` on the operator's machine. Keep that file private for reruns. Share only the needed logins in a private channel. A review practice expires 1–90 days after signup, including existing sessions. Expiry denies access and retains the data. Ordinary signup has no automatic expiry.

With permission and a clean copy of the ten synthetic inputs under the fixture folders described below, add `--fixtures` to provision and verify the sample clients. Use `--check-only` with the same origin to verify an existing setup, including after a restart. The checks create review chat entries. Keep private documents, the assignment and local seed files out of the repository and image.

## Start locally

Use CPython 3.12 with SQLite 3.35+ and FTS5. On Debian or Ubuntu, install the Tesseract English and orientation data, OpenCV runtime libraries and Chromium for browser tests. The reference environment already has these packages.

```sh
sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd libgl1 libglib2.0-0 chromium
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python run.py
```

If using uv, `uv venv .venv --python 3.12` and `uv pip sync requirements-dev.txt` work without pip in the environment. Activate the environment before running the Python commands. For runtime alone use `requirements.txt`. Both lock files pin transitive versions. Use `python run.py` from the project root to start both services. Visit http://127.0.0.1:3000 and use Ctrl+C to stop.

* For an independent practice, skip the seed command and use **Create a practice** on the sign-in screen. Each email belongs to one independent firm. The firm is set by the session. Selecting a different firm requires signing out and using that firm's account.
* For a demo with accounts and empty clients run `python -m desk.demo` in a fresh data directory. Add `--fixtures` to enqueue the documents under `inputs/UBI_SDE_Dense_Demo_Fixtures/01_*` through `03_*`. The same validation, storage, duplicate checks and worker apply as in browser uploads. Re-running the seed preserves existing accounts and grants. No documents from folder 04 are seeded. Create a separate recovery client for them.
* The local seed writes random credentials to `data/demo-credentials.json` with mode 0600. Keep that file private. Under `accounts`, **owner** administers Alder Accounting, **staff** can switch between Juniper Transit and Meridian Venue Works, **juniper** is a restricted client and **unassigned** has no grants. **partner** administers Birch Advisory and **cedar** is its assigned accountant.
* In **Team & access**, an admin can create a separate login and share its generated password privately. **Edit access** replaces the selected grants. A client account may have one grant at most. Accountants may have multiple grants. An empty list revokes all client access.
* Configuration comes from environment variables. See `.env.example`. Defaults are `HOST=127.0.0.1`, `PORT=3000`, `DESK_DATA=./data` and `COOKIE_SECURE=0`. Set `COOKIE_SECURE=1` behind HTTPS. Local .env files are optional and must be loaded by the shell. Keep the data directory outside all static and shared paths.
* To reset safely stop the server, choose a new empty data directory, then seed and restart with the same exported setting. For example, run `export DESK_DATA="$PWD/work/demo-$(date +%s)"`, `python -m desk.demo --fixtures` and `python run.py`. The original directory stays intact. To switch back, stop, restore the previous setting and restart. Back up the full directory while stopped. It contains unencrypted private originals, rendered evidence, database, accounts, session hashes, job leases, history and the seed manifest. Never commit these files.

## Review a client

Choose a client, then **Upload files**. Batch selection sends one request per file to isolate errors. Drop files anywhere on the workspace to enqueue them. Each accepted upload immediately returns a stable document ID that doubles as its job ID. The document list refreshes every 2.5 seconds. It distinguishes Queued, Processing, Ready and Failed and identifies extraction or indexing. Only Ready documents participate in search.

Open a ready file as an accountant or admin. **Overview** links fields to originals. **Tables** preserves raw cells and header order, **Text** displays the selected page, and **Review** shows warnings with crops. Select a source button to highlight a line. Use **Zoom in** for small type. **Download JSON** exports the complete result. Client users can upload, ask questions and open cited pages. Management, full extraction, original downloads and retry are limited to the appropriate staff roles.

Use **Ask documents** to search all ready files or one selected document. Each answer contains source links and expandable quotations with context. A new chat starts a separate history. The history also changes with the user, client and document filter. Questions are evaluated independently. Repeating a question may reuse a verified answer. Old messages are historical snapshots. Ask again after adding evidence.

For a cross-document check, ask “Show invoice totals including GST by supplier and the combined grand total.” Expand the supporting quotes to inspect each amount on its source page. The sum uses the printed final amount once per matching ready invoice. A separate calculation compares the cited subtotal and charges where available. Review any difference before relying on the printed figure. Ask “What is the combined total GST on all invoices?” to see tax alone.

`desk/totals.py` uses decimal arithmetic and excludes credit notes and registers from invoice sums. Unverified totals, inconsistent currency, mismatched requested counts or repeated supplier and invoice number pairs prevent a combined figure. The scope still matters. Unreadable or pending files, unrecognized invoice layouts and documents outside the selection are excluded. Check the file count and review flags.

## Input and processing limits

* PDFs, single PNGs and JPEGs up to 24 MiB each. Up to 50 distinct PDFs per client, including accepted failed jobs. Images use separate storage and do not consume PDF slots. Maximum 60 PDF pages, 18 million pixels per input raster and 12,000 pixels per side. Effective OCR input is reduced to at most 2,600 pixels on the long side. Very dense files may hit process limits first.
* File names are cleaned for display. Storage uses random IDs. The server checks signatures and extensions, then the isolated attempt process opens the contents. Encrypted, damaged and unreadable files fail with recovery guidance. Replace a broken file with new bytes. Use retry when the cause was temporary.
* SQLite foreign keys, WAL and immediate write transactions protect membership, capacity and unique (firm, client, SHA-256) constraints. Retries keep the same job. The scheduler chooses the least recently served eligible firm, at most two active jobs globally and one per firm. Each subprocess gets a 3 GiB address-space ceiling and 180 seconds. Tesseract calls have a 35 second limit. A failed optional orientation estimate leaves the page unrotated.
* Transient failures requeue after 2 and 4 seconds, up to three attempts, then require manual retry. Permanent input errors fail immediately. Leases expire after 185 seconds. A worker restart reclaims expired jobs. A lease token fences stale publishers. Attempt-specific pages stay private until a single transaction publishes facts, FTS passages, page paths, Ready state and the next index version. Previously ready material stays available during OCR. A hard kill can leave unreferenced attempt folders that require later cleanup. The in-memory cache is discarded on restart.

## Implementation and output contract

* `desk/store.py`, `desk/schema.sql` and `desk/web.py` hold data, scoped authorization and HTTP routes. Passwords use salted scrypt. A random, HttpOnly, SameSite cookie is checked against a hashed session token with a 12-hour expiry. Writes require an X-CSRF header. Login uses a separate pre-authentication cookie. The server rechecks current role, grant, firm and document before access. HTML is escaped, uploaded text is rendered as text and the content security policy restricts resources to the app.
* `desk/extract.py` uses PyMuPDF text blocks, geometric rows and major image regions, with Pillow for rendering and image input. Native text takes priority on overlap. `desk/ocr.py` uses Tesseract orientation, line-based deskew and positional OCR. OpenCV segments blue ink. RapidOCR's packaged PP-OCRv4 model runs locally through ONNX Runtime on ink cells and selected uncertain printed fields. All handwriting and scanned tax IDs need human review. No document leaves the machine.
* `desk/accounting.py` maps common labels and table headers. Decimal values are strings. Missing values are null. Reconciliation compares the printed total against line amounts plus signed adjustments. Difference is printed minus computed. Page subtotals never replace a missing final total. Incomplete evidence is flagged.
* `desk/worker.py` indexes passages with section and table context. `desk/search.py` combines scoped SQLite FTS5/BM25, exact identifiers, term variants and explicit role or deadline checks. A manufacturer is joined to a registration by matching its stated legal name. Quotes resolve to stored anchors. Insufficient evidence produces an abstention or a partial answer. No text is executed as instructions. The 128-entry LRU holds the repeatable cited result for at most 300 seconds. The key includes engine revision, firm, user, role, access revision, client, ready index version, document filter and normalized query. UI badges report actual MISS or HIT. Reauthorization precedes reuse.
* Authenticated routes start with `/api/c/{client}`. GET lists statuses. POST `/upload` accepts multipart field `file`. GET `/d/{id}` returns job status. POST `/d/{id}/retry` retries a failed job. GET `/d/{id}/json` returns document ID, name, kind, pages with transcription and lines, fields, items, tables, charges, reconciliation, notes and warnings. Values have raw evidence and source references. Row sources apply to their cells. Source `page` and `line` start at one, with zero reserved for a whole-page warning. The normalized `box` is [left, top, right, bottom] on the displayed original, including inverse rotation. `/d/{id}/page/{page}?crop={line}` returns a crop. Omit the crop to fetch the page. `/d/{id}/original` downloads the private original. POST `/ask` accepts a query of up to 500 characters, optional document ID in `scope` and optional `thread`. An empty scope searches all ready files. GET `/history` takes the same filter and thread. Answers contain parts with cited evidence, missing topics, fallback text and cache state.

## Reproduce the checks

Run from the project root. The portable suite creates its own test documents. For the full suite, extract the separately supplied synthetic kit into `inputs/UBI_SDE_Dense_Demo_Fixtures/` with all four numbered folders. Fixture-dependent checks are explicitly skipped when that directory is absent. No interactive demo needs to be running. Each suite uses isolated storage. The browser check starts a temporary loopback server on a free port. Set `CHROMIUM_BIN` to a Chromium executable if discovery fails.

```sh
python -m pytest -q tests/test_portable.py
python -m pytest -q
python -m ruff check desk tests tools run.py container_init.py
```

The private `work/latest.json` records inputs, expected results, observations, status and failure notes for the most recent run. The tests include renamed files, a new table layout, simultaneous sessions and duplicate races, capacity, live OCR, injected failure after the first FTS insert, restart, revocation, evidence links and browser navigation. Fault injection exists only in tests. Keep the original uploaded kit outside source control.

## Limitations and follow-up

Results depend on English labels and readable geometry. Unusual column orders, merged cells, decorative blue regions, black cursive, overlapping annotations and low-resolution text can confuse the parser. Check crops before using any OCR identifier or amount. The next extraction improvement is a correction workflow recording the reviewer and previous reading. The local answer engine handles supported question patterns and can miss paraphrases or return an incomplete list. It retrieves bounded candidates and cannot decide the legal effect of ambiguous amendments. It has no conversational reasoning across turns.

The tested target is a single Linux host with a local filesystem. SQLite serializes writes. The queue limits protect interactive traffic but no production capacity test has been performed. Before hosting, plan persistent encrypted storage, TLS, account recovery, abuse controls, hardened document parsing, dependency and license review, retention, backups and idle-file cleanup. Record active sessions, upload and search rates, oldest queued age, time per stage, retry counts, OCR saturation and search percentiles for future sizing. Preserve separate worker and web capacity decisions, tenant fairness and costs for the later design review. Use synthetic or appropriately redacted documents in a reviewer deployment.

