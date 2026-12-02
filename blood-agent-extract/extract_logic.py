import os
from pathlib import Path
from typing import List

import numpy as np
from PIL import Image
from pdf2image import convert_from_path
from paddleocr import PaddleOCR


REC_MODEL_NAME = "cyrillic_PP-OCRv5_mobile_rec"

_ocr_engine = None


def _get_engine() -> PaddleOCR:
    """Returns the single PaddleOCR instance used for all requests."""
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = PaddleOCR(
            text_recognition_model_name=REC_MODEL_NAME,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
    return _ocr_engine



def _pdf_to_images(path: str, dpi: int = 250) -> List[Image.Image]:
    poppler_bin = os.getenv("POPPLER_PATH") or None
    return convert_from_path(path, dpi=dpi, poppler_path=poppler_bin)


def _file_to_images(filepath: str) -> List[Image.Image]:
    suffix = Path(filepath).suffix.lower()
    if suffix == ".pdf":
        return _pdf_to_images(filepath)
    return [Image.open(filepath).convert("RGB")]


def extract_text(filepath: str, language: str = "mk") -> dict:
    """
    Extracts text from a document (PDF or image) using a single, Cyrillic-capable
    local OCR model that has been confirmed to work well for both Macedonian
    and English lab documents.

    """
    if language not in ("mk", "en"):
        raise ValueError(f"Unsupported language: '{language}'. Allowed values: 'mk' or 'en'.")

    engine = _get_engine()
    images = _file_to_images(filepath)

    all_lines: List[str] = []
    all_scores: List[float] = []

    for img in images:
        img_array = np.array(img)
        result = engine.predict(img_array)

        for page_result in result:
            texts = page_result.get("rec_texts", [])
            scores = page_result.get("rec_scores", [])
            all_lines.extend(texts)
            all_scores.extend(scores)

    full_text = "\n".join(all_lines)
    avg_confidence = round(sum(all_scores) / len(all_scores), 4) if all_scores else 0.0

    return {
        "text": full_text,
        "language": language,
        "model": REC_MODEL_NAME,
        "pages_processed": len(images),
        "lines_detected": len(all_lines),
        "avg_confidence": avg_confidence,
    }