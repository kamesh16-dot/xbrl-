import os, re, warnings, time, threading, gc
from collections import defaultdict
from html import escape
import statistics as _stats
import concurrent.futures

import fitz
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling_core.types.doc import DocItemLabel

# Silence torch UserWarning: 'pin_memory' argument is set as true but no accelerator is found
warnings.filterwarnings("ignore", category=UserWarning, module="torch.utils.data.dataloader")
warnings.filterwarnings("ignore", message=".*'pin_memory' argument is set as true.*")


# ══════════════════════════════════════════════════════════════════════
# Safe label lookup
# ══════════════════════════════════════════════════════════════════════

def _labels(*names):
    result = set()
    for name in names:
        try:  result.add(DocItemLabel[name])
        except (KeyError, TypeError): pass
        try:  result.add(getattr(DocItemLabel, name))
        except AttributeError: pass
    return result

TEXT_LABELS    = _labels("TEXT","PARAGRAPH","SECTION_HEADER","TITLE",
                          "CAPTION","FOOTNOTE","PAGE_HEADER","PAGE_FOOTER","LIST_ITEM")
TABLE_LABELS   = _labels("TABLE","DOCUMENT_INDEX","KEY_VALUE_AREA")
PICTURE_LABELS = _labels("PICTURE","FIGURE","IMAGE")

PAGE_HEADER_ZONE = 85
PAGE_FOOTER_ZONE = 35


# ══════════════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════════════

def rgb_to_hex(c):
    if c is None: return "#000000"
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return "#{:02x}{:02x}{:02x}".format(
            *[max(0, min(255, int(v*255))) for v in c[:3]])
    if isinstance(c, int):
        return f"#{(c>>16)&0xFF:02x}{(c>>8)&0xFF:02x}{c&0xFF:02x}"
    return "#000000"

def clean_font(name):
    if name and "+" in name: name = name.split("+", 1)[1]
    return name or "Arial"

def is_numeric(t):
    t = t.strip().replace(",", "").replace(" ", "").replace("$", "")
    if not t: return False
    if t in ("-", "\u2013", "\u2014", "(", ")"): return True
    return bool(re.match(r'^-?\d+(\.\d+)?$|^\(\d[\d,]*(\.\d+)?\)$', t))


# ══════════════════════════════════════════════════════════════════════
# Fitz extraction
# ══════════════════════════════════════════════════════════════════════

def get_fitz_spans(fitz_page):
    spans = []
    rot_mat = fitz_page.rotation_matrix
    for b in fitz_page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        if "lines" not in b: continue
        for line in b["lines"]:
            for sp in line["spans"]:
                txt = sp.get("text", "")
                if not txt.strip(): continue
                font  = clean_font(sp.get("font", "Arial"))
                flags = sp.get("flags", 0)
                
                # Apply rotation matrix
                r = fitz.Rect(sp["bbox"]).transform(rot_mat)
                
                spans.append({
                    "bbox"  : tuple(r),
                    "text"  : txt,
                    "font"  : font,
                    "size"  : sp.get("size", 11),
                    "color" : rgb_to_hex(sp.get("color")),
                    "bold"  : bool(flags & (1<<4) or "bold"   in font.lower()),
                    "italic": bool(flags & (1<<1) or "italic" in font.lower()),
                })
    return spans


