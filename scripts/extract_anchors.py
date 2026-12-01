#!/usr/bin/env python3
"""Build a deterministic "reading surface" from a scientific PDF.

Output JSON contains page/block/line anchors, detected section headings,
figure/table captions, equation numbers and reference entries. The Agent uses
these anchors when writing notes so every claim can point back to the paper.

Usage:
    python extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json
    python extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json --ocr

Graceful degradation:
    * PyMuPDF (fitz) is the primary backend.
    * Scanned/no-text pages are flagged in ``scanned_pages``; with ``--ocr``
      they are rendered and recognized with pytesseract (requires the
      tesseract binary), otherwise ``ocr.errors`` records the failure.
    * If fitz is unavailable, raises ``pymupdf_unavailable`` so the caller can
      fall back to the runtime pdf-text-tool.
"""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover - environment-dependent
    fitz = None


def norm(text):
    """NFKC-normalise, collapse whitespace and drop CJK inter-char spaces."""
    if text is None:
        return ""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00a0", " ").replace("\u2009", " ").replace("\u200a", " ")
    text = re.sub(r"\s+", " ", text).strip()
    # CJK glyphs extracted as single spans often arrive with spaces between
    # characters ("自 动 化 学 报"); collapse them for deterministic matching.
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    return text


def word_dict(span, page):
    return {
        "text": span["text"],
        "x0": round(float(span["bbox"][0]), 1),
        "top": round(float(span["bbox"][1]), 1),
        "x1": round(float(span["bbox"][2]), 1),
        "bottom": round(float(span["bbox"][3]), 1),
        "size": round(float(span.get("size") or 0), 2),
        "font": span.get("font"),
        "page": page,
    }


def merge_spans_to_lines(blocks):
    """Merge spans into lines and lines into blocks with stable ids."""
    lines = []
    for block in blocks:
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if (s.get("text") or "").strip()]
            if not spans:
                continue
            text = norm(" ".join(s["text"] for s in spans))
            if not text:
                continue
            lines.append({
                "text": text,
                "x0": min(s["bbox"][0] for s in spans),
                "top": min(s["bbox"][1] for s in spans),
                "x1": max(s["bbox"][2] for s in spans),
                "bottom": max(s["bbox"][3] for s in spans),
                "size": max(s.get("size") or 0 for s in spans),
                "bold": any(bool(s.get("flags") and (s["flags"] & 16)) for s in spans),
            })
    lines.sort(key=lambda l: (l["top"], l["x0"]))
    return lines


def group_lines_to_blocks(lines, body_median=0.0):
    """Cluster lines into paragraphs, breaking at detected heading lines.

    ``body_median`` is the median body font size; a line that looks like a
    heading starts a new block even when the vertical gap is zero (common in
    CJK papers where a section heading is glued to the next sentence).
    """
    blocks = []
    for line in lines:
        incoming_heading = is_heading(
            line["text"], line["size"], body_median, line["bold"])
        if blocks and not incoming_heading and \
                line["top"] - blocks[-1]["lines"][-1]["bottom"] <= 4.0 \
                and abs(line["x0"] - blocks[-1]["x0"]) <= 60.0:
            blocks[-1]["lines"].append(line)
            blocks[-1]["text"] = norm(blocks[-1]["text"] + " " + line["text"])
            blocks[-1]["x1"] = max(blocks[-1]["x1"], line["x1"])
            blocks[-1]["bottom"] = line["bottom"]
            blocks[-1]["bold"] = blocks[-1]["bold"] or line["bold"]
            blocks[-1]["size"] = max(blocks[-1]["size"], line["size"])
        else:
            blocks.append({
                "lines": [line],
                "text": line["text"],
                "x0": line["x0"],
                "top": line["top"],
                "x1": line["x1"],
                "bottom": line["bottom"],
                "size": line["size"],
                "bold": line["bold"],
            })
    return blocks


def _substantial_words(words):
    """Count word-like tokens (2+ Latin chars, or any CJK char) for gutters."""
    n = 0
    for w in words:
        t = (w.get("text") or "").strip()
        if not t:
            continue
        if len(t) >= 2 or re.search(r"[\u4e00-\u9fff]", t):
            n += 1
    return n


