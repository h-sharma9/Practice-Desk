"""Local scan pipeline. All coordinates returned relative to the original image."""

import os
import re
import subprocess
from functools import lru_cache

import cv2 as cv
import numpy as np

cv.setNumThreads(1)


def tess(gray, psm):
    raw = cv.imencode(".png", gray)[1].tobytes()
    cmd = ["tesseract", "stdin", "stdout", "--psm", str(psm)]
    if psm != 0:
        cmd += ["tsv"]
    proc = subprocess.run(
        cmd, input=raw, capture_output=True, timeout=35, env={**os.environ, "OMP_THREAD_LIMIT": "1"}
    )
    if proc.returncode and psm != 0:
        raise RuntimeError("OCR unavailable")
    return proc.stdout.decode(errors="replace")


def orient(im):
    osd = tess(cv.cvtColor(im, cv.COLOR_BGR2GRAY), 0)
    found = re.search(r"Rotate: (\d+)", osd)
    turn = int(found[1]) if found else 0
    if turn:
        im = np.rot90(im, -turn // 90).copy()
    H, W = im.shape[:2]
    gray = cv.cvtColor(im, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(gray, 40, 100)
    segs = cv.HoughLinesP(edges, 1, np.pi / 1800, 60, minLineLength=max(40, W // 4), maxLineGap=15)
    slopes = []
    if segs is not None:
        for x, y, a, b in segs.reshape(-1, 4):
            if abs(a - x) > 5 * abs(b - y):
                slopes.append(np.degrees(np.arctan((b - y) / (a - x))))
    angle = float(np.median(slopes)) if slopes else 0.0
    M = cv.getRotationMatrix2D((W / 2, H / 2), angle, 1)
    aligned = cv.warpAffine(im, M, (W, H), borderValue=(255, 255, 255))
    inv = cv.invertAffineTransform(M)

    def original(box):
        x, y, r, b = box
        xy = np.array([[x, y, 1], [r, y, 1], [r, b, 1], [x, b, 1]]) @ inv.T / [W, H]
        for _ in range(turn // 90):
            xy = np.stack([xy[:, 1], 1 - xy[:, 0]], axis=1)
        return np.clip(np.r_[xy.min(axis=0), xy.max(axis=0)], 0, 1).round(5).tolist()

    return aligned, original, turn, angle


@lru_cache
def reader():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)


def ink_regions(im):
    # Isolate sparse blue strokes, excluding solid design bars. Read each cell independently.
    B, G, R = cv.split(im.astype(np.int16))
    mask = ((B - R > 25) & (B - G > 16)).astype("uint8")
    dark = (R < 110).astype("uint8")
    solid = cv.morphologyEx(dark, cv.MORPH_OPEN, np.ones((6, 6), "uint8"))
    mask[cv.dilate(solid, np.ones((15, 15), "uint8")) > 0] = 0
    merged = cv.dilate(mask, np.ones((10, 24), "uint8"))
    crops = []
    boxes = []
    variants = {}
    for contour in cv.findContours(merged, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv.boundingRect(contour)
        patch = mask[y : y + h, x : x + w]
        if (
            w < 27
            or h < 16
            or patch.sum() < 17
            or (B - R)[y : y + h, x : x + w].max() < 41
            or np.median(R[y : y + h, x : x + w]) < 140
        ):
            continue
        # Restore thick letter interiors that the solid-background filter removed.
        if w > 155:
            patch = (B[y : y + h, x : x + w] - R[y : y + h, x : x + w] > 30).astype("uint8")
        points = cv.findNonZero(patch)
        if points is None:
            continue
        rect = cv.minAreaRect(points)
        angle = (rect[2] + 45) % 90 - 45
        roi = im[y : y + h, x : x + w].copy()
        if w > 160 and np.mean((patch == 0) & (R[y : y + h, x : x + w] < 120)) > 0.019:
            roi[cv.dilate(patch, np.ones((2, 2), "uint8")) == 0] = 255
        if 2 < abs(angle) < 18 and w > 120:
            roi = cv.warpAffine(
                roi, cv.getRotationMatrix2D((w / 2, h / 2), angle, 1), (w, h), borderValue=(255, 255, 255)
            )
        if w > 150 and w / h > 3:
            variants[len(boxes)] = [roi[dy : h - dy, 5:-5] for dy in [0, h // 15, h // 10, h // 7]]
        pad = h // 8 if w > 160 else 0
        crops.append(roi[pad : h - pad, 5:-5])
        boxes.append([x, y, x + w, y + h])
    if not crops:
        return []
    originals = crops.copy()
    if len(crops) > 20:
        # Neural line detection gives tighter glyph bounds on dense handwritten grids.
        candidates, _ = reader()(im, use_cls=False)
        for j, (x, y, r, b) in enumerate(boxes):
            if j >= 200:
                break
            for pts, _t, s in candidates or []:
                u, v = np.mean(pts, axis=0)
                if x < u < r and y < v < b and s > 0.8:
                    points = np.array(pts, dtype=int)
                    a, d = points.min(0)
                    e, f = points.max(0)
                    if e > a and f > d:
                        crops[j] = im[d:f, a:e]
                    break
    reads = reader().text_rec(crops[:200])[0]
    for j, (t, s) in enumerate(reads):
        if j in variants and len(crops) <= 20 and re.search("[A-Za-z]{3}", t):
            # A shifted baseline can fuse adjacent words. Prefer a separated reading
            # among similarly confident views. All handwritten results require review.
            choices = reader().text_rec(variants[j])[0]
            t, s = max(choices, key=lambda pair: pair[1] + min(0.09, pair[0].count(" ") * 0.03))
            reads[j] = (t, s)
        if s < 0.82 and boxes[j][2] - boxes[j][0] < 80:
            alternatives = reader().text_rec(
                [originals[j], cv.copyMakeBorder(originals[j], 0, 0, 5, 5, cv.BORDER_REPLICATE)]
            )[0]
            reads[j] = max([reads[j], *alternatives], key=lambda p: p[1])
        elif s < 0.9 and boxes[j][2] - boxes[j][0] > 150 and re.search(r"[-–]", t):
            # Keep the legible leading phrase of an overlapping annotation.
            lead = re.split("[-–]", t)[0].strip()
            reads[j] = (lead + " [unclear]" if len(lead.split()) >= 2 else "", s)
    return [
        (box, t.strip() if s >= 0.78 and re.search("[a-zA-Z0-9]", t) else "", round(float(s), 2))
        for box, (t, s) in zip(boxes, reads, strict=False)
    ]


def scan(im):
    img, project, turn, angle = orient(im)
    H, W = img.shape[:2]
    ink = ink_regions(img)
    gray = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
    for (x, y, r, b), _, _ in ink:
        gray[y:b, x:r] = 255
    # Normalize white-on-dark headings before reading the rest of the page.
    bars = cv.morphologyEx((gray < 125).astype("uint8"), cv.MORPH_OPEN, np.ones((7, 13), "uint8"))
    bars = cv.morphologyEx(bars, cv.MORPH_CLOSE, np.ones((20, 55), "uint8"))
    for cnt in cv.findContours(bars, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv.boundingRect(cnt)
        area = gray[y : y + h, x : x + w]
        if w > W * 0.28 and h > 15 and (area < 125).mean() > 0.5:
            area[:] = 255 - area
    scale = min(2, 2650 / max(W, H))
    data = tess(cv.resize(gray, None, fx=scale, fy=scale, interpolation=cv.INTER_CUBIC), 6)
    words = []
    for row in data.splitlines():
        a = row.split("\t", 11)
        if a[0] != "5" or not a[-1].strip():
            continue
        x, y, w, h = [int(n) / scale for n in a[6:10]]
        words.append(([x, y, x + w, y + h], a[-1].strip(), float(a[10]) / 100))
    # A large isolated title can be omitted by single-block segmentation.
    top = int(min((b[1] for b, t, s in words), default=H))
    if top > H * 0.06 and (gray[: top - 4] < 130).sum() > 160:
        for row in tess(gray[: top - 4], 11).splitlines():
            a = row.split("\t", 11)
            if a[0] != "5" or not a[-1].strip():
                continue
            x, y, w, h = map(int, a[6:10])
            words.append(([x, y, x + w, y + h], a[-1].strip(), float(a[10]) / 100))
    lines = []
    for group, method in [(words, "ocr"), (ink, "ink")]:
        bands = []
        for box, t, s in sorted(group, key=lambda g: g[0][1] + g[0][3]):
            mid = (box[1] + box[3]) / 2
            if not bands or mid - bands[-1][0] > (box[3] - box[1]) * 0.62:
                bands.append((mid, []))
            bands[-1][1].append((box, t, s))
        for mid, row in bands:
            cells = []
            for box, t, s in sorted(row):
                if cells and method != "ink" and box[0] - cells[-1][0][2] < (box[3] - box[1]) * 1.35:
                    prev, txt, conf = cells.pop()
                    box = [prev[0], min(prev[1], box[1]), box[2], max(prev[3], box[3])]
                    t = txt + " " + t
                    s = min(conf, s)
                cells.append((box, t, s))
            if method == "ocr":
                cells = [v for v in cells if re.search(r"\w", v[1])]
                if not cells or (
                    len(ink) > 18 and sum(abs(mid - (b[1] + b[3]) / 2) < 23 for b, t, s in ink) >= 2
                ):
                    continue
                for j, (box, t, s) in enumerate(cells):
                    ident = re.search(r"(?i)gstin.*?:\s*(\w{12,18})$", t)
                    if not ident and not (
                        len(cells) >= 4
                        and re.fullmatch("[A-Z]{2,4}", t)
                        and any(re.search(r"\d+\.\d{2}", a) for _, a, _ in cells)
                    ):
                        continue
                    a, d, e, f = map(int, box)
                    views = [img[max(0, d - pad) : f + pad, max(a - 5, 0) : e + 5] for pad in [2, 4]]
                    if any(v.size == 0 for v in views):
                        continue
                    reads = reader().text_rec(views)[0]
                    choices = [v.split(":")[-1].strip() for v, conf in reads if conf > 0.9]
                    if len(choices) == 2 and choices[0] == choices[1]:
                        candidate = choices[0]
                        if ident and re.fullmatch("[0-9]{2}[A-Z0-9]{13}", candidate):
                            cells[j] = (box, t[: ident.start(1)] + candidate, s)
                        if not ident and re.fullmatch(r"\d+\s*[A-Z]{1,5}", candidate):
                            cells[j] = (box, candidate, s)
            if method == "ink" and len(cells) == 2 and any(not item[1] for item in cells):
                groups = [[item] for item in cells]
            else:
                groups = [cells]
            for items in groups:
                bb = np.array([i[0] for i in items])
                rect = [*bb[:, :2].min(0), *bb[:, 2:].max(0)]
                lines.append(
                    (
                        mid,
                        dict(
                            cells=[t or "[illegible]" for _, t, _ in items],
                            box=project(rect),
                            method=method,
                            confidence=round(min(s for _, _, s in items), 2),
                            cell_boxes=[project(b) for b, _, _ in items],
                        ),
                    )
                )
    return [l for _, l in sorted(lines, key=lambda a: a[0])], turn, round(angle, 2)