def get_hrules(fitz_page):
    raw = []
    rot_mat = fitz_page.rotation_matrix
    for d in fitz_page.get_drawings():
        r = d["rect"].transform(rot_mat)
        w, h = r.x1 - r.x0, r.y1 - r.y0
        if h < 3 and w > 20:
            col = rgb_to_hex(d.get("color") or d.get("fill"))
            if col != "#ffffff":
                raw.append({
                    "x0": r.x0, "y0": r.y0, "x1": r.x1,
                    "w" : w,
                    "stroke": max(0.75, d.get("width") or 0.75),
                    "color": col,
                })
    raw.sort(key=lambda r: r["y0"])
    rules, used = [], set()
    for i, r in enumerate(raw):
        if i in used: continue
        paired = False
        for j in range(i + 1, len(raw)):
            if j in used: continue
            gap = raw[j]["y0"] - r["y0"]
            if gap > 8: break
            if abs(raw[j]["x0"] - r["x0"]) < 20 and abs(raw[j]["x1"] - r["x1"]) < 20:
                rules.append({**r, "y0": raw[j]["y0"], "kind": "double"})
                used.add(i); used.add(j); paired = True; break
        if not paired:
            rules.append({**r, "kind": "single"}); used.add(i)
    return rules


def doc_bbox_to_fitz(bbox, ph):
    try:
        from docling_core.types.doc.base import CoordOrigin
        origin = getattr(bbox, "coord_origin", None)
        if origin == CoordOrigin.TOPLEFT:
            t, b = bbox.t, bbox.b
        else:
            t, b = ph - bbox.b, ph - bbox.t
    except Exception:
        t, b = ph - bbox.b, ph - bbox.t
    return min(t, b), max(t, b), bbox.l, bbox.r


def spans_in_box(fitz_spans, top, bot, left, right, pad=14, used=None):
    result = []
    for sp in fitz_spans:
        if used is not None and sp["bbox"] in used: continue
        x0, y0, x1, y1 = sp["bbox"]
        cx = (x0 + x1) / 2; cy = (y0 + y1) / 2
        if left - pad <= cx <= right + pad and top - pad <= cy <= bot + pad:
            result.append(sp)
    return sorted(result, key=lambda s: (s["bbox"][1], s["bbox"][0]))


LINE_TOL = 2.0

def group_lines(spans):
    if not spans: return []
    srt = sorted(spans, key=lambda s: (s["bbox"][1], s["bbox"][0]))
    lines, cur, cy = [], [srt[0]], srt[0]["bbox"][1]
    for sp in srt[1:]:
        y = sp["bbox"][1]
        if abs(y - cy) <= LINE_TOL: cur.append(sp)
        else:
            lines.append(sorted(cur, key=lambda s: s["bbox"][0]))
            cur, cy = [sp], y
    lines.append(sorted(cur, key=lambda s: s["bbox"][0]))
    return lines


def span_css(sp):
    p = [f"font-family:'{sp['font']}',serif",
         f"font-size:{sp['size']:.1f}pt",
         f"color:{sp['color']}"]
    if sp["bold"]:   p.append("font-weight:bold")
    if sp["italic"]: p.append("font-style:italic")
    return "; ".join(p)

def styled_span(sp):
    return f'<span style="{span_css(sp)}">{escape(sp["text"])}</span>'


# ══════════════════════════════════════════════════════════════════════
# Column structure detection — median-based, drift-free
# ══════════════════════════════════════════════════════════════════════

def _cluster_anchors(x1_values, gap=18):
    if not x1_values: return []
    srt = sorted(x1_values)
    clusters = [[srt[0]]]
    for x in srt[1:]:
        cur_med = _stats.median(clusters[-1])
        if x - cur_med > gap: clusters.append([x])
        else: clusters[-1].append(x)
    return [_stats.median(c) for c in clusters]


def detect_col_structure(lines):
    num_x1s = []
    for ln in lines:
        for sp in ln:
            if is_numeric(sp["text"]):
                num_x1s.append(sp["bbox"][2])

    if not num_x1s:
        all_x1 = [s["bbox"][2] for ln in lines for s in ln]
        max_x = max(all_x1) if all_x1 else 600
        return [{"cx_min": -100, "cx_max": max_x, "right_anchor": max_x, "is_label": True}]

    anchors = _cluster_anchors(num_x1s, gap=18)
    all_x0s = [s["bbox"][0] for ln in lines for s in ln]
    global_left = min(all_x0s) if all_x0s else 0

    label_right = anchors[0] - 15
    cols = [{"cx_min": -100, "cx_max": label_right, "right_anchor": label_right, "is_label": True}]

    for i, anchor in enumerate(anchors):
        cx_min = label_right if i == 0 else (anchors[i-1] + anchor) / 2
        cx_max = (anchor + anchors[i+1]) / 2 if i < len(anchors)-1 else anchor + 40
        cols.append({"cx_min": cx_min, "cx_max": cx_max, "right_anchor": anchor, "is_label": False})

    return cols


