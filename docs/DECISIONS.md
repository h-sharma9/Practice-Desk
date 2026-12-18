# Implementation decisions

[System design](../HLD/README.md) · [Detailed algorithms](../LLD/Evidence.md) · [Evaluation](EVALUATION.md)

## Preserve the original and expose uncertainty

A selectable invoice already supplies text and geometry. PyMuPDF preserves these directly. OCR adds value on scans and embedded image regions, where OpenCV corrects orientation and separates blue ink for local recognition. Reading all pages through OCR would spend CPU and introduce errors in clean digital text. The trade-off is region selection. Small image annotations and unusual handwriting can be missed. A missing value stays null and ambiguous readings have review warnings where detected. The strongest next improvement is a correction record tied to the original crop.

## Keep accounting and retrieval explainable

The parser retains raw cells and maps common headings into fields. Decimal arithmetic compares printed amounts with rows and signed charges. The system leaves the printed figure intact when the numbers disagree. The chat summary uses cited final values once per matching invoice and separately displays its subtotal calculation. A credit note or register is a different kind of evidence.

FTS5 ranks small passages with their headings. The answer layer checks exact identifiers, distinguishes party roles and gives specific override language additional weight. This keeps supporting text and page links easy to inspect and avoids an external inference dependency. Bounded lexical rules can miss unfamiliar phrasing. A missing legal-name link or missing deadline warrants an explicit gap in the answer.

## Use one durable job and one publication boundary

Original bytes identify a duplicate only within a firm and client. One persistent job owns each document, and each attempt writes its own page directory. A lease prevents a superseded attempt from publishing. The final SQLite transaction commits passages, evidence, the page pointer and version together. This supports safe repeated computation and rollback after partial work. A hard kill can leave files requiring cleanup.

A local polling worker avoids a second durable queue for a one-host prototype. Timeouts, per-firm scheduling and a finite retry budget bound failures. SQLite serialises writes, and large OCR jobs can still consume shared CPU. A measured move to separate OCR, text and query pools is the next scale step.

## Treat permission changes as a search concern

Every workspace request derives its firm from the session and checks current grants before using any client identifier. The cache includes user, role, access revision, scope and index version. The final history write checks the snapshot again. This makes the second identical request cheap without extending access after revocation. The design accepts lower cache sharing and keeps prior messages as historical evidence.
