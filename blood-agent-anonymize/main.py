from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from anonymize_logic import anonymize_text

app = FastAPI(
    title="Blood Agent - Anonymize Service",
    description="Local PII anonymization service (GLiNER-multi + regex)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnonymizeRequest(BaseModel):
    text: str
    language: str = "mk"


@app.get("/health")
def health():
    return {"ok": True, "service": "blood-agent-anonymize"}


@app.post("/anonymize")
async def anonymize_endpoint(body: AnonymizeRequest):
    if body.language not in ("mk", "en"):
        raise HTTPException(status_code=400, detail="language must be 'mk' or 'en'")

    try:
        result = anonymize_text(body.text, language=body.language)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"anonymize failed: {e}")