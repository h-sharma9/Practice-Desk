# Reviewer demonstration guide

The five demonstrations below correspond to the assignment's page 3. Use only the supplied fictional material or authorised synthetic examples. A clean workspace makes it easy to see when an answer first becomes available. Keep browser profiles separate because one session cookie represents one identity.

## Set up once

For an already provisioned service, use the temporary logins supplied privately. For a local run, follow the [README](../README.md), activate the Python environment and place the four numbered folders under `inputs/UBI_SDE_Dense_Demo_Fixtures/`.

```sh
export DESK_DATA="$PWD/work/walkthrough-$(date +%s)"
python -m desk.demo --fixtures
python run.py
```

Use the local private manifest in that data directory. Wait for 3 Ready documents in Juniper, 4 in Meridian and 3 in Cedar. Keep folder 04 separate. The role names here refer to manifest entries. Never show the manifest on screen.

| Session | Practice | Access and purpose |
|---|---|---|
| owner | Alder Accounting | Admin. Create two fresh clients named Inspection and Recovery for demos 1 and 3. |
| staff | Alder Accounting | Accountant assigned to Juniper Transit and Meridian Venue Works. Use Meridian for comparison. |
| juniper | Alder Accounting | Restricted client. Use Juniper chat and page citations. |
| unassigned | Alder Accounting | Accountant without grants. Use for the same-firm denial. |
| partner | Birch Advisory | Admin. Use for a cross-firm denial and Cedar questions. |
| cedar | Birch Advisory | Assigned Cedar accountant. Use for agreement inspection during another firm's upload. |

To demonstrate onboarding separately, choose **Create a practice** with a fresh address. Create a client, open **Team & access**, add an accountant and select that workspace. Sign in separately, then remove the grant with **Edit access**. Reopening the link should fail. Keep these changes separate from the prepared demo accounts.

## 1. Compare selectable text and scans

1. As owner choose **Inspection**, then **Upload files**. In folder 04 select `01_text_invoice_OCR_And_Recovery.pdf` and `03_scanned_invoice_OCR_And_Recovery.png`. Close the dialog after both have been accepted. Follow the two statuses under **Documents**.
2. Inspect JT-2026-014. In **Tables** show three rows. In **Overview** compare INR 11,590.00 plus handling of 300.00 with the amount due of 11,890.00. Open the source next to the total and compare with page 1.
3. Inspect QP-2026-031. Point out the INR 3,240.00 row sum and INR 3,250.00 printed amount. **Review** shows the 10.00 difference, “Recheck freight” and an illegible mark. Open **Text** and **Download JSON**. Show the line source and original page together.
4. Switch to Juniper's timber scan. Inspect its page 2 final total of INR 273,877.48 and the INR 75.00 mismatch. The note requests freight review. It does not establish the reason for the difference.

**Evidence** · [T02, T09, T10 and T11](EVALUATION.md). The separate timber PNG and sideways JPEG have different bytes. They are unsuitable for an exact-repeat demonstration.

## 2. Locate an exception and demonstrate abstention

As cedar select **Cedar Fulfilment**, **Ask documents**, **All ready documents**. Ask the following question.

> What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?

Expand the quotations. Open Schedule C, **clause 13.2 on page 13** of the 24-page agreement. A remedy request must be received within **14 calendar days after the scheduled delivery date**. Compare the explicit override with the general **30-day** rule in clause 1.2 on page 1. Open the notice separately on page 1. It supplies no independent period.

Repeat with the notice alone. It cannot establish the interval. With the agreement alone, both contract clauses remain available. Return to all Ready files and ask “What is the deadline for aircraft engine insurance?” Expect “Not found in the indexed documents”. [T08 and T21](EVALUATION.md) cover this distinction and an amendment example.

## 3. Search while work runs and recover from a bad file

