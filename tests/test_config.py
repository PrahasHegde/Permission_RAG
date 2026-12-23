import subprocess

import pytest

from prag.config import BASE_DIR, Settings

KEYS = ("LLM_PROVIDER", "LLM_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "PRAG_LLM_MODEL")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)


def test_defaults_to_local_ollama():
    s = Settings.from_env()
    assert s.llm_provider == "ollama" and s.llm_api_key is None


def test_groq_key_selects_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    s = Settings.from_env()
    assert (s.llm_provider, s.llm_model, s.llm_api_key) == ("groq", "qwen/qwen3.8-27b", "gsk_test")
    assert not s.llm_model_pinned
    assert s.llm_base_url == "https://api.groq.com/openai/v1"


def test_explicit_ollama_wins_over_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    assert Settings.from_env().llm_provider == "ollama"


def test_openrouter_requires_model(monkeypatch):
    from prag.services import build_llm
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    s = Settings.from_env()
    assert s.llm_provider == "openrouter"
    with pytest.raises(ValueError, match="LLM_MODEL"):
        build_llm(s)


def test_dependency_lists_match():
    import tomllib

    from prag.config import BASE_DIR
    listed = tomllib.loads((BASE_DIR / "pyproject.toml").read_text())["project"]["dependencies"]
    assert sorted(listed) == sorted((BASE_DIR / "requirements.txt").read_text().split())


def test_vercelignore_keeps_every_file_the_app_needs():
    def git(*args, stdin=b""):
        return subprocess.run(["git", *args], cwd=BASE_DIR, capture_output=True, input=stdin).stdout.split(b"\0")[:-1]
    needed = git("ls-files", "-z", "data", "prag", "pyproject.toml", "requirements.txt", "vercel.json")
    if not needed:
        pytest.skip("not a git checkout")
    private = [b".env", b"data/sso.yaml", b"storage/app.db"]
    ignored = git("-c", "core.excludesFile=.vercelignore", "check-ignore", "--no-index", "-z", "--stdin", stdin=b"\0".join(needed + private))
    assert any(f.startswith(b"data/docs/") for f in needed) and ignored == private
