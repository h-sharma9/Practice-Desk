# From a page to a cited answer

[Data model and jobs](README.md) · [Output examples](API.md) · [Repeatable checks](../docs/EVALUATION.md)

## 1. Route each page by its contents

[extract.py](../desk/extract.py) opens the stored bytes in an attempt process. It rejects encrypted PDFs, files outside 1 to 60 pages, invalid geometry and documents without any readable word character. Single PNG and JPEG inputs must decode as the declared type with one frame. The raster check allows at most 18 million pixels, with each side between 8 and 12,000 pixels. Standalone images undergo EXIF transposition. A blank page in an otherwise legible document gets a whole-page warning.

| Input | Extraction path | Evidence preserved |
|---|---|---|
| Selectable text | PyMuPDF reads spans, combines wrapped prose, keeps parallel cells and merges disjoint blocks at a common vertical position within 0.003 of page height. | Rotated page geometry, ordered cells, text and block bounds. |
| Mixed PDF | Consider embedded images covering at least 2.5% of the page. Check their dimensions. If no native lines or more than 12 regions, scan the full page. Suppress scanned lines whose centre falls inside a native block. | Native text takes priority. Surviving lines are ordered by page position on mixed pages. |
| Full-page scan | Ordinarily render at up to 4× with a long side target of 1,684 px for OCR or 1,550 px for native-only pages. An eligible single full-page image can be used directly. Limit the OCR region thumbnail to 2,600 px per side. | Store the page as JPEG before deskew, with region, rotation and angle in the OCR metadata. |
| Dense table | Map recognised headers to semantic keys. Preserve raw headers, cells, row order and row anchors. Match continuation billing rows by width and a numeric final cell. | Repeated register lines remain distinct. An unaligned numeric billing row triggers a warning. |

## 2. OCR and review rules

[ocr.py](../desk/ocr.py) uses Tesseract orientation detection, then OpenCV Canny edges and near-horizontal Hough segments. The median slope determines an affine deskew. An unusable orientation result leaves the turn at zero. A command timeout can still fail the attempt.

1. Separate sparse blue strokes from dark design blocks using colour differences, morphology and contour filters. RapidOCR runs locally through ONNX Runtime. It can refine crowded regions with a detector and try alternative crops. Recognition considers up to 200 ink crops per scan call. A reading below 0.78 or without alphanumerics becomes an illegible marker. Wide, uncertain phrases can be truncated with an unclear marker.
2. Mask ink regions and invert qualifying dark headings. Tesseract reads printed words as TSV with page segmentation mode 6, scaling to at most 2× and a target long edge of 2,650 px. Mode 11 can recover a missed title. Form bands by vertical midpoint, then cells by spacing. Keep printed and ink groups separate.
3. For certain GSTIN and quantity candidates, require two agreeing recognitions above 0.90 with the expected shape before replacing the printed reading. A scan still needs review. These confidence rules are heuristics, with no calibrated probability guarantee.
4. [accounting.py](../desk/accounting.py) flags each ink line, illegible marks, printed lines below 0.50 confidence and scanned tax identifiers. A warning is an invitation to inspect the original. A missed region may produce no warning. One observed standalone timber image read “kold” in the note. The source crop is the authority for ambiguous handwriting.

### Coordinate mapping

A source contains `document`, one-based `page`, one-based `line`, `box` and `anchor`. Text is joined with a vertical bar separator. The anchor is its first 220 characters. Whole-page warnings use line 0. Values, rows, notes and warnings retain references. Derived totals carry operand sources.

- Native bounds pass through the PDF rotation matrix, then divide by displayed width and height. OCR applies the inverse deskew matrix to all four corners, normalises them, undoes each 90-degree turn using `(x,y) → (y,1−x)`, and takes the clipped enclosing rectangle.
- For a region `[L,T,R,B]`, map each local point to `[L+x(R−L), T+y(B−T)]` on the displayed page. Both line and cell boxes use that transform.
- Staff links open `/c/{cid}/view/{did}?page={p}&line={n}`. The viewer uses an SVG unit square. Its rectangle starts at left and top with width right minus left and height bottom minus top. For a crop, the API multiplies by rendition dimensions, truncates to integers, pads by nine pixels on each edge and clips to the page. A missing or zero crop returns the full JPEG.
- The sideways timber JPEG in T11 needed a 90-degree clockwise reading rotation. Its GSTIN line maps to `[0.1504,0.27943,0.1655,0.94222]` in the original view. The crop is taller than it is wide.

## 3. Accounting and financial calculations

Classify from the opening lines, checking register, credit, registration and invoice patterns before agreement and notice rules. For billing or registration, inspect the first 26 lines of each page for labelled parties, adjacent values, identifiers, dates and currency. Keep seller, buyer, maker, registrant and trade name separate. Preserve the first reading and alternatives for selected conflicting fields. Date parsing normalises supported unambiguous formats and keeps unrecognised strings.

Rows use the recognised header order. The parser preserves missing amounts as null, signed adjustments as decimal strings and printed zero as zero. A mismatch between quantity times price and row amount triggers a warning. Reconciliation uses the extracted amount. It never silently fills in a missing row from a balancing figure.

