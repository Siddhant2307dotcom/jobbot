import json
import os
from pathlib import Path

import anthropic
import pdfplumber
from docx import Document

_client: anthropic.Anthropic | None = None
_PROMPT_PATH = Path(__file__).parent.parent.parent / "prompts" / "parse_resume.txt"


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    return _client


def _extract_text_pdf(file_path: str) -> str:
    text_parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
    return "\n".join(text_parts)


def _extract_text_docx(file_path: str) -> str:
    doc = Document(file_path)
    return "\n".join(para.text for para in doc.paragraphs if para.text.strip())


def extract_text(file_path: str) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_text_pdf(file_path)
    elif suffix in (".docx", ".doc"):
        return _extract_text_docx(file_path)
    else:
        raise ValueError(f"Unsupported file type: {suffix}. Use PDF or DOCX.")


def parse_resume(file_path: str) -> dict:
    raw_text = extract_text(file_path)
    if not raw_text.strip():
        raise ValueError(
            "Could not extract text from resume. "
            "The file may be image-based or corrupted."
        )

    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    client = _get_client()

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": raw_text}],
    )

    raw_json = response.content[0].text.strip()
    try:
        return json.loads(raw_json)
    except json.JSONDecodeError as e:
        raise ValueError(f"Claude returned invalid JSON: {e}\nRaw: {raw_json[:200]}")
