# Practice Desk low level design

The job ID is also the document ID. The client version identifies the searchable snapshot. The user epoch identifies the current set of grants. Together these values let the server check whether an answer still belongs to the requester when it saves a message.

[HTTP contracts and examples](API.md) · [Extraction and retrieval algorithms](Evidence.md) · [High level design](../HLD/README.md) · [Evaluation](../docs/EVALUATION.md)

## 1. Data model

![Relationships between nine application tables including the FTS virtual table](diagrams/model.png)

[Editable ER diagram](diagrams/model.mmd) · [Authoritative DDL](../desk/schema.sql). The diagram shows selected columns. The dashed link to passages is logical. FTS5 creates additional internal tables. The following inventory covers all application columns.

| Table | Columns and types | Constraints and purpose |
|---|---|---|
| `firms` | TEXT id, name. REAL last_run. | PK id. Name can repeat. last_run starts at 0 for scheduling. |
| `review_firms` | TEXT firm. REAL expires. | PK firm references firms.id. Optional one-to-one expiry in Unix seconds. |
| `users` | TEXT id, firm, email, password, role. INTEGER epoch. | PK id. FK firm. UNIQUE(id, firm). Email is globally unique with NOCASE. Role checked against admin, accountant and client. Epoch starts at 0. |
| `sessions` | TEXT token, user, csrf. REAL expires. | PK token is a SHA-256 digest. User references users.id. The server stores the CSRF value and absolute expiry. |
| `clients` | TEXT id, firm, name. INTEGER version. | PK id. FK firm. UNIQUE(id, firm) and UNIQUE(firm, name) with NOCASE on name. Version starts at 0. |
| `grants` | TEXT user, client, firm. | PK(user, client). Composite FKs (user, firm) and (client, firm) reference users and clients. The application supplies both IDs and limits the client role to one workspace. |
| `jobs` | TEXT id, firm, client, name, sha, format, state, stage, lease, error, result, facts, published. REAL created, due. INTEGER attempts, pages, warnings. | PK id. FK (client, firm). UNIQUE(firm, client, sha). Lease, error, counts, payloads and published pointer may be null. State and stage transitions are enforced by code. |
| `messages` | INTEGER id. TEXT firm, client, user, thread, scope, query, answer. REAL created. | PK id. Same two composite FKs as grants. Scope is an empty string or document ID validated in the service. Answer stores a JSON snapshot, including the original cache status. |
| `passages` | FTS5 columns tenant, workspace, document, body, heading, context, source. | First five indexed, last two UNINDEXED. Tokenizer `unicode61 remove_diacritics 2`. The worker supplies the job association and the read side joins back to Ready jobs. |

The `schedule(state,due,firm)` index supports claiming. `conversation(user,client,thread,scope,id)` supports history. Foreign-key enforcement is enabled on each connection. [store.db](../desk/store.py) opens SQLite with a 10-second lock timeout, uses `BEGIN` for snapshots and `BEGIN IMMEDIATE` for writes, commits on success and closes the connection on exit. Closing an uncommitted transaction rolls it back. WAL lets readers use a committed snapshot while another connection writes. Writers still serialise, including uploads that hold the lock during file I/O.

The schema permits a nullable user or client in the ordinary SQLite composite primary key of grants. The service supplies non-null IDs. Some invariants, including one grant per client user and valid document state transitions, depend on the application. An independent database writer would need to preserve them.

### Files and durable identifiers

- `DESK_DATA/desk.sqlite` holds the database. Keep associated WAL state with a live database or take a consistent backup while stopped.
- `uploads/{id}/original` contains the accepted bytes, created exclusively, flushed and fsynced. Random 16-byte IDs are encoded as 32 hexadecimal characters. Sanitised names are display metadata only.
- `uploads/{id}/{lease}/{page}.jpg` holds staged page renders. Only `jobs.published` selects the directory a Ready read can use. Neither path is under the static mount.
- `worker.alive` is a liveness timestamp. Local demo seeding can create a private credential manifest. Neither belongs in Git, images or public logs.

## 2. Authentication and authorisation

![Decision flow for client workspace access and the second check before saving a message](diagrams/access.png)

[Editable access diagram](diagrams/access.mmd) · [HTTP handlers](../desk/web.py). The diagram starts after middleware and payload validation. A missing CSRF header or cross-site POST can fail before session lookup.

1. `GET /login` creates a 30-minute entry cookie and renders the matching CSRF meta tag. `POST /auth` compares them. An omitted firm authenticates an existing identity. Providing a firm creates a new practice even when another firm uses that display name.
2. Passwords use scrypt with a random 16-byte salt, N = 32,768, r = 8 and p = 2, a 64 MiB maxmem setting and three hashing slots. Unknown emails use a dummy hash. The random session cookie uses 32 bytes of entropy. The database keeps its SHA-256 digest. Session expiry is 43,200 seconds. The authenticated page supplies the new CSRF value.
3. `identity` joins sessions, users and firms. It checks expiry, including optional review expiry, compares CSRF on writes and can require admin. `allowed` requires the client to belong to the session firm and either an admin role or a matching grant. `document` adds document ID, client, firm, optional staff restriction and normally Ready state.
4. `assign` replaces grants in one transaction and increments the user's epoch. A foreign-firm client fails the composite FK. Revocation blocks the next check. Re-granting generates a new cache key. A grant change does not delete historical messages.
5. `ask` calls `selection` before retrieval and again inside the history write. A revoked grant fails normally. A changed epoch or client version with continuing access returns 409. If both still match, the answer is stored and returned.