def assign_col(sp, cols):
    txt = sp["text"].strip()
    x1  = sp["bbox"][2]
    cx  = (sp["bbox"][0] + x1) / 2

    if is_numeric(txt) and len(cols) > 1:
        best_ci, min_dist = 1, 9999.0
        for i in range(1, len(cols)):
            dist = abs(x1 - cols[i]["right_anchor"])
            if dist < min_dist: min_dist, best_ci = dist, i
        if min_dist <= 20: return best_ci

    for i, col in enumerate(cols):
        if col["cx_min"] <= cx <= col["cx_max"]: return i

    centres = [(c["cx_min"] + c["cx_max"]) / 2 for c in cols]
    return min(range(len(cols)), key=lambda i: abs(cx - centres[i]))


def group_rows_table(spans):
    if not spans: return []
    srt = sorted(spans, key=lambda s: (s["bbox"][1], s["bbox"][0]))
    rows = []
    for sp in srt:
        y0, y1 = sp["bbox"][1], sp["bbox"][3]
        matched = False
        for row in rows:
            ry0 = min(s["bbox"][1] for s in row)
            ry1 = max(s["bbox"][3] for s in row)
            overlap = min(y1, ry1) - max(y0, ry0)
            h = y1 - y0; rh = ry1 - ry0
            if overlap > 0.4 * min(h, rh) or abs(y0 - ry0) < 5:
                row.append(sp); matched = True; break
        if not matched: rows.append([sp])
    res = []
    for r in sorted(rows, key=lambda row: min(s["bbox"][1] for s in row)):
        res.append(sorted(r, key=lambda s: s["bbox"][0]))
    return res


# ══════════════════════════════════════════════════════════════════════
# KEY FIX: Merge horizontally-adjacent TABLE items into groups
# ══════════════════════════════════════════════════════════════════════

def merge_table_groups(page_items, ph):
    """
    Docling often splits a wide multi-column table into multiple narrow TABLE items,
    one per column strip. Detect these by finding TABLE items whose y-ranges
    overlap significantly, then merge them into single logical table groups.
    Each group is processed as one unified table.
    Returns a new page_items list where merged groups are represented as single entries
    with a combined bbox (min-left, max-right, min-top, max-bottom).
    """
    merged = []
    skip = set()

    for i, (item_i, bbox_i) in enumerate(page_items):
        if i in skip: continue
        label_i = getattr(item_i, "label", None)

        if label_i not in TABLE_LABELS:
            merged.append((item_i, bbox_i))
            continue

        # Convert to fitz coords
        ti, bi, li, ri = doc_bbox_to_fitz(bbox_i, ph)
        h_i = bi - ti

        # Find all other TABLE items with overlapping y-range
        group_indices = [i]
        for j, (item_j, bbox_j) in enumerate(page_items):
            if j <= i or j in skip: continue
            if getattr(item_j, "label", None) not in TABLE_LABELS: continue
            tj, bj, lj, rj = doc_bbox_to_fitz(bbox_j, ph)
            h_j = bj - tj
            overlap = min(bi, bj) - max(ti, tj)
            if overlap > 0.5 * min(h_i, h_j):
                group_indices.append(j)

        if len(group_indices) == 1:
            merged.append((item_i, bbox_i))
            continue

        # Merge: create a synthetic item representing the full horizontal span
        all_bboxes = [doc_bbox_to_fitz(page_items[k][1], ph) for k in group_indices]
        merged_top   = min(b[0] for b in all_bboxes)
        merged_bot   = max(b[1] for b in all_bboxes)
        merged_left  = min(b[2] for b in all_bboxes)
        merged_right = max(b[3] for b in all_bboxes)

        for k in group_indices: skip.add(k)

        # Use a simple container to hold the merged coordinates
        class MergedTable:
            label = next(iter(TABLE_LABELS))  # any TABLE label
            def __init__(self, t, b, l, r):
                self._t, self._b, self._l, self._r = t, b, l, r

        class MergedBbox:
            def __init__(self, t, b, l, r): self.t=t; self.b=b; self.l=l; self.r=r
            coord_origin = None

        mt = MergedTable(merged_top, merged_bot, merged_left, merged_right)
        mb = MergedBbox(merged_top, merged_bot, merged_left, merged_right)
        merged.append((mt, mb))

    return merged