def column_spans(page, words):
    """Split x-space into columns by locating vertical whitespace gutters.

    Coverage-histogram gutter detection (ported from arena08), then two guards
    against figure/table pages: keep at most the two widest gutters, and drop
    any boundary whose two sides lack enough real text.
    """
    width = float(page.get("width") or page.get("width", 612.0))
    if not words or len(words) < 10:
        return [(0.0, width)]
    n = int(width) + 1
    counts = [0] * n
    for w in words:
        a = int(max(0.0, min(width, float(w["x0"]))))
        b = int(max(0.0, min(width, float(w["x1"])))) + 1
        for i in range(a, b):
            counts[i] += 1
    lo = int(0.08 * width)
    hi = int(0.92 * width)
    band = sorted(counts[lo:hi]) or [0]
    median = band[len(band) // 2] or 1
    low = max(2, int(0.25 * median))
    runs = []
    i = lo
    while i < hi:
        if counts[i] <= low:
            j = i
            while j < hi and counts[j] <= low:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    bridge = max(0.01 * width, 6.0)
    merged = []
    for a, b in runs:
        if merged and (a - merged[-1][1]) <= bridge:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    thr = max(0.012 * width, 7.0)
    cuts = [r for r in merged if (r[1] - r[0]) >= thr]
    if not cuts:
        return [(0.0, width)]
    # Cap at two gutters => at most three columns; figures/single-char text
    # produce many spurious gutters and must not be read as N columns.
    cuts = sorted(cuts, key=lambda r: r[1] - r[0], reverse=True)[:2]
    cuts = sorted(cuts)

    def valid_cut(r):
        mid = (r[0] + r[1]) / 2.0
        left = [w for w in words if float(w["x0"]) < mid]
        right = [w for w in words if float(w["x0"]) >= mid]
        return _substantial_words(left) >= 5 and _substantial_words(right) >= 5

    cuts = [r for r in cuts if valid_cut(r)]
    if not cuts:
        return [(0.0, width)]
    bounds = [0.0]
    for a, b in cuts:
        bounds.append((a + b) / 2.0)
    bounds.append(width)
    spans = []
    for l, h in zip(bounds, bounds[1:]):
        ws = [w for w in words if l <= float(w["x0"]) < h]
        if _substantial_words(ws) >= 2:
            spans.append((l, h))
    # Drop narrow table/figure sub-columns: a real text column is wide.
    min_col = max(0.18 * width, 90.0)
    merged_spans = []
    for l, h in spans:
        if merged_spans and (h - l) < min_col:
            merged_spans[-1] = (merged_spans[-1][0], h)
        else:
            merged_spans.append((l, h))
    if len(merged_spans) > 1 and (merged_spans[0][1] - merged_spans[0][0]) < min_col:
        merged_spans[1] = (merged_spans[0][0], merged_spans[1][1])
        merged_spans = merged_spans[1:]
    return merged_spans if len(merged_spans) > 1 else [(0.0, width)]


KNOWN_HEADINGS = {
    "abstract", "introduction", "related work", "background", "methodology",
    "materials and methods", "methods", "results", "discussion",
    "conclusion", "conclusions", "references", "bibliography", "appendix",
    "appendices", "acknowledgment", "acknowledgements", "acknowledgments",
    "supplementary", "experiments", "experiment", "evaluation", "analysis",
    "implementation", "limitations", "future work", "dataset", "datasets",
    "training details", "摘要", "引言", "相关工作", "方法", "结果", "讨论",
    "结论", "参考文献", "致谢", "附录", "实验",
}


def title_case_words(text):
    """Count words that start with an uppercase letter (Title Case heuristic)."""
    return sum(1 for w in re.findall(r"[A-Za-z][A-Za-z0-9'\-]*", text)
               if w[0].isupper())


FUNCTION_WORDS = {"the", "this", "these", "those", "we", "our", "it", "in",
                  "a", "an", "he", "she", "they", "also", "for", "when",
                  "where", "if", "to", "and", "or", "with", "without"}

# CJK numbered lines that look like headings but are affiliations, page
# headers/footers or running metadata.
CJK_NON_HEADING_RE = re.compile(
    r"大学|学院|研究院|研究所|实验室|有限公司|学报|编辑部|出版社|通讯作者|作者简介|邮编|地址"
    r"|[卷期]\s*$|第\s*\d+\s*[卷期]|(?:19|20)\d{2}\s*年")

# Chinese reference first line: "1 王天然, ...", "12 张三等…".
CJK_REF_START_RE = re.compile(r"^\d{1,3}\s*[\.、]?\s*[\u4e00-\u9fff]{2,4}[，,]")


def is_heading(text, size, body_median, bold):
    """Conservative heading detection to avoid table cells and author names."""
    s = text.strip()
    if not s or len(s) > 90:
        return False
    if re.search(r"[.!?。！？;；]\s*$", s):
        return False
    # Numbered section headings: "1. Introduction", "3.1.1 Model",
    # Chinese "1.1 相关工作", "IV. Results".
    m = re.match(r"^\d+(\.\d+)*\.\s+([A-Z\u4e00-\u9fff])", s)
    if m:
        if re.search(r"[\u4e00-\u9fff]", s):
            if len(s) <= 30 and not re.search(r"[，,（）()]", s) \
                    and not CJK_NON_HEADING_RE.search(s) \
                    and not CJK_REF_START_RE.match(s):
                return True
            return False
        first_word = s.split()[1] if len(s.split()) > 1 else ""
        if first_word.lower() in FUNCTION_WORDS:
            return False
        if first_word.lower() in KNOWN_HEADINGS or title_case_words(s) >= 2:
            return True
        return False
    # English numbered heading without a trailing dot: "1 Introduction",
    # "3.1 Model Architecture", "5 Training". Exclude footnotes.
    if re.match(r"^\d+(\.\d+)*\s+[A-Z]", s) and not re.search(r"[\u4e00-\u9fff]", s):
        first_word = s.split()[1] if len(s.split()) > 1 else ""
        if first_word.lower() in FUNCTION_WORDS:
            return False
        if first_word.lower() in KNOWN_HEADINGS or title_case_words(s) >= 2 \
                or (first_word.isupper() and len(s) <= 40):
            return True
        # Single Title-Case word after the number, visually distinct:
        # "5 Training", "6 Results", "3.2 Attention".
        if len(s.split()) <= 2 and first_word and first_word[0].isupper() \
                and (bold or (size and body_median and size >= body_median * 1.06)):
            return True
        return False
    # Chinese subsection without a trailing dot: "1.1 基于特征描述…".
    if re.match(r"^\d+(\.\d+)+\s+[\u4e00-\u9fff]", s) and len(s) <= 30 \
            and not re.search(r"[，,（）()]", s) \
            and not CJK_NON_HEADING_RE.search(s) \
            and not CJK_REF_START_RE.match(s):
        return True
    # Chinese top-level heading without a dot: "1 行人检测", "5 结论".
    if re.match(r"^\d{1,2}\s+[\u4e00-\u9fff]", s) and len(s) <= 30 \
            and not re.search(r"[，,（）()]", s) \
            and not CJK_NON_HEADING_RE.search(s) \
            and not CJK_REF_START_RE.match(s):
        return True
    # Chinese numeral headings: "一、引言", "二、相关工作".
    if re.match(r"^[一二三四五六七八九十]+[、.]\s*[\u4e00-\u9fff]", s) and len(s) <= 30 \
            and not CJK_NON_HEADING_RE.search(s):
        return True
    # Arabic numeral 第N章/节/部分: "第2章 相关工作".
    if re.match(r"^第\s*\d+\s*[章节篇部分]\s*[\u4e00-\u9fff]", s) \
            or re.match(r"^第[一二三四五六七八九十百]+[章节篇部分]\s*\S", s):
        return True
    if re.match(r"^[IVX]+\.\s+[A-Z]", s):
        return True
    low = s.lower().strip(":：．. ")
    capitalized = bool(s) and (s[0].isupper() or '\u4e00' <= s[0] <= '\u9fff')
    # Exact heading word ("Abstract", "References", "Conclusion"); require a
    # capital/CJK first letter so lowercase prose fragments do not qualify.
    if low in KNOWN_HEADINGS and capitalized:
        return True
    # Prefix heading ("Analysis of Layer Responses") only when visually distinct.
    if capitalized and any(low.startswith(h + " ") or low.startswith(h + ":")
           or low.startswith(h + "．") or low.startswith(h + ".")
           for h in KNOWN_HEADINGS):
        if bold or (size and body_median and size >= body_median * 1.06):
            return True
    # Bold + larger CJK short line without sentence punctuation: recall for
    # unnumbered section titles like "引言", "目标视觉检测基本流程".
    if re.search(r"[\u4e00-\u9fff]", s) and len(s) <= 24 \
            and not re.search(r"[，,。.！？；、（）()]", s) \
            and not CJK_NON_HEADING_RE.search(s) \
            and not CJK_REF_START_RE.match(s):
        if bold and size and body_median and size >= body_median * 1.06:
            return True
    return False


def classify(text, size, body_median, bold):
    """Classify a block as heading/caption/equation/reference/other."""
    t = text.strip()
    if not t:
        return "other"
    # Figure/table label followed by a delimiter (caption or in-text mention).
    if re.match(r"^(?:Figure|Table)\s+\d+[\.:．]\s", t, re.I) or \
            re.match(r"^Fig\.?\s*\d+[\.:．]\s", t, re.I) or \
            re.match(r"^(?:图|表)\s*\d+\s*[\.:．\s]", t) or \
            re.match(r"^\d+\s*(?:图|表)\s*\S", t):
        return "caption"
    # Bibliography entries: "[12] K. He, ..." (start with bracket + capital).
    if re.match(r"^\[\d+\]\s*[A-Z]", t) and len(t) > 25:
        return "reference"
    # Chinese bibliography entries: "[1] 王天然..." or "1 王天然, ...".
    if re.match(r"^\[\d+\]\s*[\u4e00-\u9fff]", t):
        return "reference"
    if CJK_REF_START_RE.match(t) and len(t) > 12:
        return "reference"
    if re.match(r"^[A-Z][A-Za-z'\-]+,\s+[A-Z]\.", t) and re.search(r"\(\d{4}\)", t) and len(t) > 40:
        return "reference"
    if is_heading(t, size, body_median, bold):
        return "heading"
    return "other"


def ocr_words_from_page(page, pno, dpi=200):
    """Render a page and OCR it with pytesseract, returning positioned words.

    Tries ``eng+chi_sim`` first so mixed-language papers work when the Chinese
    language pack is installed, then falls back to ``eng``. Raises if
    pytesseract or the tesseract binary is unavailable.
    """
    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=dpi)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    lang = "eng"
    for candidate in ("eng+chi_sim", "eng"):
        try:
            data = pytesseract.image_to_data(
                img, lang=candidate, output_type=pytesseract.Output.DICT)
            lang = candidate
            break
        except Exception:
            continue
    else:
        data = None
    if not data:
        raise RuntimeError("tesseract_ocr_failed")
    scale_x = float(page.rect.width) / max(1, pix.width)
    scale_y = float(page.rect.height) / max(1, pix.height)
    words = []
    n = len(data.get("text") or [])
    for i in range(n):
        t = (data["text"][i] or "").strip()
        if not t:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf >= 0 and conf < 30:
            continue
        x = float(data["left"][i]) * scale_x
        y = float(data["top"][i]) * scale_y
        w = float(data["width"][i]) * scale_x
        h = float(data["height"][i]) * scale_y
        words.append({
            "text": t, "x0": round(x, 1), "top": round(y, 1),
            "x1": round(x + w, 1), "bottom": round(y + h, 1),
            "size": round(h, 2), "font": "ocr", "page": pno,
            "ocr_confidence": round(conf, 1),
            "ocr_block": data.get("block_num", [0] * n)[i],
            "ocr_par": data.get("par_num", [0] * n)[i],
            "ocr_line": data.get("line_num", [0] * n)[i],
        })
    return words, lang


