import json
import os
import sqlite3
from typing import Any, Dict, List, Optional

from minio import Minio
from mcp.server.fastmcp import FastMCP


MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "minio:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "admin")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "admin123")
MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"
SILVER_BUCKET = os.getenv("MINIO_SILVER_BUCKET", "silver")

SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "/data/bronze.sqlite3")

mcp = FastMCP("blood-agent-results", host="0.0.0.0", port=8004)


def _get_minio_client() -> Minio:
    return Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY, secret_key=MINIO_SECRET_KEY, secure=MINIO_SECURE)


def _get_record(doc_id: str) -> Optional[Dict[str, Any]]:
    """Reads a single document's record from the shared SQLite database."""
    conn = sqlite3.connect(SQLITE_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _read_json_from_minio(key: str) -> dict:
    client = _get_minio_client()
    obj = client.get_object(SILVER_BUCKET, key)
    try:
        return json.loads(obj.read().decode("utf-8", errors="ignore"))
    finally:
        obj.close()
        obj.release_conn()


@mcp.tool()
def get_lab_results(doc_id: str) -> dict:
    """
    Retrieves the final, structured lab analysis results for a previously
    processed blood test document (already extracted, anonymized, and
    structured into JSON by the local processing pipeline).

    """
    record = _get_record(doc_id)
    if record is None:
        return {"error": f"No document found with doc_id '{doc_id}'"}

    json_key = record.get("editable_json_key") or record.get("json_key")
    if not json_key:
        return {
            "error": "This document has not completed JSON processing yet",
            "status": record.get("status"),
        }

    try:
        results = _read_json_from_minio(json_key)
    except Exception as e:
        return {"error": f"Could not read results from storage: {e}"}

    return {
        "doc_id": doc_id,
        "status": record.get("status"),
        "results": results,
    }


def _read_text_from_minio(bucket: str, key: str) -> str:
    client = _get_minio_client()
    obj = client.get_object(bucket, key)
    try:
        return obj.read().decode("utf-8", errors="ignore")
    finally:
        obj.close()
        obj.release_conn()


@mcp.tool()
def get_anonymized_text(doc_id: str) -> dict:
    """
    Retrieves the anonymized text of a previously processed document
    (personal data already masked, including any manual corrections made
    in the workspace). Available even when JSON structuring has not run.

    """
    record = _get_record(doc_id)
    if record is None:
        return {"error": f"No document found with doc_id '{doc_id}'"}

    key = record.get("editable_text_key") or record.get("anonymized_key")
    if not key:
        return {"error": "This document has not been anonymized yet", "status": record.get("status")}

    try:
        text = _read_text_from_minio(SILVER_BUCKET, key)
    except Exception as e:
        return {"error": f"Could not read anonymized text from storage: {e}"}

    return {"doc_id": doc_id, "status": record.get("status"), "anonymized_text": text}


@mcp.tool()
def list_processed_documents() -> List[dict]:
    """
    Lists all documents that have been processed through the local pipeline,
    with their current status.

    """
    conn = sqlite3.connect(SQLITE_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute("SELECT doc_id, status, updated_at FROM documents ORDER BY updated_at DESC")
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="streamable-http")