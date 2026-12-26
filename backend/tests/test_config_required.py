"""No default secrets: JWT, database and S3 credentials must come from the environment."""
import pytest

from app import config


def _fresh(monkeypatch, **env):
    for k in ("JWT_SECRET", "DATABASE_URL", "S3_ACCESS_KEY", "S3_SECRET_KEY", "HOST_MODE", "STARPARTY_DEV"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    config.get_settings.cache_clear()


def test_a_missing_jwt_secret_fails_fast_with_a_clear_message(monkeypatch):
    _fresh(monkeypatch)
    with pytest.raises(config.ConfigError, match="JWT_SECRET is not set"):
        config.get_settings()


def test_short_jwt_secret_is_refused_outside_dev(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="too-short-secret")
    with pytest.raises(config.ConfigError, match="at least 32"):
        config.get_settings()


def test_dev_flag_allows_a_short_local_jwt_secret(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="too-short-secret", STARPARTY_DEV="1")
    monkeypatch.setenv("STARPARTY_DEV", "1")
    assert config.get_settings().jwt_secret == "too-short-secret"


@pytest.mark.parametrize("value", ["dev-only-change-me", "stackstack12"])
def test_published_default_secrets_are_refused(monkeypatch, value):
    _fresh(monkeypatch, JWT_SECRET=value)
    with pytest.raises(config.ConfigError, match="published default"):
        config.get_settings()


def test_host_mode_keeps_its_own_message(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="dev-only-change-me", HOST_MODE="1")
    with pytest.raises(config.ConfigError, match="Host mode refuses the default JWT secret"):
        config.get_settings()


def test_no_default_database_url_or_s3_credentials(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="x" * 64)
    s = config.get_settings()
    assert s.database_url == "" and s.s3_access_key == "" and s.s3_secret_key == ""
    with pytest.raises(config.ConfigError, match="DATABASE_URL is not set"):
        config.require_database_url(s.database_url)
    with pytest.raises(config.ConfigError, match="S3_ACCESS_KEY, S3_SECRET_KEY not set"):
        config.require_s3_credentials(s)


def test_storage_client_refuses_missing_s3_credentials(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="x" * 64)
    from app import storage
    monkeypatch.setattr(storage, "_client", None)
    with pytest.raises(config.ConfigError):
        storage.client()


def test_set_values_are_used(monkeypatch):
    _fresh(monkeypatch, JWT_SECRET="a" * 64, DATABASE_URL="sqlite://", S3_ACCESS_KEY="k", S3_SECRET_KEY="s" * 32)
    s = config.get_settings()
    assert s.jwt_secret == "a" * 64 and config.require_database_url(s.database_url) == "sqlite://"
    config.require_s3_credentials(s)


def test_compose_has_no_literal_secrets_and_binds_db_and_minio_to_loopback():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text()
    for secret in ("dev-only-change-me", "stackstack12", "stack:stack@"):
        assert secret not in text
    for port in ('"127.0.0.1:5433:5432"', '"127.0.0.1:9000:9000"', '"127.0.0.1:9001:9001"',
                 '"127.0.0.1:8741:8741"', '"127.0.0.1:1445:445"'):
        assert port in text
    assert '"8741:8741"' not in text
    assert '"1445:445"' not in text
    docker = (Path(__file__).resolve().parents[2] / "Dockerfile").read_text()
    assert "--no-proxy-headers" in docker
    assert 'FORWARDED_ALLOW_IPS=""' in docker
