"""
services/gap_service.py - Skill gap analysis using GPT-4

Fix: OpenAI client and settings are now lazy (inside functions, not module-level).
This prevents FUNCTION_INVOCATION_FAILED when OPENAI_API_KEY is missing at cold start.
"""
import json
import structlog

logger = structlog.get_logger()

# ── Lazy client ───────────────────────────────────────────────────────────────

_openai_client = None


def _get_client():
    global _openai_client
    if _openai_client is not None:
        return _openai_client

    from openai import OpenAI
    from app.config import get_settings
    settings = get_settings()

    if not settings.openai_api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. "
            "Add it to Vercel Environment Variables → Settings → Environment Variables."
        )

    _openai_client = OpenAI(api_key=settings.openai_api_key)
    return _openai_client


# ── Skill extraction ──────────────────────────────────────────────────────────

def extract_skills(text: str, context: str = "general") -> list[str]:
    """Use GPT-4 to extract skills from resume or job description text."""
    prompt = f"""Extract all technical and professional skills from this {context} text.

Return ONLY a JSON array of skill strings. No explanation, no markdown, just valid JSON.
Include: programming languages, frameworks, tools, methodologies, certifications.
Normalize similar terms (e.g., "JS" → "JavaScript").

Text:
{text[:4000]}

Response format: ["skill1", "skill2", ...]"""

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=800
        )
        raw = response.choices[0].message.content.strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        skills = json.loads(raw)
        return [s.strip() for s in skills if isinstance(s, str) and s.strip()]
    except json.JSONDecodeError as e:
        logger.warning("Skill extraction returned invalid JSON", error=str(e))
        return []
    except Exception as e:
        logger.error("Skill extraction failed", error=str(e))
        return []


def find_missing_skills(jd_skills: list[str], resume_skills: list[str]) -> list[str]:
    """Find skills in the JD that are absent from the resume."""
    resume_lower = {s.lower() for s in resume_skills}
    return [s for s in jd_skills if s.lower() not in resume_lower]


# ── Suggestion generation ─────────────────────────────────────────────────────

def generate_suggestions(
    resume_text: str,
    jd_text: str,
    missing_skills: list[str],
    similarity_score: float
) -> dict:
    """Generate structured GPT-4 improvement suggestions."""
    missing_str = ", ".join(missing_skills[:20]) if missing_skills else "None identified"
    score_pct = round(similarity_score * 100, 1)

    prompt = f"""You are an expert resume coach and career advisor.

CURRENT MATCH SCORE: {score_pct}%

JOB DESCRIPTION:
{jd_text[:2000]}

CANDIDATE RESUME:
{resume_text[:2000]}

MISSING SKILLS IDENTIFIED:
{missing_str}

Return ONLY a valid JSON object. No markdown, no explanation outside the JSON.

Required JSON structure:
{{
  "skills_to_add": ["skill1", "skill2"],
  "experience_improvements": ["Specific suggestion 1", "Specific suggestion 2"],
  "action_verbs": ["Led", "Architected", "Delivered"],
  "quantification_tips": ["Add metrics to your X experience"],
  "overall_summary": "2-3 sentence coaching summary"
}}"""

    _fallback = {
        "skills_to_add": missing_skills[:5],
        "experience_improvements": [
            "Add specific metrics and outcomes to each bullet point",
            "Tailor your experience descriptions to match the job requirements"
        ],
        "action_verbs": ["Led", "Built", "Delivered", "Optimized", "Managed"],
        "quantification_tips": [
            "Add percentages, dollar amounts, or team sizes to your achievements"
        ],
        "overall_summary": (
            f"Your resume is a {score_pct}% match. "
            "Focus on adding the missing skills and quantifying your achievements."
        )
    }

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "You are a professional resume coach. Always respond with valid JSON only."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1500
        )
        raw = response.choices[0].message.content.strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Suggestions JSON parse failed — using fallback")
        return _fallback
    except Exception as e:
        logger.error("Suggestion generation failed", error=str(e))
        return _fallback


# ── Full pipeline ─────────────────────────────────────────────────────────────

def run_gap_analysis(resume_text: str, jd_text: str, similarity_score: float) -> dict:
    """Run the complete gap analysis: extract skills → find gaps → generate suggestions."""
    logger.info("Running gap analysis")

    jd_skills = extract_skills(jd_text, context="job description")
    resume_skills = extract_skills(resume_text, context="resume")
    missing_skills = find_missing_skills(jd_skills, resume_skills)

    logger.info(
        "Gap analysis complete",
        jd_skills=len(jd_skills),
        resume_skills=len(resume_skills),
        missing=len(missing_skills)
    )

    suggestions = generate_suggestions(resume_text, jd_text, missing_skills, similarity_score)

    return {
        "missing_skills": missing_skills,
        "suggestions": suggestions,
        "jd_skills": jd_skills,
        "resume_skills": resume_skills
    }
