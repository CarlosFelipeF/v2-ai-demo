import pytest

from src.common import settings as S

# Built at runtime so no token-shaped literal exists in the repo (the leak guard cannot tell fakes from real ones)
FAKE_TOKEN = "dt0c01" + ".ABCDEFGH." + "SECRET" * 5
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


def test_token_pasted_as_url_is_refused(monkeypatch):
    monkeypatch.setenv("DT_APPS_URL", FAKE_TOKEN)
    monkeypatch.setenv("ARIZE_SPACE_ID", "s")
    with pytest.raises(Exception, match="plain http"):
        S.load("oops")


def test_wizard_ask_refuses_secret_looking_values(monkeypatch, capsys):
    from scripts import configure as C

    answers = iter([FAKE_TOKEN, "https://good1234.apps.dynatrace.com"])
    monkeypatch.setattr("builtins.input", lambda _="": next(answers))
    out = C.ask("Dynatrace apps URL", None, lambda x: x.startswith("https://"))
    assert out == "https://good1234.apps.dynatrace.com"
    assert "looks like a secret" in capsys.readouterr().out


@pytest.mark.parametrize("name,value,ok", [
    ("dt_ingest_token", "dt0c01." + "A" * 24 + "." + "B" * 64, True),
    ("dt_ingest_token", "dt0c01." + "A" * 24 + "." + "B" * 64 + "dt0s16." + "C" * 20 + "." + "D" * 64, False),  # two pasted together
    ("dt_ingest_token", "dt0s16." + "A" * 24 + "." + "B" * 64, False),                                       # wrong kind
    ("dt_platform_token", "dt0s16." + "A" * 24 + "." + "B" * 64, True),
    ("dt_ingest_token", "token with spaces", False),
])
def test_wizard_rejects_malformed_tokens(name, value, ok):
    from scripts import configure as C

    assert (C.bad_secret(name, value) is None) == ok


def test_provider_agnostic_models_and_key_env(monkeypatch):
    from src.common.gateway_env import gateway_env

    for k, v in FAKE.items():
        monkeypatch.setenv(k, v)
    for k, v in {"DT_INGEST_TOKEN": "x", "LITELLM_MASTER_KEY": "k", "LLM_MODEL_PRIMARY": "anthropic/claude-haiku-4-5",
                 "LLM_API_KEY": "sk-ant-test-key-1234567890abcd"}.items():
        monkeypatch.setenv(k, v)
    env = gateway_env(S.load("llm"))
    assert env["LITELLM_PRIMARY_MODEL"] == "anthropic/claude-haiku-4-5"
    assert env["LITELLM_FALLBACK_MODEL"] == "anthropic/claude-haiku-4-5"
    assert env["ANTHROPIC_API_KEY"].startswith("sk-ant-")


def test_bedrock_default_needs_no_llm_key(monkeypatch):
    from src.common.gateway_env import gateway_env

    for k, v in {**FAKE, "DT_INGEST_TOKEN": "x", "LITELLM_MASTER_KEY": "k"}.items():
        monkeypatch.setenv(k, v)
    env = gateway_env(S.load("bed"))
    assert env["LITELLM_PRIMARY_MODEL"].startswith("bedrock/converse/") and "ANTHROPIC_API_KEY" not in env


@pytest.mark.parametrize("value,ok", [
    ("AIza" + "A" * 35, True),                       # classic Google key
    ("AQ." + "Ab8RN6" * 8, True),                    # newer Google key format (contains a dot)
    ("sk-ant-api03-" + "x" * 40, True),
    ("two words " + "x" * 30, False),
    ("short", False),
])
def test_llm_key_shapes(value, ok):
    from scripts import configure as C

    assert (C.bad_secret("llm_api_key", value) is None) == ok


def test_gateway_env_enables_delta_genai_metrics(monkeypatch):
    from src.common.gateway_env import gateway_env

    for k, v in {**FAKE, "DT_INGEST_TOKEN": "x", "LITELLM_MASTER_KEY": "k"}.items():
        monkeypatch.setenv(k, v)
    env = gateway_env(S.load("metrics"))
    assert env["LITELLM_OTEL_INTEGRATION_ENABLE_METRICS"] == "true"
    assert env["OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE"] == "delta"   # Dynatrace drops cumulative histograms
