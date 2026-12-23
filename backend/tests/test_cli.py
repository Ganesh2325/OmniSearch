from omnisearch import cli
from omnisearch.providers.registry import ProviderRegistry
from tests.conftest import FakeTransport


def test_credentials_come_from_environment_only_and_are_not_printed(capsys):
    reg = ProviderRegistry(FakeTransport())
    creds = cli.load_credentials(reg, {"OMNISEARCH_KEY_BRAVE": " abc-secret-123456 ", "OMNISEARCH_KEY_EXA": "  ", "UNRELATED": "x"})
    assert list(creds) == ["brave"] and creds["brave"].reveal() == "abc-secret-123456"
    assert "abc-secret" not in repr(creds)


def test_providers_command_reports_honest_status(capsys, monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith("OMNISEARCH_KEY_"):
            monkeypatch.delenv(k)
    assert cli.main(["providers"]) == 0
    out = capsys.readouterr().out
    assert "google" in out and "integration_restricted" in out and "closed to new customers" in out
    assert "brave" in out and "api_key_required" in out
    assert " available " not in out  # nothing can be "available" without a tested key


def test_recommend_and_estimate_commands(capsys):
    assert cli.main(["recommend", "Find recent research papers about multi-agent AI frameworks"]) == 0
    out = capsys.readouterr().out
    assert "academic_research" in out and "exa" in out and "never run automatically" in out
    assert cli.main(["estimate", "--provider", "brave", "--product", "brave_search", "--requests", "10000"]) == 0
    assert "$50 (price_book, list price)" in capsys.readouterr().out
