"""
ensemble_pipeline.py
--------------------
Unified 4-Layer Ensemble Pipeline
Orchestrates: Identification → Extraction → Mapping → Review Queue
Drop-in enhancement for the existing FIntag project.
"""

import json
from dataclasses import dataclass, field, asdict
from typing import Optional
from pathlib import Path

from .llm_identifier import sliding_window_scan, identify_section
from .llm_extractor import extract_line_items, extract_note, build_note_index
from .llm_mapper import map_label_to_xbrl, map_batch


# ── Data Classes ──────────────────────────────────────────────────────────────

@dataclass
class LineItemResult:
    raw_label: str
    xbrl_key: Optional[str]
    confidence: float
    method: str                     # exact / fuzzy / spacy / llm / unmappable
    section: str
    column: str                     # Group / Company / single
    year: str
    value: Optional[float]
    note_ref: Optional[str]
    needs_review: bool = False
    alternative_key: Optional[str] = None


@dataclass
class SectionResult:
    section: str
    report_type: str
    language_detected: str
    start_position: int
    confidence: float
    line_items: list[LineItemResult] = field(default_factory=list)
    notes_linked: dict = field(default_factory=dict)


@dataclass
class PipelineOutput:
    source_file: str
    sections: list[SectionResult] = field(default_factory=list)
    review_queue: list[LineItemResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


# ── Main Pipeline ─────────────────────────────────────────────────────────────

class EnsemblePipeline:
    """
    Full pipeline: raw XHTML text → structured XBRL-mapped financial data.

    Usage:
        pipeline = EnsemblePipeline(xbrl_keys=list(FIELD_MAPPING.keys()))
        output = pipeline.run(xhtml_text, source_file="annual_report.pdf")
        pipeline.save(output, "output.json")
    """

    def __init__(
        self,
        xbrl_keys: list[str],
        fuzzy_threshold: float = 0.85,
        spacy_threshold: float = 0.80,
        llm_threshold: float = 0.55,
        min_section_confidence: float = 0.65,
        top_candidates: int = 20,
    ):
        self.xbrl_keys = xbrl_keys
        self.fuzzy_threshold = fuzzy_threshold
        self.spacy_threshold = spacy_threshold
        self.llm_threshold = llm_threshold
        self.min_section_confidence = min_section_confidence
        self.top_candidates = top_candidates

    def run(self, text: str, source_file: str = "unknown") -> PipelineOutput:
        """
        Run the full pipeline on extracted XHTML text.

        Args:
            text:        Raw text extracted from XHTML (Phase 1 output)
            source_file: Original filename for logging

        Returns:
            PipelineOutput with all sections, line items, and review queue
        """
        output = PipelineOutput(source_file=source_file)
        stats = {
            "total_items": 0,
            "exact_matches": 0,
            "fuzzy_matches": 0,
            "spacy_matches": 0,
            "llm_matches": 0,
            "needs_review": 0,
            "unmappable": 0,
            "sections_detected": 0,
        }

        # ── Step 1: Section Detection ──────────────────────────────────────────
        print(f"[Pipeline] Scanning sections in {source_file}...")
        section_boundaries = sliding_window_scan(
            text,
            window_size=600,
            step_size=450,
            min_confidence=self.min_section_confidence,
        )

        if not section_boundaries:
            output.errors.append("No sections detected — document may be non-standard")
            # Fallback: treat entire document as one unknown section
            section_boundaries = [{"position": 0, "section_info": {
                "section": "UNKNOWN", "confidence": 0.5,
                "report_type": "unknown", "language_detected": "Unknown",
            }}]

        stats["sections_detected"] = len(section_boundaries)
        print(f"[Pipeline] Detected {len(section_boundaries)} sections")

        # ── Step 2: Extract & Map Each Section ────────────────────────────────
        for i, boundary in enumerate(section_boundaries):
            section_info = boundary["section_info"]
            section_name = section_info["section"]
            start_pos = boundary["position"]

            # Slice text for this section (up to next boundary)
            end_pos = (
                section_boundaries[i + 1]["position"]
                if i + 1 < len(section_boundaries)
                else len(text)
            )
            section_text = text[start_pos:end_pos]

            # Skip non-financial sections
            if section_name in ("AUDIT_REPORT", "DIRECTORS_STATEMENT",
                                 "COMPILATION_REPORT", "UNKNOWN"):
                continue

            print(f"[Pipeline] Processing {section_name} "
                  f"({len(section_text)} chars)...")

            # ── Step 2a: Extract line items ────────────────────────────────
            try:
                extraction = extract_line_items(section_text, section=section_name)
            except Exception as e:
                output.errors.append(f"{section_name}: extraction failed — {e}")
                continue

            columns = extraction.get("columns_detected", ["single"])
            years = extraction.get("years_detected", [])
            raw_items = extraction.get("line_items", [])

            # ── Step 2b: Map each item to XBRL ────────────────────────────
            section_result = SectionResult(
                section=section_name,
                report_type=section_info.get("report_type", "unknown"),
                language_detected=section_info.get("language_detected", "Unknown"),
                start_position=start_pos,
                confidence=section_info.get("confidence", 0.0),
            )

            for raw_item in raw_items:
                raw_label = raw_item.get("raw_label", "")
                values = raw_item.get("values", {})
                note_ref = raw_item.get("note_ref")

                # Map label once (reused across all columns/years)
                mapping = map_label_to_xbrl(
                    raw_label,
                    self.xbrl_keys,
                    section=section_name,
                    fuzzy_threshold=self.fuzzy_threshold,
                    spacy_threshold=self.spacy_threshold,
                    llm_threshold=self.llm_threshold,
                    top_candidates=self.top_candidates,
                )

                # Create a result per (column, year) combination
                for col_year, val in values.items():
                    # Parse "Group_2024" → column="Group", year="2024"
                    parts = col_year.split("_", 1)
                    column = parts[0] if len(parts) == 2 else "single"
                    year = parts[1] if len(parts) == 2 else col_year

                    item_result = LineItemResult(
                        raw_label=raw_label,
                        xbrl_key=mapping.get("xbrl_key"),
                        confidence=mapping.get("confidence", 0.0),
                        method=mapping.get("method", "unknown"),
                        section=section_name,
                        column=column,
                        year=year,
                        value=val,
                        note_ref=note_ref,
                        needs_review=mapping.get("needs_review", False),
                        alternative_key=mapping.get("alternative_key"),
                    )

                    section_result.line_items.append(item_result)

                    # Update stats
                    stats["total_items"] += 1
                    method = mapping.get("method", "unknown")
                    if method == "exact":
                        stats["exact_matches"] += 1
                    elif method == "fuzzy":
                        stats["fuzzy_matches"] += 1
                    elif method == "spacy":
                        stats["spacy_matches"] += 1
                    elif "llm" in method:
                        stats["llm_matches"] += 1
                    elif method == "unmappable":
                        stats["unmappable"] += 1

                    if item_result.needs_review:
                        stats["needs_review"] += 1
                        output.review_queue.append(item_result)

            output.sections.append(section_result)

        output.stats = stats
        self._print_summary(stats, source_file)
        return output

    @staticmethod
    def save(output: PipelineOutput, path: str) -> None:
        """Save pipeline output to JSON."""
        data = {
            "source_file": output.source_file,
            "stats": output.stats,
            "sections": [
                {
                    "section": s.section,
                    "report_type": s.report_type,
                    "language_detected": s.language_detected,
                    "confidence": s.confidence,
                    "line_items": [asdict(item) for item in s.line_items],
                }
                for s in output.sections
            ],
            "review_queue": [asdict(item) for item in output.review_queue],
            "errors": output.errors,
        }
        Path(path).write_text(json.dumps(data, indent=2, default=str))
        print(f"[Pipeline] Saved output → {path}")

    @staticmethod
    def _print_summary(stats: dict, source_file: str) -> None:
        total = stats["total_items"]
        if total == 0:
            print("[Pipeline] No items extracted.")
            return

        print(f"\n{'='*55}")
        print(f"  Pipeline Summary: {source_file}")
        print(f"{'='*55}")
        print(f"  Sections detected:  {stats['sections_detected']}")
        print(f"  Total items:        {total}")
        print(f"  Exact matches:      {stats['exact_matches']} "
              f"({stats['exact_matches']/total*100:.1f}%)")
        print(f"  Fuzzy matches:      {stats['fuzzy_matches']} "
              f"({stats['fuzzy_matches']/total*100:.1f}%)")
        print(f"  spaCy matches:      {stats['spacy_matches']} "
              f"({stats['spacy_matches']/total*100:.1f}%)")
        print(f"  LLM matches:        {stats['llm_matches']} "
              f"({stats['llm_matches']/total*100:.1f}%)")
        print(f"  Unmappable:         {stats['unmappable']}")
        print(f"  Needs review:       {stats['needs_review']}")
        print(f"{'='*55}\n")


# ── Integration Helper ─────────────────────────────────────────────────────────

def run_on_existing_project(
    xhtml_text: str,
    source_file: str,
    field_mapping: dict,        # Pass your FIELD_MAPPING from mapping_config.py
    output_path: Optional[str] = None,
) -> PipelineOutput:
    """
    Drop-in entry point for the existing FIntag project.

    Replace your current extraction call with this function.

    Example:
        from mapping_config import FIELD_MAPPING
        from ensemble_pipeline import run_on_existing_project

        output = run_on_existing_project(
            xhtml_text=my_xhtml,
            source_file="Xtong_2025.pdf",
            field_mapping=FIELD_MAPPING,
            output_path="output/Xtong_2025_result.json",
        )
    """
    xbrl_keys = list(field_mapping.keys())

    pipeline = EnsemblePipeline(
        xbrl_keys=xbrl_keys,
        fuzzy_threshold=0.85,
        spacy_threshold=0.80,
        llm_threshold=0.55,
        min_section_confidence=0.65,
        top_candidates=20,
    )

    output = pipeline.run(xhtml_text, source_file=source_file)

    if output_path:
        EnsemblePipeline.save(output, output_path)

    return output