def ocr_words_to_blocks(ocr_words):
    """Turn OCR words into the raw_blocks shape consumed by build_surface."""
    groups = {}
    for w in ocr_words:
        key = (w.get("ocr_block"), w.get("ocr_par"), w.get("ocr_line"))
        groups.setdefault(key, []).append(w)
    blocks = []
    for key in sorted(groups):
        ws = sorted(groups[key], key=lambda w: w["x0"])
        spans = [{
            "text": w["text"],
            "bbox": [w["x0"], w["top"], w["x1"], w["bottom"]],
            "size": w["size"] or 10.0,
            "font": "ocr",
            "flags": 0,
        } for w in ws]
        blocks.append({"lines": [{"spans": spans}]})
    return blocks


def extract_fitz(path, use_ocr=False, ocr_dpi=200):
    """Extract the reading surface with PyMuPDF, OCR-ing scanned pages."""
    doc = fitz.open(path)
    if doc.needs_pass:
        try:
            ok = doc.authenticate("")
        except Exception:
            ok = 0
        if not ok:
            doc.close()
            raise RuntimeError("encrypted_pdf")
    pages = []
    scanned = []
    ocr_applied = []
    ocr_errors = []
    for pno, page in enumerate(doc, 1):
        raw = page.get_text("dict")
        words = []
        for b in raw.get("blocks", []):
            for l in b.get("lines", []):
                for s in l.get("spans", []):
                    if (s.get("text") or "").strip():
                        words.append(word_dict(s, pno))
        text = norm(page.get_text("text"))
        pg = {
            "page": pno, "width": round(float(page.rect.width), 1),
            "height": round(float(page.rect.height), 1),
            "words": words, "raw_blocks": raw.get("blocks", []),
            "text": text, "ocr": False,
        }
        if not text.strip():
            scanned.append(pno)
            if use_ocr:
                try:
                    ows, lang = ocr_words_from_page(page, pno, ocr_dpi)
                except Exception as e:
                    ocr_errors.append(f"page {pno}: {e}")
                    ows, lang = [], None
                if ows:
                    pg["words"] = ows
                    pg["raw_blocks"] = ocr_words_to_blocks(ows)
                    pg["text"] = norm(" ".join(w["text"] for w in ows))
                    pg["ocr"] = True
                    pg["ocr_language"] = lang
                    ocr_applied.append(pno)
                else:
                    pg["ocr_unavailable"] = True
        pages.append(pg)
    doc.close()
    return pages, scanned, {"ocr_applied": ocr_applied,
                            "ocr_errors": ocr_errors}


