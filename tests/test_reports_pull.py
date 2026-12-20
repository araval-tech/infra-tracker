"""reports_pull: which Cloudflare credentials wrangler gets (the D1 token file, else the Araval login)."""

import pytest

from infra_tracker import reports_pull as R


def test_token_file_absent_means_login(tmp_path):
    assert R._token(tmp_path / "missing.token") is None
    env = R._d1_env(None)
    assert "CLOUDFLARE_API_TOKEN" not in env
    assert env["CLOUDFLARE_ACCOUNT_ID"] == R.ACCOUNT_ID
    assert env["XDG_CONFIG_HOME"].endswith("araval-cf")


def test_token_file_is_used(tmp_path, monkeypatch):
    f = tmp_path / "d1.token"
    f.write_text("tok-123\n")
    f.chmod(0o600)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "from-the-environment")
    monkeypatch.setenv("CLOUDFLARE_EMAIL", "someone@example.com")
    token = R._token(f)
    assert token == "tok-123"
    env = R._d1_env(token)
    assert env["CLOUDFLARE_API_TOKEN"] == "tok-123"  # the file's, never the environment's
    assert "CLOUDFLARE_EMAIL" not in env
    assert env["CLOUDFLARE_ACCOUNT_ID"] == R.ACCOUNT_ID


def test_environment_token_never_used_without_the_file(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "from-the-environment")
    assert "CLOUDFLARE_API_TOKEN" not in R._d1_env(None)


def test_open_or_empty_token_file_refused(tmp_path):
    f = tmp_path / "d1.token"
    f.write_text("tok-123")
    f.chmod(0o644)
    with pytest.raises(RuntimeError, match="chmod 600"):
        R._token(f)
    f.chmod(0o600)
    f.write_text("  \n")
    with pytest.raises(RuntimeError, match="empty"):
        R._token(f)
