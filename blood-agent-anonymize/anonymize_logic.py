import re
from typing import List, Dict, Any
from gliner import GLiNER


GLINER_MODEL_NAME = "urchade/gliner_multi-v2.1"

GLINER_LABELS = [
    "person name",
    "date of birth",
    "phone number",
    "personal ID number",
    "patient ID",
    "medical record number",
    "address",
    "email address",
]


GLINER_THRESHOLD = 0.3

_gliner_engine = None


def _get_engine() -> GLiNER:
    """Returns the single GLiNER model instance used for all requests."""
    global _gliner_engine

    if _gliner_engine is None:
        _gliner_engine = GLiNER.from_pretrained(GLINER_MODEL_NAME)

    return _gliner_engine


REGEX_PATTERNS = {
    "personal ID number": re.compile(
        r"\b\d{13}\b|\b\d{3}-\d{2}-\d{4}\b"
    ),

    "email address": re.compile(
        r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"
    ),

    "phone number": re.compile(
        r"(?:\+389|0)\s?\d{2}\s?\d{3}\s?\d{3}\b"
        r"|\+1\s?\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b"
        r"|\(\d{3}\)\s?\d{3}[-.\s]?\d{4}\b"
    ),

    "patient ID": re.compile(
        r"(?i)\b(?:patient\s*(?:id|no|number)|patient\s*identifier)"
        r"\s*[:#-]?\s*[A-Z0-9-]+\b"
    ),

    "medical record number": re.compile(
        r"(?i)\b(?:medical\s*record\s*(?:no|number|id)|MRN)"
        r"\s*[:#-]?\s*[A-Z0-9-]+\b"
    ),

    "person name": re.compile(
        r"(?:Др|д-р|Проф\.\s*д-р)\s+[А-Ш][а-ш]+\s+[А-Ш][а-ш]+"
        r"|(?:Dr\.?|Prof\.?\s*Dr\.?)\s+[A-Z][a-z]+\s+[A-Z][a-z]+"
    ),
}

def _regex_matches(text: str) -> List[Dict[str, Any]]:
    matches = []

    for label, pattern in REGEX_PATTERNS.items():
        for m in pattern.finditer(text):
            matches.append({
                "start": m.start(),
                "end": m.end(),
                "label": label,
                "source": "regex",
            })

    return matches


def _is_plausible_match(label: str, detected_text: str) -> bool:
    """
    Rejects GLiNER detections whose content doesn't
    match what the label structurally requires.
    """

    text = detected_text.strip()

    if label == "date of birth":
        return bool(
            re.fullmatch(
                r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}",
                text,
            )
            or re.fullmatch(
                r"\d{4}[./-]\d{1,2}[./-]\d{1,2}",
                text,
            )
        )

    if label == "email address":
        return "@" in text

    if label == "phone number":
        digits = re.sub(r"\D", "", text)
        return 9 <= len(digits) <= 15

    if label == "personal ID number":
        digits = re.sub(r"\D", "", text)
        return len(digits) == 13 or len(digits) == 9

    return True


CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


def _chunk_text(text: str) -> List[tuple]:
    """Splits text into overlapping chunks, returning (chunk_text, offset) pairs."""
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        chunks.append((text[start:end], start))
        if end == len(text):
            break
        start = end - CHUNK_OVERLAP
    return chunks


def _run_gliner_pass(engine: GLiNER, text: str, offset: int = 0) -> List[Dict[str, Any]]:
    entities = engine.predict_entities(text, GLINER_LABELS, threshold=GLINER_THRESHOLD)
    return [
        {"start": e["start"] + offset, "end": e["end"] + offset, "label": e["label"], "source": "gliner"}
        for e in entities
        if _is_plausible_match(e["label"], e["text"])
    ]


def _gliner_matches(text: str) -> List[Dict[str, Any]]:

    engine = _get_engine()
    all_matches = []

    for chunk_text, offset in _chunk_text(text):
        all_matches += _run_gliner_pass(engine, chunk_text, offset)
        all_matches += _run_gliner_pass(engine, chunk_text.title(), offset)

    return all_matches


def _merge_spans(spans: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Removes overlapping spans, preferring regex matches (more reliable for
    strictly-formatted data) over GLiNER matches when they overlap.
    """

    spans_sorted = sorted(
        spans,
        key=lambda s: (s["start"], s["source"] != "regex"),
    )

    merged: List[Dict[str, Any]] = []

    for span in spans_sorted:
        overlaps = any(
            span["start"] < m["end"]
            and span["end"] > m["start"]
            for m in merged
        )

        if not overlaps:
            merged.append(span)

    return merged


_LABEL_TAGS = {
    "person name": "<PERSON>",
    "date of birth": "<DATE_OF_BIRTH>",
    "phone number": "<PHONE>",
    "personal ID number": "<ID>",
    "patient ID": "<PATIENT_ID>",
    "medical record number": "<MEDICAL_RECORD_NUMBER>",
    "address": "<ADDRESS>",
    "email address": "<EMAIL>",
}


def anonymize_text(text: str, language: str = "mk") -> dict:
    """
    Detects and masks personal data in the given text, combining a
    local multilingual NER model (GLiNER) with regex patterns for
    strictly-formatted data that the model sometimes misses or mislabels.
    """

    if language not in ("mk", "en"):
        raise ValueError(
            f"Unsupported language: '{language}'. "
            "Allowed values: 'mk' or 'en'."
        )

    if not text:
        return {
            "anonymized_text": "",
            "language": language,
            "entities_found": 0,
        }

    all_spans = _gliner_matches(text) + _regex_matches(text)

    merged_spans = _merge_spans(all_spans)

    merged_spans.sort(
        key=lambda s: s["start"],
        reverse=True,
    )

    anonymized = text

    for span in merged_spans:
        tag = _LABEL_TAGS.get(
            span["label"],
            "<PII>",
        )

        anonymized = (
            anonymized[:span["start"]]
            + tag
            + anonymized[span["end"]:]
        )

    return {
        "anonymized_text": anonymized,
        "language": language,
        "entities_found": len(merged_spans),
    }