def build_surface(pages):
    """Turn raw pages into ordered blocks plus section/caption/reference indexes."""
    out_pages = []
    sections = []
    figures_tables = []
    references = []

    # Running-header/footer detection: short lines repeated across >=2 pages.
    short_line_counts = Counter()
    for pg in pages:
        seen = set()
        for line in merge_spans_to_lines(pg["raw_blocks"]):
            t = norm(line["text"])
            if t and len(t) <= 40 and t not in seen:
                seen.add(t)
                short_line_counts[t] += 1
    repeated = {t for t, c in short_line_counts.items() if c >= 2}

    for pg in pages:
        lines = merge_spans_to_lines(pg["raw_blocks"])
        all_sizes = sorted(l["size"] for l in lines if len(l["text"]) > 40)
        line_median = all_sizes[len(all_sizes) // 2] if all_sizes else 0.0
        blocks = group_lines_to_blocks(lines, line_median)
        spans_col = column_spans(pg, pg["words"])
        body_sizes = sorted(b["size"] for b in blocks if len(b["text"]) > 60)
        body_median = body_sizes[len(body_sizes) // 2] if body_sizes else line_median
        page_h = float(pg.get("height") or 792.0)

        def is_header_footer(b):
            t = norm(b["text"])
            if t in repeated:
                return True
            mid_y = (b["top"] + b["bottom"]) / 2.0
            small = bool(b["size"] and body_median and b["size"] < body_median * 0.95)
            return (mid_y < 0.08 * page_h or mid_y > 0.92 * page_h) \
                and small and len(t) <= 40

        def block_kind(b):
            k = classify(b["text"], b["size"], body_median, b.get("bold", False))
            if k == "other" and re.search(r"\(\s*\d+\s*\)\s*$", b["text"]):
                # A line ending in (N) close to the right edge is an equation.
                if b["x1"] > 0.6 * pg["width"]:
                    return "equation"
            return k

        # Column-aware reading order: wide blocks (headings/captions) first,
        # then each column top-to-bottom.
        if len(spans_col) > 1:
            col_blocks = []
            for (l, h) in spans_col:
                col_blocks.append([b for b in blocks
                                   if b["x0"] >= l - 6 and b["x0"] < h + 6])
            wide = [b for b in blocks if not any(b in c for c in col_blocks)]
            ordered = sorted(wide, key=lambda b: b["top"])
            for c in col_blocks:
                ordered.extend(sorted(c, key=lambda b: b["top"]))
        else:
            ordered = sorted(blocks, key=lambda b: b["top"])

        in_refs = False
        out_blocks = []
        for bi, b in enumerate(ordered):
            bid = f"p{pg['page']}-b{bi}"
            t_low = norm(b["text"]).lower()
            kind = block_kind(b)
            if in_refs:
                if re.search(r"^(致谢|附录|acknowledg|appendix|supplement)", t_low):
                    in_refs = False
                else:
                    kind = "reference"
            heading_text = None
            # A heading line can be glued to the following body line when CJK
            # paragraphs have no vertical gap; recover it from the first line.
            first_line_heading = bool(b["lines"]) and is_heading(
                b["lines"][0]["text"], b["lines"][0]["size"],
                body_median, b["lines"][0]["bold"])
            if kind == "heading" or first_line_heading:
                if is_header_footer(b):
                    kind = "other"
                    heading_text = None
                else:
                    heading_text = b["text"] if kind == "heading" else b["lines"][0]["text"]
                    kind = "heading"
            entry = {
                "id": bid, "page": pg["page"], "kind": kind,
                "bbox": [b["x0"], b["top"], b["x1"], b["bottom"]],
                "font_size": round(b["size"], 2),
                "text": b["text"],
                "lines": [{
                    "id": f"{bid}-l{li}",
                    "bbox": [l["x0"], l["top"], l["x1"], l["bottom"]],
                    "text": l["text"],
                } for li, l in enumerate(b["lines"])],
            }
            out_blocks.append(entry)
            if kind == "heading":
                if re.match(r"^(参考文献|references|bibliography)\b", t_low):
                    in_refs = True
                # Level: visual size first (>=1.15x body = top level), then
                # number depth, else a sub-level for unnumbered run-in titles.
                m = re.match(r"^(\d+(\.\d+)*)", heading_text or b["text"])
                if b["size"] and body_median and b["size"] >= body_median * 1.15:
                    level = 1
                elif m:
                    level = m.group(1).count(".") + 1
                else:
                    level = 2
                sections.append({
                    "heading": heading_text or b["text"],
                    "normalized": norm(heading_text or b["text"]),
                    "level": level, "page": pg["page"], "block": bid,
                })
            elif kind == "caption":
                m = re.search(r"(?:Figure|Fig\.?|Table|图|表)\s*(\d+)", b["text"], re.I)
                if not m:
                    m = re.search(r"^(\d+)\s*(?:图|表)", b["text"])
                ctype = "table" if re.search(r"\btable\b|\b表\b", b["text"], re.I) else "figure"
                figures_tables.append({
                    "type": ctype, "number": m.group(1) if m else None,
                    "page": pg["page"], "block": bid, "text": b["text"],
                })
            elif kind == "reference":
                m = re.match(r"^\[(\d+)\]", b["text"])
                if not m:
                    m = re.match(r"^(\d{1,3})\s*[\.、]?\s*[\u4e00-\u9fff]", b["text"])
                if m:
                    references.append({
                        "id": f"[{m.group(1)}]", "page": pg["page"],
                        "block": bid, "text": b["text"],
                    })
                elif references:
                    # Wrapped continuation line of the previous reference.
                    references[-1]["text"] = norm(
                        references[-1]["text"] + " " + b["text"])
                else:
                    references.append({
                        "id": None, "page": pg["page"], "block": bid, "text": b["text"],
                    })
        out_pages.append({
            "page": pg["page"], "width": pg["width"], "height": pg["height"],
            "columns": len(spans_col), "blocks": out_blocks,
        })
    # Numbered references: restore numeric order regardless of column layout.
    references.sort(key=lambda r: int(r["id"][1:-1]) if r.get("id") else 10**9)
    return out_pages, sections, figures_tables, references


def run(pdf_path, out_path, use_ocr=False, ocr_dpi=200):
    if fitz is None:
        raise RuntimeError("pymupdf_unavailable")
    pages, scanned, ocr_info = extract_fitz(pdf_path, use_ocr, ocr_dpi)
    out_pages, sections, figures_tables, references = build_surface(pages)
    result = {
        "ok": True,
        "source": {"path": pdf_path, "page_count": len(pages)},
        "scanned_pages": scanned,
        "ocr": {
            "requested": bool(use_ocr),
            "applied_pages": ocr_info["ocr_applied"],
            "errors": ocr_info["ocr_errors"],
        },
        "sections": sections,
        "figures_tables": figures_tables,
        "references": references,
        "pages": out_pages,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ocr", action="store_true",
                    help="OCR scanned pages with pytesseract (requires tesseract)")
    ap.add_argument("--ocr-dpi", type=int, default=200)
    args = ap.parse_args()
    try:
        run(args.pdf, args.out, use_ocr=args.ocr, ocr_dpi=args.ocr_dpi)
        print(json.dumps({"ok": True, "out": args.out}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
