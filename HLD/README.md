# Practice Desk high level design

**The unit of isolation is a firm and an authorised client workspace.** Within that boundary a reader can keep asking about Ready files while a worker processes an upload. The application publishes a whole document in a single database commit. An accountant can follow each supported claim back to a page and check the printed amount before accepting it.

[Low level design](../LLD/README.md) · [API](../LLD/API.md) · [Measured checks](../docs/EVALUATION.md)

## 1. System running today

![Browser, authenticated FastAPI service, private storage, worker and scoped evidence flow](diagrams/system.png)

[Edit the system diagram in Mermaid](diagrams/system.mmd). The SQLite symbols are logical parts of one local database. Both private file locations sit on the same volume. The server handles all file reads.

| Boundary | Responsibility | Implementation |
|---|---|---|
| Browser | Show active practice, client and document filter. Upload one file per request, refresh listings every 2.5 seconds, render quotes and links. | [Templates](../desk/templates/desk.html) and [JavaScript](../desk/static/ui.js) |
| HTTP process | Authenticate, enforce grants, admit work, read evidence, save private chat. | [FastAPI routes](../desk/web.py), [storage](../desk/store.py) |
| Worker | Poll durable jobs, enforce fairness and start an isolated process for each attempt. | [Supervisor](../run.py) and [worker](../desk/worker.py) |
| Evidence pipeline | Extract text, geometry and rows. Flag doubtful readings. Store original and computed amounts separately. | [Extraction](../desk/extract.py), [OCR](../desk/ocr.py), [accounting](../desk/accounting.py) |
| Search | Rank local passages, check roles and operands, assemble citations and cache the result. | [Retrieval](../desk/search.py), [totals](../desk/totals.py) |
| Persistent state | SQLite in WAL mode holds identities, grants, job states, JSON, FTS5 and chats. Private files hold originals and JPEGs. | [Schema](../desk/schema.sql), [container start](../container_init.py) |

### A request across the boundary

1. **Sign in.** A signup creates an independent firm and its admin. The session establishes a single firm. A firm name can repeat. A member's email is globally unique. Admins see that firm's clients, accountants see granted clients and client users can have at most one grant.
2. **Accept.** FastAPI checks the request, session, CSRF and client. A write transaction checks permissions again, validates type and size, checks the scoped digest, reserves capacity implicitly by serialising writers and stores a private original. HTTP 202 returns the stable ID after commit. A duplicate returns its existing record, even if Failed.
3. **Process.** Each claim selects the least recently served eligible firm. The child reads digital text directly and uses CPU OCR for scans and substantial image regions. An accountant can inspect both warnings and crops. Search continues against the last committed index.
4. **Publish.** The worker checks its lease, inserts passages, stores results and the rendition pointer, marks the job Ready and increments the client version together. A rollback exposes none of that attempt's searchable data. File writes happen outside SQLite's rollback boundary.
5. **Answer.** The session and any single-file selection are checked before cache use. A miss ranks scoped evidence and assembles supported claims. Before writing history the server rechecks access, grant revision and index version. A stale request can return 409. Opening a citation triggers a fresh document check.

**Example.** A Juniper client and a Meridian accountant can ask the same steel question. Each request selects its own allowed client, its own Ready jobs and a different cache key. A Birch admin opening an Alder page receives 404. A restricted Juniper user can load rendered pages of Ready Juniper files, including pages reached directly. Full extraction, original bytes and retries require staff access. [Checks T13 and T14](../docs/EVALUATION.md) cover these distinctions.

### Persistence and recovery

The local default is `./data`. Docker uses `/data/desk` under a persistent `/data` mount. A restart retains the database, private files, sessions subject to expiry, grant changes, jobs and their deadlines, results, passages and historical answers. It clears the process cache and authentication rate counters. A new supervisor refreshes the heartbeat and recovers expired leases. A previously stored message remains a snapshot. Ask again to include later uploads.

