import pytest

from src.common import settings as S

FAKE = {"DT_APPS_URL": "https://demotenant.apps.dynatrace.com", "ARIZE_SPACE_ID": "space-x"}


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for k in list(S.CONFIG_KEYS) + list(S.SECRET_KEYS):
        monkeypatch.delenv(k.upper(), raising=False)
    monkeypatch.delenv("RUNTIME", raising=False)
    monkeypatch.setattr(S, "PROFILE_DIR", tmp_path)
    monkeypatch.setattr(S, "_keyring_get", lambda profile, name: None)
    S.reset_cache()
    yield tmp_path
    S.reset_cache()


@pytest.mark.parametrize("apps,env", [
    ("https://demotenant.apps.dynatrace.com", "https://demotenant.live.dynatrace.com"),
    ("https://demotenant.sprint.apps.dynatracelabs.com", "https://demotenant.sprint.dynatracelabs.com"),
    ("https://demotenant.dev.apps.dynatracelabs.com/", "https://demotenant.dev.dynatracelabs.com"),
])
def test_derive_env_url(apps, env):
    assert S.derive_dt_env_url(apps) == env


def test_derive_rejects_unknown_domain():
    with pytest.raises(ValueError):
        S.derive_dt_env_url("https://managed.example.com/e/abc")


def test_env_vars_only(monkeypatch):
    for k, v in FAKE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("DT_INGEST_TOKEN", "dt0c01.SECRETVALUE")
    s = S.load("p1")
    assert s.dt_otlp_traces_url == "https://demotenant.live.dynatrace.com/api/v2/otlp/v1/traces"
    assert s.secret("dt_ingest_token") == "dt0c01.SECRETVALUE"


def test_profile_file_and_switching(clean):
    (clean / "one.toml").write_text('dt_apps_url = "https://tenantone.apps.dynatrace.com"\narize_space_id = "s1"\n')
    (clean / "two.toml").write_text('dt_apps_url = "https://tenanttwo.apps.dynatrace.com"\narize_space_id = "s2"\n')
    assert S.load("one").arize_space_id == "s1"
    assert S.load("two").dt_base_url == "https://tenanttwo.live.dynatrace.com"


def test_env_overrides_file(clean, monkeypatch):
    (clean / "one.toml").write_text('dt_apps_url = "https://tenantone.apps.dynatrace.com"\narize_space_id = "s1"\n')
    monkeypatch.setenv("ARIZE_SPACE_ID", "override")
    assert S.load("one").arize_space_id == "override"


def test_secrets_from_keyring(clean, monkeypatch):
    (clean / "k.toml").write_text('dt_apps_url = "https://tenantone.apps.dynatrace.com"\narize_space_id = "s1"\n')
    monkeypatch.setattr(S, "_keyring_get", lambda profile, name: f"kr-{profile}-{name}")
    s = S.load("k")
    assert s.secret("arize_api_key") == "kr-k-arize_api_key"


def test_secrets_never_in_repr(monkeypatch):
    for k, v in FAKE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("ARIZE_API_KEY", "TOPSECRET123")
    s = S.load("p2")
    assert "TOPSECRET123" not in repr(s) and "TOPSECRET123" not in str(s.model_dump())


def test_missing_secret_message_points_to_wizard(monkeypatch):
    for k, v in FAKE.items():
        monkeypatch.setenv(k, v)
    s = S.load("nokeys")
    with pytest.raises(S.MissingSecret, match="scripts.configure --profile nokeys"):
        s.secret("dt_ingest_token")


def test_missing_config_fails_with_guidance():
    with pytest.raises(RuntimeError, match="scripts.configure --profile ghost"):
        S.load("ghost")


def test_aws_runtime_reads_ssm(monkeypatch):
    monkeypatch.setenv("RUNTIME", "aws")
    monkeypatch.setattr(S, "_load_ssm", lambda profile: (
        {"dt_apps_url": "https://tenantcloud.apps.dynatrace.com", "arize_space_id": "s3"},
        {"arize_api_key": "ssm-secret"}))
    s = S.load("cloud")
    assert s.runtime == "aws" and s.secret("arize_api_key") == "ssm-secret"
