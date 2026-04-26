import json
import os
import uuid
from datetime import date
from pathlib import Path

import anthropic

_client: anthropic.Anthropic | None = None
_TAILOR_PROMPT = Path(__file__).parent.parent.parent / "prompts" / "tailor_resume.txt"
_COVER_PROMPT = Path(__file__).parent.parent.parent / "prompts" / "cover_letter.txt"
_OUTPUT_DIR = Path("output")

_RESUME_CSS = """
body { font-family: Arial, sans-serif; font-size: 11pt; color: #222; margin: 0; }
.resume { max-width: 720px; margin: 0 auto; padding: 32px; }
header h1 { font-size: 22pt; margin-bottom: 2px; }
.contact { color: #555; font-size: 10pt; margin-bottom: 16px; }
h2 { font-size: 13pt; border-bottom: 1px solid #ccc; padding-bottom: 2px;
     margin-top: 18px; margin-bottom: 8px; }
h3 { font-size: 11pt; margin: 0; }
.dates { font-size: 10pt; color: #666; }
ul { margin: 4px 0 8px 18px; padding: 0; }
li { margin-bottom: 3px; }
.job, .edu { margin-bottom: 12px; }
"""


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    return _client


def _call_claude(system_prompt_path: Path, user_content: str, max_tokens: int = 3000) -> str:
    system_prompt = system_prompt_path.read_text(encoding="utf-8")
    client = _get_client()
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=max_tokens,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_content}],
    )
    return response.content[0].text.strip()


def _html_to_pdf(html_content: str, output_path: Path) -> None:
    try:
        from weasyprint import CSS, HTML

        HTML(string=html_content).write_pdf(
            str(output_path),
            stylesheets=[CSS(string=_RESUME_CSS)],
        )
    except ImportError:
        raise RuntimeError(
            "WeasyPrint is not installed or GTK libraries are missing. "
            "On Windows, install GTK runtime from https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer "
            "then reinstall WeasyPrint."
        )


def tailor_resume(profile: dict, job: dict) -> tuple[str, str]:
    _OUTPUT_DIR.mkdir(exist_ok=True)
    run_id = uuid.uuid4().hex[:8]

    user_content = (
        f"CANDIDATE PROFILE:\n{json.dumps(profile, indent=2)}\n\n"
        f"JOB:\nTitle: {job.get('title', '')}\n"
        f"Company: {job.get('company', '')}\n\n"
        f"JOB DESCRIPTION:\n{job.get('description', '')}"
    )

    resume_html = _call_claude(_TAILOR_PROMPT, user_content, max_tokens=3000)

    cover_user_content = (
        f"Today's date: {date.today().strftime('%B %d, %Y')}\n\n"
        + user_content
    )
    cover_letter = _call_claude(_COVER_PROMPT, cover_user_content, max_tokens=800)

    pdf_path = _OUTPUT_DIR / f"resume_{run_id}.pdf"
    _html_to_pdf(resume_html, pdf_path)

    cover_path = _OUTPUT_DIR / f"cover_letter_{run_id}.txt"
    cover_path.write_text(cover_letter, encoding="utf-8")

    return str(pdf_path), cover_letter