| Event | Current behaviour | Operator response |
|---|---|---|
| Invalid document | Reject invalid signatures immediately. A recognised permanent extraction error ends the job. | Read the failed stage. Export a new file with changed bytes. |
| Slow or missing OCR | A Tesseract call has a 35 s limit. A child has 180 s and a 3 GiB address-space limit. Unexpected dependency errors normally trigger bounded retries. | Check OCR binaries, English and orientation data, ONNX runtime, memory and disk. Restore the dependency and retry Failed jobs. |
| Index failure or killed child | Roll back incomplete DB writes. A failed attempt can requeue after 2 s then 4 s. Expired leases are reclaimed at the next claim, subject to the three-attempt budget. | Check the stage, restore disk or database health and confirm the client version advanced only once. |
| Web or worker restart | The parent restarts a departed supervisor while running. With worker checks enabled a missing or stale heartbeat causes 503. | Check both processes and the same data mount. Restarting does not repair unreadable input. |
| Low disk or lost host | Upload admission requires file size plus 64 MiB free. This does not reserve space for later renders. One host and its volume are a failure domain. | Stop writes, preserve the complete volume, restore a consistent backup, verify pages and recheck access. Inspect unreferenced files after hard kills. |

The prototype uses salted scrypt, hashed server session identifiers, HttpOnly cookies, CSRF checks, a restrictive content security policy and server-side checks for every resource. The application stores originals and extracted content unencrypted at the application layer. A child process still runs with application file access. For sensitive material add encrypted storage, parser sandboxing, audit and deletion controls, tested backups, account recovery, quotas and an independent security review. Use synthetic inputs for the demo.

## 2. Proposed design for thousands of accountants

**Planning scenario only.** No production load test or capacity guarantee exists. All sizes, service times and thresholds below are assumptions to validate. The current service runs one instance. Adding replicas against separate copies of its SQLite file would split sessions, jobs and evidence.

![Proposed split between upload, fair scheduling, bounded OCR, search and persistent services](diagrams/scale.png)

[Edit the scale diagram in Mermaid](diagrams/scale.mmd). Metadata and the initial full-text index share a PostgreSQL transaction boundary. Object storage holds private immutable assets. The API authorises their retrieval. The diagram omits backup and telemetry paths.

### Traffic and capacity model

Assume 1,000 independent firms, 5,000 daily active accountants, 1,000 simultaneous open workspaces, an eight-hour workday and a fourfold burst in uploads and chat. The existing 50-PDF limit still applies per client. Sustained growth assumes new workspaces or a future retention policy.

| Quantity | Assumption and arithmetic | Design input |
|---|---|---|
| Uploads | 5,000 × 8 files per day ÷ 28,800 s | 40,000 files/day, 1.39/s average, 5.56/s peak |
| Questions | 5,000 × 24 questions ÷ 28,800 s | 120,000/day, 4.17/s average, 16.67/s peak |
| Listing traffic | 1,000 visible tabs ÷ 2.5 s | 400 requests/s before logins, page reads or exports |
| Pages | 4 pages/file, 30% requiring OCR | 160,000 pages/day, 22.22/s peak, 6.67 OCR pages/s peak |
| Storage | 2 MiB original + 4 × 0.25 MiB rendered + 0.10 MiB metadata and index per file | 124,000 MiB/day, about 121 GiB/day or 3.55 TiB over 30 days before replicas, WAL and backups |
| Ingress | 5.56 files/s × 2 MiB | About 11.1 MiB/s at peak, excluding protocol overhead |

**Worker sizing.** Assume one slot handles one page at a time with a 70% utilisation target. At 2 CPU-seconds per OCR page, start the benchmark with ceiling(6.67 × 2 / 0.70) = **20 OCR slots**. For the other 15.56 pages/s at 0.10 CPU-seconds each, start with **3 text slots**. These estimates assume parallel page tasks, almost full CPU occupancy and separate pools. They exclude final assembly and indexing. If OCR takes four seconds, the estimate becomes 39 slots. Size memory from measured peak resident set size per concurrent attempt, including model loading. The current 3 GiB virtual address ceiling is a safety boundary.