1. As owner select the empty **Recovery** workspace. Initially upload only the text invoice from demo 1. Once Ready, ask “Who supplied dock labels?” Expect Northbay Supplies. Ask “Who supplied receipt rolls?” before uploading the PNG. An unsupported result is expected.
2. Open a second tab in this same session for **Documents**. Upload the folder 04 PNG. During Processing ask both questions again in chat. The existing supplier stays available. The new supplier stays absent until Ready. Have the Birch session ask the Cedar question during the same upload for demo 5.
3. After Ready, ask the receipt-roll question again. Quartz Paper Co. appears with its source. Repeat the same question for a HIT. Upload the **same original PNG bytes** again. The dialog reports “Already uploaded”. There are still two documents and one matching invoice.
4. Add the folder 04 damaged PDF and the rotated JPEG. The damaged file fails at extraction. The JPEG can still reach Ready. Inspect the error and query a prior document again. A manual retry of corrupt bytes fails safely. A repaired document requires new bytes.
5. For a successful retry, run `python -m pytest -q tests/test_desk.py::test_recovery` in an isolated local checkout. The test interrupts the first index write, confirms no partial results and obtains a single complete publication on attempt 2.

The UI polls every 2.5 seconds and can miss a short state. For a repeatable concurrency check use `python -m pytest -q tests/test_desk.py::test_live_ingestion`. It confirms Processing before and after the concurrent questions. If repeating by hand, use a fresh workspace. An exact duplicate cannot trigger new OCR. See [T12, T15–T18 and T22](EVALUATION.md).

## 4. Show evaluation and actual cache reuse

Open the [formal evaluation](Evaluation.pdf) and [test selectors](EVALUATION.md). The quick review set is T02 for extraction, T06 for party identity, T08 for the specific clause, T13 for access, T16 for rollback, T18 for races and T22 for live ingestion.

With a fresh user and scope, ask “Who supplied steel?” twice in Juniper. A cold computation shows **Cache MISS** and the repeat shows **Cache HIT**. If already warm, select a previously unused document scope or use another eligible user. A new chat alone does not force a miss.

The cache holds at most 128 answers for 300 seconds per process. The key includes engine revision, firm, user, role, grant revision, client, index version, document filter and normalised query. A newly Ready file changes the version. Revocation blocks access even on a hit. The badge on a saved message describes that historical request.

**Limitation to discuss.** Blue handwriting can be misread even when detected. The standalone timber PNG illustrates this. A correction workflow should preserve the source crop, original reading, reviewer identity and revision history.

## 5. Prove both access boundaries

Use separate browser profiles or independent browser contexts. Ordinary tabs and some private windows share cookies.

| Action | Expected observation |
|---|---|
| Ask “Who supplied steel?” as juniper in Juniper and staff in Meridian. | Northforge Steelworks in Juniper, Rivetlane Metals Distribution in Meridian. Each opens its own bill. |
| As staff switch clients and open a new thread. Switch between all files and one file. | No other user's messages or previous client's transcript. Returning to an old scope can restore that scope's history. |
| As owner copy the Juniper workspace link. Open it as unassigned and as partner. Repeat with the same page URL under `/api/c/{cid}/d/{did}/page/1`. | Both identities receive 404 on both resources. Confirm the copied URL works as the owner first. |
| As juniper open a page citation and try the same document's `/json` and `/original` APIs. | Page allowed, export and original denied. Meridian remains unavailable. |
| During Alder's new OCR upload in demo 3, ask in Birch “What is the claim deadline for a late chilled shipment?” | The existing 14-day answer remains available. T22 checks the timing directly. |

Finish in Meridian with “Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?” The bill names Rivetlane Metals Distribution and Arcbeam Rolling Works in separate roles. The scanned registration gives **05DEMOX0105A1ZX** and trade name **Arcbeam Industrial Steel**. Restricting to the bill alone must withhold the manufacturer's GSTIN. The distributor's ID is a different fact.

Sign out of each session when finished. Keep all credentials and screenshots of account creation out of shared materials.