| Calculation | Inputs and rule |
|---|---|
| Invoice export | Sum complete item amounts, then add signed charges. Discounts and credits are negative. Compare the row sum with the stated subtotal and warn on disagreement. |
| Difference | Printed final total minus computed amount. Zero means balanced. Nonzero means mismatch. Missing rows or final total, incomplete alignment, conflicting totals or ambiguous tax summary plus components can prevent a complete result. |
| Chat summary | [totals.py](../desk/totals.py) selects matching Ready invoices, excluding credit notes and registers. Separately identify printed total, pre-tax subtotal and tax-only questions. Use cited subtotals and charges for the supporting arithmetic. Never infer tax as a residual. |
| Combined figure | Use Decimal and each matching printed amount once. Withhold the aggregate for mixed or absent currencies, incomplete operands, requested count mismatch, conflicting key details or a repeated case-folded vendor and nonempty invoice number pair. Show supportable individual values. |

**Juniper example.** Timber has INR 232,036.00 in taxable value and INR 41,766.48 IGST, giving INR 273,802.48. Its printed total is INR 273,877.48. The positive difference is INR 75.00. The three printed invoices sum to INR 818,859.30. The three subtotals plus GST give INR 693,885.00 + 124,899.30 = 818,784.30. The freight note requests review. It does not establish why the difference exists.

## 4. Index, rank and assemble

[worker.passages](../desk/worker.py) emits one record per line with firm, client, document, body, heading, surrounding context and serialised source. A page begins with the first line truncated to 160 characters as heading. Numbered sections, clauses and table headers update the context. The neighbouring lines contribute up to 240 characters each. Published facts include kind, fields and reference-like tokens from the first 250 characters of the opening transcription.

[search.py](../desk/search.py) loads compact facts from authorised Ready jobs. The retrieval path uses these checks.

1. Case-fold and collapse whitespace, normalise the plurals of GSTIN and total, tokenise words and remove stop words. Expand groups such as timber and lumber, shoes and footwear, or remedy and claim. Other terms receive a simple plural variant.
2. Combine the tenant and workspace terms, plus an optional document term, with up to 90 sorted unique variants in the body and heading. Join passages to jobs and require the same firm, client, optional scope and Ready state. Order by ascending FTS5 BM25 with column weights 0, 0, 0, 1, 0.35. Return at most 160 candidates. The scope columns filter without contributing to the score.
3. Dispatch in order to deadline, credit reference, invoice arithmetic, party, direct field or general search. General queries require qualifying terms and any supplied composite identifiers, then return up to six distinct bodies. The engine has no general-purpose language model.
4. Party queries split into up to eight groups and consider up to twelve matching invoices per group. Product matches prefer item evidence. A named manufacturer joins a registration by case-folded legal-name equality. The bill's supplier GSTIN cannot stand in for a different manufacturer. If maker and vendor are explicitly identical the bill can supply that ID. An absent link yields missing evidence.
5. Deadline candidates need an explicit duration and relevant qualifiers. Scores count matching body terms, add three for override wording and two for “within”. Show up to three focused candidates. For an explicit override, look for a general rule in the same document. When reference tokens are available, filter notices by shared references. Mark amendment wording for comparison. This heuristic cannot determine every contract's legal precedence.
6. A field citation resolves the serialised source under the same Ready scope and checks raw text inclusion and the anchor prefix. Claims require evidence. Duplicate source entries within a claim collapse. Return missing topics and “Not found in the indexed documents” when empty or partially supported. Opening evidence rechecks the request independently.

Cedar illustrates why the order matters. Schedule C clause 13.2 on page 13 gives 14 calendar days after the scheduled delivery date for receipt of a remedy request. Clause 1.2 on page 1 gives the 30-day general rule. The notice on page 1 points to the agreement. Notice-only scope cannot supply the period.

## 5. Reuse and invalidation

The in-process locked OrderedDict stores the assembled answer including evidence, missing topics and notes. A key in implementation order is

```text
("extractive-5", firm_id, user_id, role, user_epoch,
 client_id, client_version, document_scope_or_empty, normalised_query)
```

A valid hit moves the entry to the most recent position without extending the 300-second monotonic expiry. A miss inserts the computed result and evicts least recently used entries beyond 128. Even an unsupported answer can be reused. The handler adds HIT or MISS to the returned object. Separate workers or a process restart do not share cache state.

| Change | Consequence |
|---|---|
| New file queued, processing or failed | Ready set unchanged. Prior eligible answer remains valid. |
| Publication commits | Client version increases. An older cached answer becomes unreachable by the new key. |
| Grants replaced, user or role changes | Session and permission checks run first. A changed epoch, user or role selects a new key. Revocation denies access. |
| Document selection changes | Filter changes both key and history. A document must be Ready in that workspace. |
| New chat in the same scope | History changes, while a repeated independent question can reuse its result. |
| Engine or model changes | Bump the configuration identifier and restart. Rebuild persisted extractions and indexes if their meaning changed. The prototype has no automatic model fingerprint or migration tool. |

An in-flight question whose grant revision or version changes before the final write returns 409 if it remains authorised. The UI can ask again. Old transcript entries retain their original answers and cache labels.
