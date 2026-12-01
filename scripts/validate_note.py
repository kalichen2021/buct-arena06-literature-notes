#!/usr/bin/env python3
"""Validate an anchored chapter note against its schema and reading surface.

Checks:
  1. Required top-level fields exist (case_id, paper_card, chapters,
     knowledge_points, status, missing, uncertainty).
  2. The paper card records the six core elements (research question, data,
     methods, key findings, conclusions, limitations) as lists.
  3. Every ``source`` anchor carries an integer ``page`` and at least one of
     ``quote`` / ``block`` / ``section`` / ``locator``.
  4. When a reading surface is supplied, each anchor's page exists, its block
     id exists, and its verbatim quote can be found on that page.
  5. When a quote and a ``numbers`` list coexist, every number must literally
     appear on the cited page (semantic gate for fabricated values).
  6. Figure/table/equation anchors without a ``section`` are backfilled from
     the surface when possible and otherwise warned about.

Machine-checkable here: structure, page/block ids, verbatim quote existence,
literal number presence. Semantic correctness (whether a claim means what the
quote says, units, scope of conclusions) remains a human review step.

Exit code 0 means the note passed structural validation; exit code 1 means
broken anchors or missing required fields. Warnings are non-fatal.

Usage:
    python validate_note.py --note note.json [--surface reading_surface.json]
"""

import argparse
import json
import re
import sys
import unicodedata

REQUIRED_TOP = ["case_id", "paper_card", "chapters", "knowledge_points",
                "status", "missing", "uncertainty"]
CARD_FIELDS = ["title", "research_question", "objectives", "data", "methods",
               "key_findings", "conclusions", "limitations"]


def norm(text):
    if text is None:
        return ""
    text = unicodedata.normalize("NFKC", str(text))
    text = text.replace("\u00a0", " ").replace("\u2009", " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    return text


def walk(obj, path="note"):
    """Yield (path, value) for the root and every nested container."""
    yield path, obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")


def collect_sources(note):
    """Find all dicts that look like source anchors (with parent context)."""
    found = []
    for path, obj in walk(note):
        if not isinstance(obj, dict):
            continue
        if "source" in obj and isinstance(obj["source"], dict):
            found.append((f"{path}.source", obj["source"], obj))
        for key in ("evidence",):
            val = obj.get(key)
            if isinstance(val, list):
                for i, e in enumerate(val):
                    if isinstance(e, dict) and isinstance(e.get("source"), dict):
                        found.append((f"{path}.{key}[{i}].source", e["source"], e))
    return found


def check_source(src):
    errors = []
    if not isinstance(src.get("page"), int) or src["page"] < 1:
        errors.append("page missing or not a positive integer")
    has_locator = any(src.get(k) for k in ("quote", "block", "section", "locator"))
    if not has_locator:
        errors.append("no quote/block/section/locator")
    return errors


def page_text(surface, page_no):
    for p in surface.get("pages", []):
        if p.get("page") == page_no:
            return norm(" ".join(b.get("text", "") for b in p.get("blocks", [])))
    return None


def block_exists(surface, block_id):
    return any(b.get("id") == block_id
               for p in surface.get("pages", [])
               for b in p.get("blocks", []))


def backfill_section(surface, src):
    """Return the section heading for a figure/table/equation anchor block.

    Uses the block's own section first, then the nearest preceding section on
    the same page. Returns None when no reading surface or block is available.
    """
    if src.get("section") or not src.get("block") or not surface:
        return None
    for s in surface.get("sections", []):
        if s.get("block") == src["block"]:
            return s.get("heading")
    m = re.match(r"^p(\d+)-b(\d+)$", src["block"])
    if not m:
        return None
    bi = int(m.group(2))
    best = None
    for s in surface.get("sections", []):
        if s.get("page") != src.get("page"):
            continue
        sm = re.match(r"^p\d+-b(\d+)$", s.get("block") or "")
        if not sm:
            continue
        si = int(sm.group(1))
        if si <= bi and (best is None or si > best[0]):
            best = (si, s.get("heading"))
    return best[1] if best else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--note", required=True)
    ap.add_argument("--surface", default=None)
    args = ap.parse_args()
    with open(args.note, encoding="utf-8") as f:
        note = json.load(f)
    surface = None
    if args.surface:
        with open(args.surface, encoding="utf-8") as f:
            surface = json.load(f)

    errors, warnings = [], []
    for field in REQUIRED_TOP:
        if field not in note:
            errors.append(f"missing top-level field: {field}")
    card = note.get("paper_card") or {}
    for field in CARD_FIELDS:
        if field not in card:
            errors.append(f"paper_card missing field: {field}")
        elif field in ("objectives", "data", "methods", "key_findings",
                       "conclusions", "limitations") and not isinstance(card[field], list):
            errors.append(f"paper_card.{field} must be a list")

    chapters = note.get("chapters") or []
    if not chapters:
        warnings.append("chapters is empty")
    for i, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            errors.append(f"chapters[{i}] is not an object")
            continue
        if not ch.get("heading"):
            errors.append(f"chapters[{i}] missing heading")
        src = ch.get("source")
        if not isinstance(src, dict):
            errors.append(f"chapters[{i}] missing source anchor")

    kps = note.get("knowledge_points") or []
    for i, kp in enumerate(kps):
        if not kp.get("term") or not kp.get("type") or not kp.get("definition"):
            errors.append(f"knowledge_points[{i}] missing term/type/definition")
        if not isinstance(kp.get("source"), dict):
            errors.append(f"knowledge_points[{i}] missing source anchor")

    for path, src, parent in collect_sources(note):
        # A limitation marked "not reported" legitimately has no source.
        if not src and parent.get("reported") is False:
            continue
        for e in check_source(src):
            errors.append(f"{path}: {e}")
        if surface and isinstance(src.get("page"), int):
            if src["page"] > len(surface.get("pages", [])):
                errors.append(f"{path}: page {src['page']} out of range")
            if src.get("block") and not block_exists(surface, src["block"]):
                errors.append(f"{path}: block {src['block']} not in surface")
            pt = None
            nums = parent.get("numbers")
            if src.get("quote"):
                pt = page_text(surface, src["page"])
                if pt is None:
                    warnings.append(f"{path}: no text for page {src['page']}")
            if src.get("quote") and pt is not None:
                if norm(src["quote"]) and norm(src["quote"]) not in pt:
                    errors.append(f"{path}: quote not found on page {src['page']}")
            # Semantic gate: when a quote and its numbers coexist, each number
            # must literally appear on the cited page.
            if src.get("quote") and isinstance(nums, list) and pt is not None:
                for num in nums:
                    if str(num) and str(num) not in pt:
                        errors.append(
                            f"{path}: number {num} not found on page {src['page']} "
                            f"(semantic check)")
        # Figure/table/equation anchors should carry a section; backfill it.
        if src and src.get("kind") in ("figure", "table", "equation") \
                and not src.get("section"):
            sec = backfill_section(surface, src) if surface else None
            if sec:
                src["section"] = sec
                warnings.append(f"{path}: section backfilled to '{sec}'")
            else:
                warnings.append(f"{path}: kind={src.get('kind')} missing section "
                                f"and not backfillable")

    report = {
        "ok": not errors,
        "errors": errors[:200],
        "warnings": warnings[:200],
        "source_anchors_checked": len(collect_sources(note)),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
