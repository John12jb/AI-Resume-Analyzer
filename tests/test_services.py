"""
tests/test_services.py - Unit tests for core services
Run with: pytest tests/ -v
"""
import pytest
import numpy as np


# ─── Similarity Service Tests ─────────────────────────────────────────────────

def test_cosine_similarity_identical():
    """Identical vectors should have similarity = 1.0"""
    from app.services.similarity_service import cosine_similarity
    vec = [0.1, 0.5, -0.3, 0.8]
    assert cosine_similarity(vec, vec) == pytest.approx(1.0, abs=0.001)


def test_cosine_similarity_orthogonal():
    """Orthogonal vectors should have similarity = 0.0"""
    from app.services.similarity_service import cosine_similarity
    vec1 = [1.0, 0.0]
    vec2 = [0.0, 1.0]
    assert cosine_similarity(vec1, vec2) == pytest.approx(0.0, abs=0.001)


def test_cosine_similarity_zero_vector():
    """Zero vector should return 0.0 without crashing"""
    from app.services.similarity_service import cosine_similarity
    vec1 = [0.0, 0.0, 0.0]
    vec2 = [1.0, 2.0, 3.0]
    assert cosine_similarity(vec1, vec2) == 0.0


def test_similarity_to_percentage():
    from app.services.similarity_service import similarity_to_percentage
    assert similarity_to_percentage(0.85) == 85.0
    assert similarity_to_percentage(1.0) == 100.0
    assert similarity_to_percentage(0.0) == 0.0


# ─── Parser Service Tests ─────────────────────────────────────────────────────

def test_clean_text_removes_extra_whitespace():
    from app.services.parser_service import clean_text
    text = "hello   world\n\n\n\nfoo"
    result = clean_text(text)
    assert "   " not in result
    assert "\n\n\n" not in result


def test_clean_text_empty():
    from app.services.parser_service import clean_text
    assert clean_text("") == ""
    assert clean_text("   ") == ""


def test_parse_txt_file():
    from app.services.parser_service import parse_resume_file
    content = b"John Doe\nSoftware Engineer\nPython, FastAPI, PostgreSQL"
    result = parse_resume_file(content, "resume.txt")
    assert "Python" in result
    assert "FastAPI" in result


# ─── Gap Service Tests ────────────────────────────────────────────────────────

def test_find_missing_skills():
    from app.services.gap_service import find_missing_skills
    jd_skills = ["Python", "FastAPI", "PostgreSQL", "Docker", "Kubernetes"]
    resume_skills = ["Python", "FastAPI", "MySQL"]
    missing = find_missing_skills(jd_skills, resume_skills)
    assert "PostgreSQL" in missing
    assert "Docker" in missing
    assert "Kubernetes" in missing
    assert "Python" not in missing  # should not be missing
    assert "FastAPI" not in missing


def test_find_missing_skills_case_insensitive():
    from app.services.gap_service import find_missing_skills
    jd_skills = ["Python", "docker"]
    resume_skills = ["PYTHON", "Docker"]
    missing = find_missing_skills(jd_skills, resume_skills)
    assert len(missing) == 0


def test_find_missing_skills_all_present():
    from app.services.gap_service import find_missing_skills
    skills = ["Python", "FastAPI"]
    assert find_missing_skills(skills, skills) == []


# ─── Auth Utils Tests ─────────────────────────────────────────────────────────

def test_password_hash_and_verify():
    from app.utils.auth import hash_password, verify_password
    password = "MySecurePassword123"
    hashed = hash_password(password)
    assert hashed != password
    assert verify_password(password, hashed)
    assert not verify_password("WrongPassword", hashed)


def test_jwt_create_and_decode():
    """Test JWT token creation and decoding."""
    import os
    os.environ.setdefault("DATABASE_URL", "postgresql://test")
    os.environ.setdefault("OPENAI_API_KEY", "sk-test")
    os.environ.setdefault("SECRET_KEY", "test-secret-key-minimum-32-chars!!")

    from app.utils.auth import create_access_token, decode_access_token
    token = create_access_token({"sub": "user-uuid-123"})
    assert token is not None

    decoded = decode_access_token(token)
    assert decoded is not None
    assert decoded.user_id == "user-uuid-123"


def test_jwt_invalid_token():
    from app.utils.auth import decode_access_token
    result = decode_access_token("this.is.invalid")
    assert result is None