# ══════════════════════════════════════════════════════════════════════
# Text block renderer
# ══════════════════════════════════════════════════════════════════════

def render_text_block(fitz_spans, top, bot, left, right, body_x0, prev_bot, used):
    block_spans = spans_in_box(fitz_spans, top, bot, left, right, used=used)
    if not block_spans:
        block_spans = spans_in_box(fitz_spans, top-20, bot+20, left-20, right+20, used=used)
    if not block_spans: return "", prev_bot

    for sp in block_spans: used.add(sp["bbox"])

    lines = group_lines(block_spans)
    parts = []
    for ln in lines:
        y0 = ln[0]["bbox"][1]; y1 = max(s["bbox"][3] for s in ln)
        lh = max(1.0, y1 - y0); gap = max(0, y0 - prev_bot)
        ml = max(0, ln[0]["bbox"][0] - body_x0)
        inner = "".join(styled_span(sp) for sp in ln)
        parts.append(f'<div style="margin-top:{gap:.1f}pt; margin-left:{ml:.1f}pt; '
                     f'line-height:{lh:.1f}pt; white-space:pre;">{inner}</div>')
        prev_bot = y1
    return "\n".join(parts), prev_bot


# ══════════════════════════════════════════════════════════════════════
# Table block renderer — uses full merged bbox
# ══════════════════════════════════════════════════════════════════════

