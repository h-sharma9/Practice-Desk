# Evaluation report

**All 26 automated checks passed with no skips or failures. The worker published 14 of the 15 supplied files. The intentionally damaged PDF failed at extraction and produced no searchable records.** [Download the formal report](Evaluation.pdf) · [Reviewer walkthrough](REVIEWER.md)

Tested source [`f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872`](https://github.com/h-sharma9/Practice-Desk/commit/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872). The full suite ran on Debian 13 with Python 3.12.14, SQLite 3.53.1, Tesseract 5.5.0 and Chromium 156. Ruff passed. The test run took 113.75 seconds in this environment. This duration covers the suite and does not measure user latency.

## Reproduce the results

Follow the [installation instructions](../README.md). Put the original synthetic folders 01 through 04 directly under `inputs/UBI_SDE_Dense_Demo_Fixtures/`. Leave the assignment and prompts outside those folders. Use default local settings including two worker slots. Run these commands from the repository root.

```sh
python -m pytest -q
python docs/check_evidence.py
python -m ruff check desk tests tools run.py container_init.py
```

Run a single check with `python -m pytest -q tests/test_desk.py::test_recovery` or substitute the file and function linked below. Each run creates isolated data and replaces the private `work/latest.json`. Run the entire suite before checking aggregate counts. Without the private fixtures use `python -m pytest -q tests/test_portable.py`. T23 to T26 run without them. A skipped fixture check is unverified.

## Independent source audit

The [read-only checker](check_evidence.py) selects the most recently modified integration test database under `work/checks-*/` or accepts its path as an argument. It matches the 15 original files by workspace and SHA-256, compares line and passage multisets and resolves source objects. The quote count spans every stored integration message, including generated documents and repeated questions. It excludes the separate browser and portable databases.

| Evidence checked | Count | What the check verifies |
|---|---:|---|
| Ready files | 14 of 15 | One scoped job for each original file digest |
| Pages and lines | 48 and 1,209 | Page order, line addresses, boxes and FTS text |
| Non-null fields | 89 | Source reference for each populated field |
| Table rows | 476 | Row anchors in the extracted pages |
| Review warnings | 53 | Line or whole-page source for each warning |
| Answer quotations | 242 | Exact quote, document, client, firm and filter |

The standalone timber PNG produced “kold for review” in a flagged handwritten note. The source checks verify traceability. They cannot prove that every character or cell is correct. The next improvement is a correction history that retains the original reading, evidence, reviewer and revised value.

## Container and hosting

**Stock build blocked in this environment.** The stock Docker build stopped at pip because the build environment did not trust the local proxy certificate. A temporary build copy mounted the trusted CA bundle during installation. With this adjustment, the Python processes ran as UID 10001 and all ten demo files were Ready. The reviewer checks passed before and after a restart on the same volume. The temporary copy only mounted the bundle as a BuildKit secret and set pip’s certificate path for installation. The repository Dockerfile is unchanged. The local service used loopback HTTP, an isolated volume and `tools/review.py --fixtures` followed by `--check-only` for the same origin. See the [deployment checks](../README.md) for the commands. Public Railway access, production throughput and broad OCR accuracy remain unverified.

## Reading the checks

Each ID links to the exact test definition in the tested revision. Results combine the recorded observation and the assertions that completed in that run. A PASS for a failure case means the expected failure occurred safely. No automated check failed. The container build is a separate operational check.

### Browser and invoice checks

| ID and result | Input | Expected | Observed and evidence |
|---|---|---|---|
| [T01](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_browser.py#L19) **PASS** | **Browser workflow.** Sign in, upload a batch, inspect a citation, export JSON, switch clients, restart, then create a practice and member at mobile width. | Keep the correct supplier and source page in each scope. Preserve history across restart. | Chromium showed Northforge Steelworks, 30 rows and the highlighted page. Meridian showed Rivetlane. Restart and mobile checks passed with no recorded page errors. |
| [T02](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L111) **PASS** | **Invoice rows and totals.** Open all three Juniper invoices, including both timber pages. | Keep 30, 24 and 14 items. Flag only the timber total as out of balance. | Steel, timber and footwear showed INR 112,406.80, 273,877.48 and 432,575.02. Row counts matched. Timber was INR 75.00 high. The scan showed 05DEMOX0205T1ZX on both pages. |
| [T03](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L140) **PASS** | **Combined printed total.** Ask twice for all three suppliers’ totals including GST, then narrow to timber. | Add final amounts once and cite each. Keep the discrepancy visible. Exclude other bills under a filter. | INR 818,859.30 with citations to pages 2, 2 and 1. Timber computed to INR 273,802.48. Cache changed from MISS to HIT. Timber alone gave a count warning. |
| [T04](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L194) **PASS** | **Tax versus gross amounts.** Ask for the gross total, GST only, value before GST and GST on CT-205. | Separate final amounts, taxable bases and tax lines. | The four INR figures were 818,859.30, 124,899.30, 693,885.00 and 41,766.48. GST evidence cited IGST lines. The CT-205 tax answer excluded its gross amount. |
| [T05](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L214) **PASS** | **Unsafe sums.** Use generated USD bills, a credit, mixed currencies, repeated invoice numbers and a missing total. | Exclude credits and withhold unreliable aggregates. | USD 10.31 combined and USD 0.30 for Tern Forge. The mixed, suspicious duplicate and incomplete sets produced no combined figure. |

### Evidence and document structure

| ID and result | Input | Expected | Observed and evidence |
|---|---|---|---|
| [T06](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L259) **PASS** | **Seller and manufacturer.** Ask the product and GSTIN questions in Juniper and Meridian, then restrict Meridian to the bill. | Distinguish the supplier from the maker. Require registration evidence for the maker’s GSTIN. | Northforge, Cedarline and Dockstep matched Juniper. Rivetlane supplied Meridian. Arcbeam Rolling Works was the maker. Its registration supplied 05DEMOX0105A1ZX. Bill-only scope withheld it. |
| [T07](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L298) **PASS** | **Credit and register.** Inspect the Meridian credit and all seven register pages. | Retain the original reference, negative amounts, repeated tax lines and amendments. | The credit cited RM-071 and printed -2,102.76. The register preserved rows 1 to 173, with 21 negative credit rows and 20 amendment rows. |
| [T08](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L319) **PASS** | **Specific deadline and abstention.** Ask about delayed temperature-controlled shipments with all files, notice only and agreement only. Ask who is mayor of Lima. | Show the specific exception and the general rule. Leave unsupported questions unanswered. | Clause 13.2 on page 13 gave 14 calendar days after the scheduled delivery date. It overrides clause 1.2 on page 1. The notice supplied no period. The Lima question yielded no answer parts. |
| [T09](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L347) **PASS** | **Handwritten receiving log.** Open Cedar’s mixed packet and read the second page in row order. | Use native text on the cover, OCR on the log and flag the illegible mark. | All 14 counts matched in order. Rows 6, 9 and 14 required review. Row 4 said count check. Row 9 retained “not invoice”. The mark was flagged. |
| [T10](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L364) **PASS** | **Text and PNG arithmetic.** Compare JT-2026-014 with the QP-2026-031 scan in the recovery folder. | Balance the first bill and preserve the second bill’s printed mismatch and uncertain handwriting. | Three rows totalled 11,590 plus 300 handling for 11,890. The PNG printed 3,250 against 3,240 in rows. The 10 difference, “Recheck freight” and an illegible mark were visible. |

### Access and search freshness

| ID and result | Input | Expected | Observed and evidence |
|---|---|---|---|
| [T11](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L402) **PASS** | **Rotated evidence.** Process the standalone timber PNG and sideways JPEG and open the GSTIN crop. | Store two IDs, preserve 16 rows in each and map the rotated result back to its original. | Both returned 05DEMOX0205T1ZX. The JPEG required a 90-degree clockwise turn and the original crop was vertical. The PNG had no final total and reconciliation stayed incomplete. |
| [T12](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L430) **PASS** | **Damaged PDF.** Upload the supplied 59-byte truncated PDF and retry it from the same job. | Fail at extraction without an export or version increase. | The job failed with re-export guidance, JSON returned 404 and retry failed safely. The four valid recovery documents kept the workspace at version 4. |
| [T13](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L448) **PASS** | **Simultaneous sessions.** Ask the steel question in two clients. Open copied links as an unassigned member and a different firm’s admin. | Return separate suppliers. Deny both unauthorised sessions and enforce client restrictions. | Juniper returned Northforge and Meridian returned Rivetlane. All 18 GET probes and the denied questions and retries returned 404. The assigned client could view a page but could not download JSON or originals. |
| [T14](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L505) **PASS** | **Signup and revocation.** Create a same-named firm. Grant access, ask twice, revoke and re-grant. | Keep firms separate and stop cached answers from bypassing revocation. | The sequence was MISS, HIT, 404, MISS. Missing CSRF returned 403. A foreign assignment returned 409 and assigning two clients to a client login returned 400. |
| [T15](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L546) **PASS** | **Publication and scope.** Use a generated invoice with reordered columns. Queue two firms and replace the bytes under the same filename. | Isolate document IDs and hide pending data. Preserve printed zero and a missing unit. | The cache sequence was MISS, HIT, MISS, MISS. Frost Vale remained searchable. Orchid appeared only after publication. A zero amount stayed 0.00 and its missing unit stayed null. |

### Recovery and input boundaries

| ID and result | Input | Expected | Observed and evidence |
|---|---|---|---|
| [T16](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L595) **PASS** | **Atomic index rollback.** In a test, raise an error after the first passage insert, inspect the job, then advance its retry deadline. | Roll back the partial index. Publish one version on retry. | The job returned to Queued at indexing with zero passages and version 0. Attempt 2 reached Ready with one matching Bronze line and version 1. Retrying Ready returned 409. |
| [T17](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L638) **PASS** | **Abandoned work.** Expire a worker lease, reclaim it in another process and simulate a persistent outage on a second file. | Reject the old publisher and stop automatic retries after three attempts. | The new process published once. The stale lease could not publish. The second job reached Failed after three attempts. The original Ready version remained 1. |
| [T18](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L670) **PASS** | **Concurrent uploads.** Send eight identical PDFs under different names. Race two new files at 49 PDFs. | Create one initial job, enforce 50 slots and allow duplicates and PNGs at capacity. | One unique ID was returned for all eight. The final competing requests returned 202 and 400. The count stopped at 50. A duplicate and an image were still accepted. |
| [T19](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L703) **PASS** | **Legal identity and references.** Look up Arcbeam by name with all files and with the distributor bill alone. Ask which invoice the credit references. | Keep the seller’s identifier separate from the maker’s. Resolve the original invoice. | The registration returned 05DEMOX0105A1ZX. The bill alone withheld the maker’s GSTIN. The credit cited RM-071. The MVW-0514 search returned three parts. |
| [T20](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L725) **PASS** | **Invalid files in a batch.** Send an encrypted PDF, a truncated PNG, a file one byte over the cap and a valid PDF with a path-like name. | Reject invalid data without stopping later work. | Two files failed at extraction. The size check returned 400. The valid file became safe.pdf and published version 1. |

### Retrieval and service checks

| ID and result | Input | Expected | Observed and evidence |
|---|---|---|---|
| [T21](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L752) **PASS** | **Conflicting deadlines.** Upload the generated LQ-301 contract and amendment. Ask for the cancellation deadline. | Cite the earlier and replacement terms and identify the amendment. | The answer showed 9 and 6 working days from separate documents and marked the amended wording for comparison. |
| [T22](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_desk.py#L771) **PASS** | **Search during live OCR.** Ask for the receipt-roll supplier before, during and after PNG processing. Query an existing bill and a second firm during OCR. | Keep old evidence available and hide new evidence until Ready. | MISS, HIT, MISS. Northbay Supplies and the other firm’s 14-day rule remained available. Export returned 404 during processing. Quartz Paper Co. appeared after publication. |
| [T23](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_portable.py#L37) **PASS** | **Temporary practice expiry.** Create a 30-day review practice and advance its database expiry into the past. | Deny both the open session and a fresh login. | Both the account listing and subsequent authentication returned 401. |
| [T24](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_portable.py#L55) **PASS** | **Worker readiness.** Require the heartbeat and check health with a missing, current and stale timestamp. | Report healthy only with a fresh heartbeat. | The three HTTP statuses were 503, 200 and 503. |
| [T25](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_portable.py#L68) **PASS** | **Authentication limit.** Set the process budget to one authentication per minute. Try another email immediately. | Throttle the second attempt and provide a delay. | The second request returned 429 with a Retry-After value of 60 seconds. |
| [T26](https://github.com/h-sharma9/Practice-Desk/blob/f339db1b8fc66e2bf6fcb8e2e28bdbe1f393d872/tests/test_portable.py#L82) **PASS** | **Public checkout without fixtures.** Generate a Bay Supply invoice, submit the same bytes twice, then ask before and after publishing. | Use one ID, return USD 15.40 when Ready and deny cross-firm history and chat. | The cited bill showed 14.00 plus 1.40 tax. Cache values were MISS, MISS, HIT. A separate signup got 404 for both operations. |

## Test selectors

| ID | File | Test function |
|---|---|---|
| T01 | [tests/test_browser.py](../tests/test_browser.py) | `test_chromium` |
| T02 | [tests/test_desk.py](../tests/test_desk.py) | `test_invoices` |
| T03 | [tests/test_desk.py](../tests/test_desk.py) | `test_supplier_invoice_totals` |
| T04 | [tests/test_desk.py](../tests/test_desk.py) | `test_tax_and_printed_amounts` |
| T05 | [tests/test_desk.py](../tests/test_desk.py) | `test_safe_invoice_sums` |
| T06 | [tests/test_desk.py](../tests/test_desk.py) | `test_parties` |
| T07 | [tests/test_desk.py](../tests/test_desk.py) | `test_credit_register` |
| T08 | [tests/test_desk.py](../tests/test_desk.py) | `test_deadline` |
| T09 | [tests/test_desk.py](../tests/test_desk.py) | `test_mixed` |
| T10 | [tests/test_desk.py](../tests/test_desk.py) | `test_ocr` |
| T11 | [tests/test_desk.py](../tests/test_desk.py) | `test_rotation` |
| T12 | [tests/test_desk.py](../tests/test_desk.py) | `test_broken` |
| T13 | [tests/test_desk.py](../tests/test_desk.py) | `test_isolation` |
| T14 | [tests/test_desk.py](../tests/test_desk.py) | `test_accounts` |
| T15 | [tests/test_desk.py](../tests/test_desk.py) | `test_cache_and_processing` |
| T16 | [tests/test_desk.py](../tests/test_desk.py) | `test_recovery` |
| T17 | [tests/test_desk.py](../tests/test_desk.py) | `test_restart_and_limit` |
| T18 | [tests/test_desk.py](../tests/test_desk.py) | `test_upload_boundaries` |
| T19 | [tests/test_desk.py](../tests/test_desk.py) | `test_legal_name_and_reference` |
| T20 | [tests/test_desk.py](../tests/test_desk.py) | `test_bad_input_isolation` |
| T21 | [tests/test_desk.py](../tests/test_desk.py) | `test_amended_terms` |
| T22 | [tests/test_desk.py](../tests/test_desk.py) | `test_live_ingestion` |
| T23 | [tests/test_portable.py](../tests/test_portable.py) | `test_expiring_review` |
| T24 | [tests/test_portable.py](../tests/test_portable.py) | `test_service_health` |
| T25 | [tests/test_portable.py](../tests/test_portable.py) | `test_throttle` |
| T26 | [tests/test_portable.py](../tests/test_portable.py) | `test_generated_checkout` |
