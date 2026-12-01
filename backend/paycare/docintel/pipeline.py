"""Stages 2–4 (document analysis, extraction, evidence) as one callable for the orchestrator."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from paycare.docintel import ocr
from paycare.docintel.analyze import DocumentAnalysis, analyze_pdf
from paycare.docintel.evidence import FieldEvidence, build_evidence, summarize, verification_map
from paycare.docintel.extract import ExtractionOutcome, extract
from paycare.docintel.llm import ChatClient


@dataclass
class DocIntelResult:
    analysis: DocumentAnalysis
    extraction: ExtractionOutcome
    evidence: dict[str, FieldEvidence]
    verification: dict[str, str]
    ocr_used: bool
    timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def evidence_summary(self) -> dict[str, int]:
        return summarize(self.evidence)


def analyze(pdf: bytes) -> tuple[DocumentAnalysis, int]:
    t = time.perf_counter()
    a = analyze_pdf(pdf)
    return a, int((time.perf_counter() - t) * 1000)


def run_extraction(analysis: DocumentAnalysis, client: ChatClient) -> tuple[ExtractionOutcome, int]:
    t = time.perf_counter()
    out = extract(analysis, client)
    return out, int((time.perf_counter() - t) * 1000)


def run_evidence(analysis: DocumentAnalysis, extraction: ExtractionOutcome, use_ocr: bool | None = None,
                 pdf: bytes | None = None) -> tuple[dict[str, FieldEvidence], bool, int]:
    t = time.perf_counter()
    use_ocr = ocr.tesseract_available() if use_ocr is None else use_ocr
    ocr_words = None
    crop_reader = None
    if analysis.is_scanned and use_ocr:
        pngs = ocr.render_for_ocr(pdf) if pdf is not None else [p.png for p in analysis.pages]
        ocr_words = [w for n, png in enumerate(pngs, start=1) for w in ocr.ocr_page(png, n)]
        crop_reader = ocr.read_crop
    ev = build_evidence(extraction.canonical, analysis, ocr_words=ocr_words, regions=extraction.regions,
                        crop_reader=crop_reader)
    return ev, bool(ocr_words is not None), int((time.perf_counter() - t) * 1000)


def run(pdf: bytes, client: ChatClient, use_ocr: bool | None = None) -> DocIntelResult:
    analysis, t1 = analyze(pdf)
    if analysis.error:
        raise ValueError(analysis.error)
    extraction, t2 = run_extraction(analysis, client)
    evidence, used, t3 = run_evidence(analysis, extraction, use_ocr, pdf)
    return DocIntelResult(analysis, extraction, evidence, verification_map(evidence), used,
                          {"document": t1, "extraction": t2, "evidence": t3})