def render_table_block(fitz_spans, top, bot, left, right,
                       body_x0, body_x1, prev_bot, hrules, page_w, used,
                       next_item_top=None, ph=None):

    # Search bounds: tight vertically (only 8pt slack), full page width horizontally
    search_top = max(0, top - 8)
    if next_item_top is not None:
        search_bot = next_item_top - 2
    elif ph is not None:
        search_bot = ph - PAGE_FOOTER_ZONE
    else:
        search_bot = bot + 400
    search_bot = max(search_bot, bot + 5)

    table_spans = spans_in_box(fitz_spans, search_top, search_bot,
                               body_x0 - 40, body_x1 + 40, used=used)
    if not table_spans: return "", prev_bot

    for sp in table_spans: used.add(sp["bbox"])

    lines  = group_rows_table(table_spans)
    cols   = detect_col_structure(lines)
    n_cols = len(cols)

    col_max_w = [0.0] * n_cols
    for ln in lines:
        for sp in ln:
            ci = assign_col(sp, cols)
            sw = sp["bbox"][2] - sp["bbox"][0] + 14
            if sw > col_max_w[ci]: col_max_w[ci] = sw
    col_widths = [max(35.0, w) for w in col_max_w]

    real_top = min(s["bbox"][1] for ln in lines for s in ln)
    real_bot = max(s["bbox"][3] for ln in lines for s in ln)
    local_rules = [r for r in hrules if real_top - 10 <= r["y0"] <= real_bot + 10]

    def rule_below(y1):
        for r in local_rules:
            if 0 < r["y0"] - y1 < 18: return r
        return None

    gap_before = max(0, top - prev_bot)
    parts = []
    if gap_before > 2:
        parts.append(f'<div style="height:{gap_before:.1f}pt;"></div>')

    ml = max(0, left - body_x0)
    parts.append(f'<table style="border-collapse:collapse; margin-left:{ml:.1f}pt; '
                 f'table-layout:auto; font-family:serif; font-size:11pt;">')
    parts.append("<colgroup>")
    for w in col_widths:
        parts.append(f'<col style="width:{w:.1f}pt;"/>')
    parts.append("</colgroup>")

    prev_y = real_top
    for ln in lines:
        y0 = ln[0]["bbox"][1]; y1 = max(s["bbox"][3] for s in ln)
        row_gap = y0 - prev_y; lh = max(1.0, y1 - y0)

        if row_gap > 5:
            parts.append(f'<tr><td colspan="{n_cols}" style="padding:0; '
                         f'height:{row_gap:.1f}pt; border:none; line-height:0;"></td></tr>')

        matched_rule = rule_below(y1)
        cells = defaultdict(list)
        for sp in ln: cells[assign_col(sp, cols)].append(sp)

        parts.append("<tr>")
        for c in range(n_cols):
            cspans = cells.get(c, [])
            ctext  = "".join(s["text"] for s in cspans).strip()

            if c == 0: align = "left"
            elif is_numeric(ctext) or ctext in ("-", "\u2013", "\u2014", ""): align = "right"
            else: align = "center"

            bb = ""
            if matched_rule and c > 0:
                bb = ("border-bottom:3pt double #000000;"
                      if matched_rule["kind"] == "double"
                      else "border-bottom:1pt solid #000000;")

            if cspans:
                dom = cspans[0]
                td_css = (f"padding:0 6pt; border:none; {bb} "
                          f"text-align:{align}; vertical-align:bottom; "
                          f"white-space:nowrap; line-height:{lh:.1f}pt; {span_css(dom)}")
                inner = "".join(styled_span(s) for s in cspans)
            else:
                td_css = (f"padding:0 6pt; border:none; {bb} "
                          f"text-align:{align}; vertical-align:bottom; "
                          f"white-space:nowrap; line-height:11pt;")
                inner = "&#160;"

            parts.append(f'<td style="{td_css}">{inner}</td>')
        parts.append("</tr>")
        prev_y = y1

    parts.append("</table>")
    return "\n".join(parts), real_bot


# ══════════════════════════════════════════════════════════════════════
# Main converter
# ══════════════════════════════════════════════════════════════════════

# Shared lock for Docling document access (image extraction is not thread-safe)
docling_lock = threading.Lock()

