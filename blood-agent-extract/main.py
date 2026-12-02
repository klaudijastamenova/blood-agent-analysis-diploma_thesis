import os
import tempfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from extract_logic import extract_text

app = FastAPI(
    title="Blood Agent - Extract Service",
    description="Local OCR service PaddleOCR (cyrillic_PP-OCRv5_mobile_rec)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"ok": True, "service": "blood-agent-extract"}


@app.post("/extract")
async def extract_endpoint(
    file: UploadFile = File(...),
    language: str = Form("mk"),
):
    if language not in ("mk", "en"):
        raise HTTPException(status_code=400, detail="language must be 'mk' or 'en'")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="empty file")

    suffix = os.path.splitext(file.filename or "")[1] or ".bin"
    tmp_filepath = None

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
            tmp_file.write(content)
            tmp_filepath = tmp_file.name

        result = extract_text(tmp_filepath, language=language)
        return result

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"extract failed: {e}")

    finally:
        if tmp_filepath and os.path.exists(tmp_filepath):
            os.remove(tmp_filepath)