| Operation | Firm admin | Assigned accountant | Assigned client |
|---|---|---|---|
| Create client, list members or replace grants | Own firm | No | No |
| Select client, list jobs and upload | Any own client | Granted clients | One granted client |
| Ask, see own history, open Ready JPEGs and crops | Yes | Yes | Yes |
| Inspect full extraction, JSON or original file | Yes | Yes | No |
| Retry Failed jobs | Yes | Yes | No |

There is no public file URL. A restricted client can request any Ready page or crop in the assigned workspace. The client UI opens a full page in a dialog. The highlighted inspection route requires staff. An unauthorised direct link returns a generic 404. A missing or expired API session returns 401.

## 3. Upload and publication

![Upload-to-search sequence showing deduplication, worker publication and revalidation](diagrams/sequence.png)

[Editable sequence diagram](diagrams/sequence.mmd). The sequence shows successful responses. Exceptions, retry branches and snapshot changes are described below.

**Admission.** The browser sends a sequential batch of individual multipart requests. FastAPI verifies access before reading up to 24 MiB plus one byte from the parsed file and rechecks inside the writer. The service removes directory components, substitutes unsafe characters, trims dots and spaces, keeps the last 160 characters, maps jpg to jpeg and compares the extension with the signature. It hashes original bytes with SHA-256.

**Duplicate and quota ordering.** The transaction checks `(firm, client, sha)` before testing free space or PDF count. A match returns its original ID and state with `duplicate=true`. Concurrent identical requests serialise, with a uniqueness constraint as a second defence. Changed bytes under the same name create a new job. Another client can store the same bytes independently. A 51st distinct PDF fails even if an earlier PDF failed processing. The quota counts only PDFs. There is no separate image-count limit.

**Publication.** The child first stages page files outside the database. On successful extraction it updates the stage to indexing only with a current lease. `publish` checks the job ID, lease, Processing state and unexpired due time inside a write transaction. It inserts all FTS records and stores the complete extraction, compact facts, counts, published lease and Ready state, clears the active lease, and increments the owning client version. Until commit the previous dataset remains the only searchable snapshot. A failed transaction exposes no partial FTS result. Reprocessing can repeat computation, while the lease and transaction protect the publication.

## 4. Scheduling and recovery

![Durable job states, automatic recovery and staff retry](diagrams/jobs.png)

[Editable state diagram](diagrams/jobs.mmd) · [Worker implementation](../desk/worker.py)

| Event | Guard and mutation | What the reviewer sees |
|---|---|---|
| Accept | Insert Queued, extraction, attempts 0, due 0. | ID immediately after persistence. |
| Claim | Recover expired leases, check global slots, then select a due job from a firm with no Processing job. Order by firms.last_run, jobs.due, jobs.created. Update last_run, increment attempts, clear errors and set a fresh lease expiring in 185 seconds. | Processing, extraction, attempt number. |
| Extract | Write per-attempt images and JSON in memory. Set indexing only if the lease is current. | Processing, indexing may be shorter than a polling cycle. |
| Publish | All DB changes commit together. Set stage complete and published to the winning lease. | Ready, page and warning counts. |
| Transient failure | Update only the matching Processing lease. Clear lease. Retain stage and error. After attempt 1 delay 2 seconds, after 2 delay 4 seconds. | Queued with last error, then a new attempt from extraction. |
| Expired lease | On claim, clear expired Processing leases. Requeue immediately if fewer than three attempts, otherwise fail. A stale child cannot publish over the new one. | Worker interruption message until next claim or retry. |
| Permanent Invalid or exhausted attempts | Stop the automatic loop and preserve the error. | Failed with extraction or indexing stage. |
| Manual staff retry | Only Failed is eligible. Reset attempts, due and error, return to extraction on the same ID. | Queued. A retry of any other state returns 409. |

[run.py](../run.py) monitors the supervisor and starts it again after exit while the app runs. The supervisor checks its parent, polls about every 0.4 seconds and refreshes its heartbeat about every 5 seconds. Local concurrency defaults to two total, Docker to one. Both allow only one active job per firm. The process group is killed at the 180-second attempt timeout. Workers use a 3 GiB virtual address cap and restrict native thread counts. Ordinary unsuccessful processing cleans the staged attempt directory. A hard kill or a failed insert after file creation can leave unreachable files.

**Reproduction.** Run `python -m pytest -q tests/test_desk.py -k "recovery or restart_and_limit or live_ingestion"` with the private fixtures available. The fault test raises after one FTS insert and advances the retry deadline inside its isolated database. The restart test expires a lease and launches a new interpreter. Neither test creates an operational fault-injection endpoint. For a damaged original, upload corrected bytes. Retrying identical invalid content repeats the failure.