def pdf_to_xhtml(pdf_path, output_path, progress_callback=None):
    print(f"[v22] Converting: {pdf_path}")

    # Constraint memory usage by limiting thread counts for underlying ML libraries
    num_threads = "1"
    os.environ["OMP_NUM_THREADS"] = num_threads
    os.environ["OPENBLAS_NUM_THREADS"] = num_threads
    os.environ["MKL_NUM_THREADS"] = num_threads

    def report_progress(pct, msg):
        if progress_callback:
            try: progress_callback(pct, msg)
            except TypeError: progress_callback(pct)

    def heartbeat_worker(stop_event, start_pct, end_pct, msg, interval=3):
        curr = start_pct
        while not stop_event.is_set() and curr < end_pct:
            time.sleep(interval)
            if not stop_event.is_set():
                curr += 1
                report_progress(curr, msg)

    report_progress(5, "Initializing conversion engine...")

    # Smart OCR: Determine if OCR is actually needed
    fitz_doc_check = fitz.open(pdf_path)
    text_sample = ""
    for i in range(min(5, len(fitz_doc_check))):
        text_sample += fitz_doc_check[i].get_text()
    
    # If we find more than 200 characters of text, assume searchable and skip heavy OCR
    use_ocr = len(text_sample.strip()) < 200
    fitz_doc_check.close()

    print(f"  [v22] Native text detected: {len(text_sample)}. OCR Enabled: {use_ocr}")

    pipeline_options = PdfPipelineOptions(do_ocr=use_ocr)
    pipeline_options.generate_picture_images = True

    report_progress(10, "Starting chunked document conversion...")

    items_by_page = defaultdict(list)
    docling_pages = {}
    
    fitz_main = fitz.open(pdf_path)
    total_pages = len(fitz_main)
    CHUNK_SIZE = 5

    for start_p in range(0, total_pages, CHUNK_SIZE):
        end_p = min(start_p + CHUNK_SIZE, total_pages)
        chunk_msg = f"Processing pages {start_p+1} to {end_p} of {total_pages}..."
        print(f"  [v22] {chunk_msg}")
        report_progress(10 + int((start_p / total_pages) * 40), chunk_msg)

        # Create a temp chunk PDF
        chunk_pdf_path = f"{pdf_path}_chunk_{start_p}.pdf"
        chunk_doc = fitz.open()
        chunk_doc.insert_pdf(fitz_main, from_page=start_p, to_page=end_p-1)
        chunk_doc.save(chunk_pdf_path)
        chunk_doc.close()

        try:
            # Re-initialize converter per chunk to ensure memory is released
            converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(
                    pipeline_options=pipeline_options)}
            )
            doc_chunk = converter.convert(chunk_pdf_path).document
            
            for item, _ in doc_chunk.iterate_items():
                if not hasattr(item, "prov") or not item.prov: continue
                pv = item.prov[0]
                # Map relative chunk page back to global page number
                global_p = start_p + pv.page_no
                items_by_page[global_p].append((item, pv.bbox))
            
            for pno, pinfo in doc_chunk.pages.items():
                docling_pages[start_p + pno] = pinfo
                
            del doc_chunk
            del converter
        finally:
            if os.path.exists(chunk_pdf_path):
                os.remove(chunk_pdf_path)
            gc.collect()

    fitz_main.close()
    
    report_progress(30, "Document chunks analyzed, extracting layout...")

    output_dir = os.path.dirname(output_path) or "."
    images_dir = os.path.join(output_dir, "images")
    os.makedirs(images_dir, exist_ok=True)

    all_pages  = sorted(docling_pages.keys())

    report_progress(40, f"Processing {len(all_pages)} pages...")

    # Extract all PyMuPDF spans sequentially BEFORE the thread pool
    fitz_doc = fitz.open(pdf_path)
    page_data = {}
    for page_no in all_pages:
        page_info  = docling_pages[page_no]
        pw, ph     = page_info.size.width, page_info.size.height
        fitz_page  = fitz_doc[page_no - 1]
        fitz_spans = get_fitz_spans(fitz_page)
        hrules     = get_hrules(fitz_page)
        page_data[page_no] = (pw, ph, fitz_spans, hrules)
    fitz_doc.close()

    last_page = max(all_pages) if all_pages else 0
    pages_html = [None] * len(all_pages)
    report_progress(50, "Rendering page content to XHTML...")

    def process_page(idx, page_no):
        # ... (rest of process_page remains same)
        try:
            pw, ph, fitz_spans, hrules = page_data[page_no]

            body_spans = [s for s in fitz_spans
                          if s["size"] >= 9 and s["bbox"][1] > PAGE_HEADER_ZONE]
            body_x0 = min((s["bbox"][0] for s in body_spans), default=72.0)
            body_x1 = max((s["bbox"][2] for s in body_spans), default=pw - 72.0)
            text_width = body_x1 - body_x0

            def item_top(pair):
                _, bbox = pair
                t, b, l, r = doc_bbox_to_fitz(bbox, ph)
                return t

            # Sort items top-to-bottom, then MERGE adjacent TABLE columns
            raw_items  = sorted(items_by_page.get(page_no, []), key=item_top)
            page_items = merge_table_groups(raw_items, ph)

            page_parts = []
            prev_bot   = 0.0
            used       = set()

            for item_idx, (item, bbox) in enumerate(page_items):
                label = getattr(item, "label", None)

                # For MergedTable, bbox coords are already in fitz space
                if hasattr(bbox, '_t'):
                    top, bot, left, right = bbox._t, bbox._b, bbox._l, bbox._r
                else:
                    top, bot, left, right = doc_bbox_to_fitz(bbox, ph)

                if bot - top < 1 or right - left < 1: continue

                is_hdr = top < PAGE_HEADER_ZONE
                is_ftr = bot > ph - PAGE_FOOTER_ZONE

                next_top = None
                for nxt_item, nxt_bbox in page_items[item_idx + 1:]:
                    if hasattr(nxt_bbox, '_t'):
                        nt, nb = nxt_bbox._t, nxt_bbox._b
                    else:
                        nt, nb, nl, nr = doc_bbox_to_fitz(nxt_bbox, ph)
                    if nb - nt >= 1: next_top = nt; break

                if label in TEXT_LABELS:
                    html, prev_bot = render_text_block(
                        fitz_spans, top, bot, left, right, body_x0, prev_bot, used)
                    if html.strip():
                        if is_hdr or is_ftr:
                            page_parts.append(f'<div style="font-size:8pt;color:#555;">{html}</div>')
                        else:
                            page_parts.append(html)

                elif label in TABLE_LABELS:
                    html, prev_bot = render_table_block(
                        fitz_spans, top, bot, left, right,
                        body_x0, body_x1, prev_bot, hrules, pw, used,
                        next_item_top=next_top, ph=ph)
                    if html.strip():
                        page_parts.append(html)

                elif label in PICTURE_LABELS:
                    iw, ih = right - left, bot - top
                    if iw > 0 and ih > 0:
                        img_name = f"page{page_no}_pic_{id(item)}.png"
                        img_path = os.path.join(images_dir, img_name)
                        try:
                            img_data = getattr(item, "image", None)
                            pil = None
                            if img_data is not None:
                                pil = (img_data.pil_image
                                       if hasattr(img_data, "pil_image")
                                       else (img_data if hasattr(img_data, "save") else None))
                            if pil is None:
                                with docling_lock:
                                    pil = item.get_image(doc_docling)
                            
                            if pil:
                                pil.save(img_path)
                                gap = max(0, top - prev_bot)
                                ml  = max(0, left - body_x0)
                                page_parts.append(
                                    f'<div style="margin-top:{gap:.1f}pt; margin-left:{ml:.1f}pt;">'
                                    f'<img src="images/{img_name}" '
                                    f'style="width:{iw:.1f}pt; height:{ih:.1f}pt; display:block;"/></div>'
                                )
                                prev_bot = bot
                        except Exception as e:
                            print(f"  [WARN] pic page {page_no}: {e}")

            # Standalone horizontal rules
            table_bboxes = []
            for item2, bbox2 in page_items:
                if getattr(item2, "label", None) in TABLE_LABELS:
                    if hasattr(bbox2, '_t'):
                        table_bboxes.append((bbox2._t, bbox2._b, bbox2._l, bbox2._r))
                    else:
                        table_bboxes.append(doc_bbox_to_fitz(bbox2, ph))

            for rule in sorted(hrules, key=lambda r: r["y0"]):
                ry = rule["y0"]
                in_table = any(t - 5 <= ry <= b + 5 for t, b, l, r in table_bboxes)
                if not in_table:
                    ml = max(0, rule["x0"] - body_x0)
                    page_parts.append(
                        f'<div style="margin-left:{ml:.1f}pt; width:{rule["w"]:.1f}pt; '
                        f'height:{rule["stroke"]:.1f}pt; background-color:{rule["color"]}; '
                        f'line-height:0; font-size:0; margin-top:2pt;"></div>'
                    )

            pb = "" if page_no == last_page else "page-break-after:always;"
            res_html = (
                f'<div style="width:{text_width:.1f}pt; margin:0 auto; '
                f'{pb} padding-top:4pt;">\n'
                + "\n".join(page_parts)
                + "\n</div>"
            )
            return idx, res_html
        except Exception as e:
            print(f"  [ERROR] processing page {page_no}: {e}")
            return idx, ""

    def item_processor(idx, page_no):
        """Wrapper to call process_page and handle any unexpected loop errors."""
        try:
            return process_page(idx, page_no)
        except Exception as e:
            print(f"  [CRITICAL ERROR] Page {page_no} task failed: {e}")
            return idx, f"<!-- Critical error in page {page_no} task: {e} -->"

    completed = 0
    num_pages = len(all_pages)

    if num_pages > 50:
        print(f"  [v22] {num_pages} pages detected. Using limited multithreading (2 workers) to save memory...")
        max_workers = 2
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(item_processor, idx, pno): idx for idx, pno in enumerate(all_pages)}
            for future in concurrent.futures.as_completed(futures):
                try:
                    idx, res_html = future.result()
                    pages_html[idx] = res_html or f"<!-- Empty result for page {all_pages[idx]} -->"
                except Exception as e:
                    # This handles exceptions raised by item_processor itself (unlikely due to its own try-except)
                    idx = futures[future]
                    print(f"  [ERROR] Future for page {all_pages[idx]} failed: {e}")
                    pages_html[idx] = f"<!-- Future failure on page {all_pages[idx]}: {e} -->"
                
                completed += 1
                pct_done = int((completed / num_pages) * 50) + 50
                report_progress(pct_done, f"Processing page {completed} of {num_pages}...")
    else:
        print(f"  [v22] {num_pages} pages detected. Using sequential processing...")
        for idx, pno in enumerate(all_pages):
            idx, res_html = item_processor(idx, pno)
            pages_html[idx] = res_html or f"<!-- Empty result for page {pno} -->"
            completed += 1
            pct_done = int((completed / num_pages) * 50) + 50
            report_progress(pct_done, f"Processing page {completed} of {num_pages}...")

    # Verify no pages were missed
    missing_indices = [i for i, p in enumerate(pages_html) if p is None]
    if missing_indices:
        print(f"  [ERROR] {len(missing_indices)} pages were missed in processing: {[all_pages[i] for i in missing_indices]}")
        for i in missing_indices:
            pages_html[i] = f"<!-- Page {all_pages[i]} was missed during conversion -->"

    sep = '\n<hr style="border:none;border-top:1px dashed #bbb;margin:16pt 0;"/>\n'
    doc_html = "\n".join([
        '<?xml version="1.0" encoding="utf-8"?>',
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"',
        '  "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">',
        '<html xmlns="http://www.w3.org/1999/xhtml">',
        '<head>',
        '  <meta http-equiv="Content-Type" content="text/html;charset=utf-8"/>',
        '  <title>Converted PDF</title>',
        '  <style>',
        '    * { box-sizing:border-box; margin:0; padding:0; }',
        '    body { background:#ffffff; margin:0; padding:20pt 0; }',
        '    @media print {',
        '      body { padding:0; }',
        '      div[style*="page-break-after:always"] { page-break-after:always; }',
        '    }',
        '  </style>',
        '</head>',
        '<body>',
        sep.join([p for p in pages_html if p]),
        '</body>',
        '</html>',
    ])

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(doc_html)

    print(f"[v22] Done -> {output_path}")


def process_all_pdfs(input_folder="pdfs", output_folder="output_v22"):
    os.makedirs(output_folder, exist_ok=True)
    pdfs = [f for f in os.listdir(input_folder) if f.lower().endswith(".pdf")]
    if not pdfs:
        print("No PDF files found."); return
    for fname in pdfs:
        base = fname.rsplit(".", 1)[0]
        pdf_to_xhtml(
            os.path.join(input_folder, fname),
            os.path.join(output_folder, base + ".xhtml"),
        )

if __name__ == "__main__":
    process_all_pdfs()