**Backlog example.** With 20 slots and two seconds per page, nominal OCR service is 10 pages/s. An extra 6,000 queued OCR pages take about 30 minutes to drain at 6.67 new pages/s, assuming steady service and no retries. At or above 10 arrivals/s the queue grows. Monitor oldest eligible age and estimated work in page-seconds as well as counts. Long PDFs make a document count misleading.

### Scale in this order

1. **Control polling and writes.** Stop background-tab polling, return changes since a version or use notifications with periodic resync. Add idempotent admission, streaming byte limits and per-firm storage quotas. Move originals to encrypted object storage. Put session, grant and lease state in PostgreSQL with composite tenant constraints. Keep short interactive transactions separate from indexing.
2. **Separate workers.** Commit a job and an outbox event together. A dispatcher can redeliver. Use per-attempt leases, idempotent page keys and an immutable generation manifest. Fan out expensive pages in bounded batches, then assemble in page order before accounting reconciliation. Verify page counts, anchors and object availability before switching the Ready generation and incrementing the client version.
3. **Schedule fairly.** Start with two concurrent OCR pages per firm and a global budget sized from measured CPU and memory. Rotate across eligible firms using weighted deficit round robin, charging estimated page cost. Permit borrowing idle capacity only until another firm waits. Limit outstanding bytes and pages, age long waits, cap retries, and isolate failed work for manual action. Reserve query capacity independently.
4. **Keep search consistent.** Start with PostgreSQL full-text search and indexed tenant keys. Evaluate a specialised index only if latency or relevance warrants another service. For an external index stage a generation privately, verify visibility, then activate its database pointer. Query only authorised active generations. Fall back to the last complete view with an explicit coverage message when safe. If authorisation or generation checks fail, refuse the request.
5. **Contain outages.** A slow OCR pool should leave native pages and reads serviceable. Add dependency timeouts, jittered retry budgets and a circuit breaker. Stop dispatch to an unhealthy pool and surface delays. Preserve the last complete document version. A cache failure should cause a scoped recomputation. Lost storage or an unavailable identity store must never cause an unscoped read.

### Proposed monitoring and action thresholds

| Signal | Initial alert to validate | Immediate action |
|---|---|---|
| Oldest eligible job, by pool and firm | Over 5 minutes for 10 minutes, or incoming work exceeds completions for 10 minutes | Check per-firm skew, retry volume and OCR CPU. Restore workers or cap admission. |
| Query latency and availability | p95 above 1 s or 5xx above 1% for 5 minutes | Separate cache misses, DB wait, rank time and history writes. Protect interactive CPU and connections. |
| OCR dependency | Over 5% timeouts in 10 minutes with at least 100 calls | Pause the affected pool, test a synthetic page, restore a known-good version and replay within budget. |
| Index and isolation | Any Ready generation missing pages, mixed-tenant citation or stale publication | Stop affected reads, preserve audit events, reconcile and rebuild from originals. Treat scope violations as incidents. |
| Storage and liveness | Free space below 20%, projected exhaustion within a day, or two failed health probes | Expand storage or reduce admissions. Check heartbeat, restart count and DB availability. |

Record timings and counts by component, stage and anonymised tenant cohort. Keep filenames, raw questions, document text and session data out of logs. Alert separately on contention, cache churn, failed retries and per-firm queue share. These dashboards and thresholds are proposed. The built-in readiness endpoint checks database access and optionally the worker heartbeat.

### Cost and validation

Local extraction avoids per-query inference charges. CPU time, OCR model memory, persistent originals, rendered pages and backups remain real expenses. Compare cost per 1,000 completed pages and per 1,000 questions under representative scan ratios. Compress or regenerate cold renditions only if their page geometry stays reproducible. Retention and deletion must cover derived indexes and backups. A shared cache adds operational and confidentiality costs, so start with process-local reuse and measure the hit rate.

Before rollout, replay a synthetic filing-week mix with hot and quiet tenants. Measure baseline and burst latency, memory, publication lag, wait by firm and recovery time. Repeat with an unavailable OCR dependency, a killed worker and a restored backup. Verify zero cross-scope citations and one publication per digest under races. Use these results to revise the estimates before purchasing capacity.
