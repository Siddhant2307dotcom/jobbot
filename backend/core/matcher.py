import hashlib
import json
import os
from pathlib import Path

import anthropic
from sqlalchemy.orm import Session

from backend.models.score_cache import ScoreCache

_client: anthropic.Anthropic | None = None
_PROMPT_PATH = Path(__file__).parent.parent.parent / "prompts" / "score_job.txt"


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    return _client


def _cache_key(profile: dict, external_id: str) -> str:
    profile_str = json.dumps(profile, sort_keys=True)
    raw = f"{profile_str}:{external_id}"
    return hashlib.sha256(raw.encode()).hexdigest()


def score_job(profile: dict, job: dict, db: Session) -> dict:
    key = _cache_key(profile, job.get("external_id", job.get("url", "")))

    cached = db.get(ScoreCache, key)
    if cached:
        return json.loads(cached.result_json)

    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    user_content = (
        f"CANDIDATE PROFILE:\n{json.dumps(profile, indent=2)}\n\n"
        f"JOB DESCRIPTION:\nTitle: {job.get('title', '')}\n"
        f"Company: {job.get('company', '')}\n"
        f"Location: {job.get('location', '')}\n\n"
        f"{job.get('description', '')}"
    )

    client = _get_client()
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=512,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_content}],
    )

    raw_json = response.content[0].text.strip()
    try:
        result = json.loads(raw_json)
    except json.JSONDecodeError:
        result = {
            "score": 0,
            "match_reason": "Failed to parse scoring response.",
            "missing_skills": [],
            "matching_skills": [],
            "seniority_match": False,
        }

    db.add(ScoreCache(cache_key=key, result_json=json.dumps(result)))
    db.commit()

    return result


def filter_jobs(
    profile: dict,
    jobs: list[dict],
    db: Session,
    threshold: int = 80,
) -> list[dict]:
    scored = []
    for job in jobs:
        result = score_job(profile, job, db)
        if result.get("score", 0) >= threshold:
            scored.append({**job, "score_result": result})
    scored.sort(key=lambda x: x["score_result"]["score"], reverse=True)
    return scored
