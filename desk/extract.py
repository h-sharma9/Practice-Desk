"""Page-level routing and source anchors."""

import io
import re
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageOps, UnidentifiedImageError

from .accounting import structure

MAX_PIXELS = 18000000
MAX_PAGES = 60


class Invalid(Exception):
    pass


def check(w, h):
    if w * h > MAX_PIXELS or max(w, h) > 12000 or min(w, h) < 8:
        raise Invalid("Image dimensions unsupported. Use up to 18 MP and 12,000 px per side.")


def native(page):
    output = []
    for block in page.get_text("dict", flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)["blocks"]:
        lines = block.get("lines", [])
        if not lines:
            continue
        cells = ["".join(span["text"] for span in line["spans"]).strip() for line in lines]
        # Parallel baselines are separate table cells. Wrapped prose remains one passage.
        if (
            len(lines) > 1
            and abs(lines[0]["bbox"][1] - lines[-1]["bbox"][1]) > lines[0]["bbox"][3] - lines[0]["bbox"][1]
        ):
            cells = [" ".join(cells)]
        cells = [c for c in cells if c]
        if not cells:
            continue
        x, y, r, b = pdf.Rect(block["bbox"]) * page.rotation_matrix
        w, h = page.rect.width, page.rect.height
        output.append(
            dict(
                box=[round(max(0, min(1, n)), 5) for n in (x / w, y / h, r / w, b / h)],
                cells=cells,
                method="text",
            )
        )
    # Merge separate blocks on the same baseline (including side-by-side address columns).
    ordered = []
    for item in sorted(output, key=lambda l: (round(l["box"][1], 3), l["box"][0])):
        x, y, r, b = item["box"]
        if ordered and abs(ordered[-1]["box"][1] - y) < 0.003 and ordered[-1]["box"][2] <= x:
            prev = ordered[-1]
            prev["cells"].extend(item["cells"])
            prev["box"][2:] = [r, max(b, prev["box"][3])]
        else:
            ordered.append(item)
    return ordered


def scan_region(im, rect):
    import cv2
    import numpy as np

    from .ocr import scan

    w, h = im.size
    x, y, r, b = rect
    roi = im.crop((round(x * w), round(y * h), round(r * w), round(b * h)))
    roi.thumbnail((2600, 2600))
    lines, rotation, skew = scan(cv2.cvtColor(np.asarray(roi), cv2.COLOR_RGB2BGR))

    def map_box(box):
        a, d, e, f = box
        return [x + a * (r - x), y + d * (b - y), x + e * (r - x), y + f * (b - y)]

    for line in lines:
        line["box"] = map_box(line["box"])
        line["cell_boxes"] = [map_box(box) for box in line["cell_boxes"]]
    return lines, rotation, skew


def page_data(doc, n, im, dest, lines, regions):
    im.save(dest / f"{n}.jpg", quality=91)
    turns = []
    for region in regions:
        scanned, rotation, skew = scan_region(im, region)
        turns.append(dict(region=region, clockwise=rotation, deskew=skew))
        for line in scanned:
            a, b, r, d = line["box"]
            if any(
                x <= (a + r) / 2 <= z and y <= (b + d) / 2 <= v
                for x, y, z, v in [i["box"] for i in lines if i["method"] == "text"]
            ):
                continue
            lines.append(line)
    if any(l["method"] == "text" for l in lines):
        lines.sort(key=lambda l: (l["box"][1], l["box"][0]))
    for i, line in enumerate(lines):
        text = " | ".join(line["cells"])
        line["text"] = text
        line["source"] = dict(document=doc, page=n, line=i + 1, box=line.pop("box"), anchor=text[:220])
    return dict(number=n, lines=lines, ocr=turns, transcription="\n".join(l["text"] for l in lines))


def extract(job, dest: Path):
    path = dest.parent / "original"
    doc = job["id"]
    pages = []
    if job["format"] == "pdf":
        try:
            with pdf.open(path, filetype="pdf") as book:
                if not book.is_pdf or book.needs_pass or book.is_encrypted:
                    raise Invalid("Remove PDF encryption and upload a new copy.")
                if not 1 <= len(book) <= MAX_PAGES:
                    raise Invalid("Choose a PDF with 1–60 pages.")
                for n, page in enumerate(book, 1):
                    w, h = page.rect.width, page.rect.height
                    if min(w, h) <= 0:
                        raise Invalid("Invalid page geometry. Export a fresh PDF.")
                    lines = native(page)
                    regions = []
                    images = page.get_image_info(xrefs=True)
                    for info in images:
                        bounds = (pdf.Rect(info["bbox"]) * page.rotation_matrix) & page.rect
                        if bounds.get_area() < 0.025 * w * h:
                            continue
                        check(info["width"], info["height"])
                        x, y, r, b = bounds
                        box = [x / w, y / h, r / w, b / h]
                        if box not in regions:
                            regions.append(box)
                    if not lines:
                        regions = [[0, 0, 1, 1]]
                    if len(regions) > 12:
                        regions = [[0, 0, 1, 1]]
                    scale = min(4, (1684 if regions else 1550) / max(w, h))
                    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False)
                    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    if (
                        len(images) == 1
                        and not lines
                        and not page.rotation
                        and images[0]["xref"]
                        and not page.get_drawings()
                        and not page.first_annot
                    ):
                        img = images[0]
                        a, c, d, f, x, y = img["transform"]
                        if abs(a - w) + abs(f - h) + abs(c) + abs(d) + abs(x) + abs(y) < 0.01:
                            # Avoid resampling a full-page scan before character recognition.
                            im = Image.open(io.BytesIO(book.extract_image(img["xref"])["image"])).convert(
                                "RGB"
                            )
                    pages.append(page_data(doc, n, im, dest, lines, regions))
        except (pdf.FileDataError, pdf.EmptyFileError, ValueError, ZeroDivisionError) as exc:
            raise Invalid("Unreadable or damaged PDF. Export a fresh copy and upload again.") from exc
    else:
        try:
            with Image.open(path) as raw:
                check(*raw.size)
                if raw.format.lower() != job["format"] or getattr(raw, "n_frames", 1) != 1:
                    raise Invalid("Upload a single PNG or JPEG matching its extension.")
                raw.load()
                im = ImageOps.exif_transpose(raw).convert("RGB")
                pages.append(page_data(doc, 1, im, dest, [], [[0, 0, 1, 1]]))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise Invalid("Unreadable image. Export a fresh PNG or JPEG within the pixel limit.") from exc
    if not any(re.search(r"\w", p["transcription"]) for p in pages):
        raise Invalid("No readable text. Try a sharper scan.")
    return dict(document=doc, name=job["name"], pages=pages, **structure(doc, pages))
