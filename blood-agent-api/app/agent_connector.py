from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

import logging

logger = logging.getLogger(__name__)

import requests
from starlette.concurrency import run_in_threadpool

from storage.minio_storage import MinioConfig, client, ensure_bucket, put_original, put_text, put_anon_text
from src.tools.preview import create_preview_and_store
from src.tools.txt_to_json import parse_to_json
from src.tools.loinc_validation import validate_and_enrich_loinc_codes
from src.model_config import get_model_config
from db.sqlite_db import (
    insert_record,
    set_original_pointer,
    set_preview_image_key,
    set_status,
    set_text_pointer,
    set_anonymized_text_pointer,
    set_error,
    set_filename,
    get_record,
)

EXTRACT_SERVICE_URL = os.getenv("EXTRACT_SERVICE_URL", "http://blood-agent-extract:8002")
ANONYMIZE_SERVICE_URL = os.getenv("ANONYMIZE_SERVICE_URL", "http://blood-agent-anonymize:8003")


def _call_extract_service(filepath: str, language: str) -> str:
    """
    Calls the local Extract microservice (OCR) over HTTP, sending the
    document as a multipart file upload, and returns the extracted text.
    """
    with open(filepath, "rb") as f:
        files = {"file": (os.path.basename(filepath), f)}
        data = {"language": language}
        response = requests.post(f"{EXTRACT_SERVICE_URL}/extract", files=files, data=data, timeout=300)
    response.raise_for_status()
    return response.json()["text"]


def _call_anonymize_service(text: str, language: str) -> str:
    """
    Calls the local Anonymize microservice over HTTP, sending the raw text
    as JSON, and returns the anonymized text.
    """
    response = requests.post(
        f"{ANONYMIZE_SERVICE_URL}/anonymize",
        json={"text": text, "language": language},
        timeout=1200,
    )
    response.raise_for_status()
    return response.json()["anonymized_text"]


def _run_pipeline_sync(prompt: str, file_bytes: bytes, filename: str, language: str = "mk") -> Dict[str, Any]:
    suffix = Path(filename).suffix or ".bin"
    tmp_filepath = None

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(file_bytes)
        tmp_filepath = tmp_file.name

    cfg = MinioConfig()
    mc = client(cfg)
    model_config = get_model_config()

    ensure_bucket(mc, cfg.bronze_bucket)
    ensure_bucket(mc, cfg.silver_bucket)

    doc_id = str(uuid.uuid4())
    insert_record(doc_id, bucket=cfg.bronze_bucket, key=None, status="created", filename=filename)

    try:
        try:
            set_filename(doc_id, filename)
        except Exception:
            pass

        orig_key, _ctype, _etag, _size = put_original(mc, cfg.bronze_bucket, tmp_filepath, doc_id)
        set_original_pointer(doc_id, cfg.bronze_bucket, orig_key)
        set_status(doc_id, "original_stored")

        try:
            preview_key = create_preview_and_store(mc, cfg, doc_id, tmp_filepath)
            if preview_key:
                set_preview_image_key(doc_id, preview_key, bucket=cfg.bronze_bucket)
        except Exception:
            pass


        extracted_text = _call_extract_service(tmp_filepath, language)
        text_key, _etag2 = put_text(mc, cfg.bronze_bucket, doc_id, extracted_text)
        set_text_pointer(doc_id, key=text_key, bucket=cfg.bronze_bucket)
        set_status(doc_id, "extracted")


        anonymized_text = _call_anonymize_service(extracted_text, language)
        anon_key, _etag3 = put_anon_text(mc, cfg.silver_bucket, doc_id, anonymized_text)
        set_anonymized_text_pointer(doc_id, key=anon_key, bucket=cfg.silver_bucket)
        set_status(doc_id, "anonymized")


        # Steps 4-5 are LLM-based. The local steps (extract + anonymize) have already
        # succeeded and are stored, so if the LLM is unavailable (e.g. no API key)
        # the document stays reviewable/editable instead of failing the whole run.
        output = "OK"
        try:
            parse_to_json(mc, cfg, doc_id, model_config=model_config)
        except Exception as e:
            logger.warning("JSON step skipped for %s: %s", doc_id, e)
            set_error(doc_id, f"JSON/LOINC step skipped: {e}")
            set_status(doc_id, "anonymized")
            output = "PARTIAL: JSON/LOINC skipped (LLM unavailable)"
        else:
            try:
                validate_and_enrich_loinc_codes(mc, cfg, doc_id, model_config=model_config)
            except Exception as e:
                logger.warning("LOINC step skipped for %s: %s", doc_id, e)
                output = "PARTIAL: LOINC skipped (LLM unavailable)"

        rec = get_record(doc_id) or {}
        return {
            "doc_id": doc_id,
            "preview_image_key": rec.get("preview_image_key"),
            "original_key": rec.get("key") or rec.get("original_key"),
            "output": output,
        }

    except Exception as e:
        set_error(doc_id, f"pipeline failed: {e}")
        set_status(doc_id, "error")
        raise

    finally:
        if tmp_filepath and os.path.exists(tmp_filepath):
            os.remove(tmp_filepath)


async def run_pipeline_with_file(prompt: str, file_bytes: bytes, filename: str, language: str = "mk") -> Dict[str, Any]:
    return await run_in_threadpool(_run_pipeline_sync, prompt, file_bytes, filename, language)


async def run_pipeline_with_files(prompt: str, files: List[Tuple[bytes, str]], language: str = "mk") -> List[Dict[str, Any]]:
    results = []
    for file_bytes, filename in files:
        res = await run_pipeline_with_file(prompt, file_bytes, filename, language)
        results.append(res)
    return results