"""Set up (or inspect, check, publish) one environment profile.

  uv run python -m scripts.configure --profile my-profile           # interactive setup
  uv run python -m scripts.configure --profile my-profile --show    # config + masked secrets
  uv run python -m scripts.configure --profile my-profile --check   # test every credential live
  uv run python -m scripts.configure --profile my-profile --push-aws --aws-profile <aws-cli-profile>

Config (non-secret) -> config/profiles/<profile>.toml (git-ignored)
Secrets             -> your OS keychain (hidden prompts; never written to disk or printed)
--push-aws copies both to SSM Parameter Store under /ai-trace-demo/<profile>/ for the deployed stack.
"""

from __future__ import annotations

import argparse
import getpass
import re
import secrets as pysecrets
import sys

import httpx
import keyring

from src.common import settings as S

SECRET_HELP = {
    "dt_ingest_token": ("Dynatrace ingest token", "Access token with ONLY: openTelemetryTrace.ingest, metrics.ingest, logs.ingest"),
    "dt_platform_token": ("Dynatrace read-only platform token (for scripts/verify.py)",
                          "Platform token with ONLY: storage:spans:read, storage:logs:read, storage:events:read, storage:metrics:read, storage:buckets:read"),
    "llm_api_key": ("LLM provider API key (Gemini, Anthropic, OpenAI, ...). Press Enter to skip if you use AWS Bedrock",
                    "Only needed when the LLM model is not a bedrock/... model"),
    "arize_api_key": ("Arize API key", "Space-scoped API key (Arize: Space settings > API keys)"),
}
CONFIG_PROMPTS = [
    ("dt_apps_url", "Dynatrace apps URL (https://<tenant>.apps.dynatrace.com)", None),
    ("arize_space_id", "Arize space ID", None),
    ("arize_project_name", "Arize project name", "ai-trace-demo"),
    ("llm_model_primary", "LLM model, LiteLLM name (e.g. anthropic/claude-haiku-4-5; or bedrock/converse/<id>)", "anthropic/claude-haiku-4-5"),
    ("aws_region", "AWS region (Bedrock only)", "ap-southeast-2"),
    ("bedrock_model_primary", "Bedrock model (primary)", "apac.amazon.nova-lite-v1:0"),
    ("bedrock_model_fallback", "Bedrock model (fallback)", "apac.anthropic.claude-haiku-4-5-20251001-v1:0"),
    ("gateway_daily_budget_usd", "Gateway daily Bedrock budget cap (USD)", "1.0"),
]


def mask(v: str) -> str:
    return "****" + v[-4:] if len(v) > 8 else "****"


def read_profile_file(profile: str) -> dict:
    return S._load_toml(profile)


def write_profile_file(profile: str, cfg: dict) -> None:
    S.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    lines = [f"# Profile '{profile}'. Git-ignored. Secrets live in the OS keychain, not here."]
    for k, v in cfg.items():
        lines.append(f"{k} = {v}" if isinstance(v, (int, float)) else f'{k} = "{v}"')
    (S.PROFILE_DIR / f"{profile}.toml").write_text("\n".join(lines) + "\n")


TOKEN_LOOKING = re.compile(r"dt0[cs]\d{2}\.|sk-[A-Za-z0-9]{16,}|^eyJ[A-Za-z0-9_-]{20,}")


def ask(label: str, default: str | None, validator=None) -> str:
    """Prompt for a NON-secret value. Anything that looks like a credential is refused so a pasted
    token can never be saved (or echoed) as config."""
    suffix = f" [{default}]" if default else ""
    while True:
        v = input(f"{label}{suffix}: ").strip() or (default or "")
        if TOKEN_LOOKING.search(v):
            print("  ! That looks like a secret/token, not a value for this question. It was NOT saved. "
                  "Secrets are asked for later in hidden prompts. Revoke that token if you pasted a real one.")
            continue
        if v and validator and not validator(v):
            print("  ! Invalid value, try again.")
            continue
        if v:
            return v


def setup(profile: str, secrets_only: bool = False, only: str | None = None) -> None:
    cfg = read_profile_file(profile)
    if not secrets_only:
      print(f"\n== Profile '{profile}': configuration (not secret) ==")
    for key, label, default in ([] if secrets_only else CONFIG_PROMPTS):
        validator = (lambda x: bool(re.fullmatch(r"https://[a-z0-9.-]+", x))) if key == "dt_apps_url" else None
        value = ask(label, str(cfg.get(key, default)) if cfg.get(key, default) is not None else None, validator)
        cfg[key] = float(value) if key == "gateway_daily_budget_usd" else value
    if not secrets_only:
        print("Optional: Dynatrace RUM snippet. Paste the full <script ...></script> tag as ONE line, or Enter to skip.")
        if (snippet := input("RUM snippet: ").strip()):
            cfg["dt_rum_snippet"] = snippet.replace('"', '\\"')
        write_profile_file(profile, cfg)
        print(f"Saved config/profiles/{profile}.toml")

    print(f"\n== Secrets (typed here, hidden, stored in your OS keychain) ==")
    service = f"{S.KEYRING_PREFIX}/{profile}"
    for name, (label, hint) in SECRET_HELP.items():
        if only and name != only:
            continue
        existing = keyring.get_password(service, name)
        prompt = f"{label}\n  {hint}\n  {'(Enter to keep ' + mask(existing) + ')' if existing else '(required)'}: "
        value = getpass.getpass(prompt).strip()
        problem = bad_secret(name, value) if value else None
        if problem:
            print(f"  ! Not saved: {problem} Run the wizard again for just this one: --only {name}")
            continue
        if value:
            keyring.set_password(service, name, value)
        elif not existing and name != "dt_platform_token":
            print(f"  ! {name} not set yet; run this wizard again once you have it.")
    if not keyring.get_password(service, "litellm_master_key"):
        keyring.set_password(service, "litellm_master_key", "sk-" + pysecrets.token_hex(24))
        print("Generated a random gateway key (litellm_master_key) in your keychain.")
    if not keyring.get_password(service, "demo_access_code"):
        keyring.set_password(service, "demo_access_code", pysecrets.token_urlsafe(18))
        print("Generated a random demo access code. Show it when you need it: --reveal demo_access_code")
    S.reset_cache()
    print("\nDone. Verify with:  uv run python -m scripts.configure --profile", profile, "--check")


DT_TOKEN_SHAPE = re.compile(r"^dt0[cs]\d{2}\.[A-Za-z0-9]{8,32}\.[A-Za-z0-9]{40,100}$")


def _kind(value: str) -> str:
    """Describe what was pasted without revealing it: only the public token-type prefix."""
    m = re.match(r"^(dt0[cs]\d{2})\.", value)
    names = {"dt0c01": "a Dynatrace ACCESS token (dt0c01)", "dt0s16": "a Dynatrace PLATFORM token (dt0s16)"}
    return names.get(m.group(1), f"a Dynatrace token of type {m.group(1)}") if m else "something that does not start with a Dynatrace token prefix"


def bad_secret(name: str, value: str) -> str | None:
    """Catch the classic paste mistakes before anything is stored (never echoes the value)."""
    if re.search(r"\s", value) and name != "llm_api_key":
        return "it contains spaces or line breaks (two things pasted together?)."
    if name == "dt_ingest_token" and not (DT_TOKEN_SHAPE.match(value) and value.startswith("dt0c01.")):
        return f"a Dynatrace access token looks like dt0c01.<id>.<secret> (about 96 characters); what you pasted is {_kind(value)}, {len(value)} characters."
    if name == "llm_api_key" and not re.fullmatch(r"[A-Za-z0-9_.\-]{20,300}", value):
        spaces = len(re.findall(r"\s", value))
        odd = len(re.findall(r"[^A-Za-z0-9_.\-\s]", value))
        return (f"an API key is one continuous token (letters, digits, - _ and .). What you pasted is {len(value)} characters, "
                f"with {spaces} space/line-break characters and {odd} other symbols. Copy only the key itself.")
    if name == "dt_platform_token" and not (DT_TOKEN_SHAPE.match(value) and value.startswith("dt0s16.")):
        return f"a Dynatrace platform token looks like dt0s16.<id>.<secret>; what you pasted is {_kind(value)}, {len(value)} characters."
    return None


def show(profile: str) -> None:
    s = S.load(profile)
    print(f"profile: {s.profile}  runtime: {s.runtime}")
    for k in S.CONFIG_KEYS:
        v = getattr(s, k, None)
        print(f"  {k:26} {'(set, %d chars)' % len(v) if k == 'dt_rum_snippet' and v else v}")
    print(f"  {'dt_base_url (derived)':26} {s.dt_base_url}")
    for k in S.SECRET_KEYS:
        v = getattr(s, k)
        print(f"  {k:26} {mask(v.get_secret_value()) if v else '-- not set --'}")


def reveal(profile: str, name: str) -> None:
    """Print ONE secret on request (needs a real terminal; refuses when piped or redirected)."""
    if name not in S.SECRET_KEYS or not sys.stdout.isatty():
        sys.exit("Refusing: unknown secret name or output is not an interactive terminal.")
    v = keyring.get_password(f"{S.KEYRING_PREFIX}/{profile}", name)
    print(v if v else f"{name} is not set for profile {profile}")


def check(profile: str) -> int:
    s = S.load(profile)
    ok = True

    def report(name: str, good: bool, detail: str = "") -> None:
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FAIL'}] {name}{': ' + detail if detail else ''}")

    print(f"Checking profile '{profile}' ...")
    if s.has("dt_ingest_token"):  # empty OTLP request: 200 = token valid with trace-ingest scope
        r = httpx.post(s.dt_otlp_traces_url, content=b"", headers={
            "Authorization": f"Api-Token {s.secret('dt_ingest_token')}", "Content-Type": "application/x-protobuf"}, timeout=20)
        report("Dynatrace ingest token (traces)", r.status_code in (200, 204), f"HTTP {r.status_code}")
    else:
        report("Dynatrace ingest token", False, "not set")

    if s.has("dt_platform_token"):
        r = httpx.post(f"{s.dt_apps_url}/platform/storage/query/v1/query:execute", timeout=30,
                       headers={"Authorization": f"Bearer {s.secret('dt_platform_token')}"},
                       json={"query": "fetch spans | limit 1"})
        report("Dynatrace platform token (DQL read)", r.status_code in (200, 202), f"HTTP {r.status_code}")
    else:
        print("  [--] Dynatrace platform token not set (only needed for scripts/verify.py)")

    if s.has("arize_api_key"):
        r = httpx.post(s.arize_otlp_endpoint, content=b"", timeout=20, headers={
            "authorization": s.secret("arize_api_key"), "arize-space-id": s.arize_space_id,
            "Content-Type": "application/x-protobuf"})
        report("Arize API key + space", r.status_code not in (401, 403), f"HTTP {r.status_code}")
    else:
        report("Arize API key", False, "not set")
    return 0 if ok else 1


def push_aws(profile: str, aws_profile: str | None) -> None:
    import boto3

    s = S.load(profile)
    session = boto3.Session(profile_name=aws_profile, region_name=s.aws_region)
    ssm, prefix = session.client("ssm"), f"{S.SSM_ROOT}/{profile}"
    n = 0
    for key in S.CONFIG_KEYS:
        v = getattr(s, key, None)
        if v in (None, ""):
            continue
        ssm.put_parameter(Name=f"{prefix}/config/{key}", Value=str(v), Type="String", Overwrite=True)
        n += 1
    for key in S.SECRET_KEYS:
        if s.has(key):
            ssm.put_parameter(Name=f"{prefix}/secret/{key}", Value=s.secret(key), Type="SecureString", Overwrite=True)
            n += 1
    print(f"Pushed {n} parameters to SSM under {prefix}/ in {s.aws_region} (secrets as SecureString).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--push-aws", action="store_true")
    ap.add_argument("--aws-profile")
    ap.add_argument("--reveal", metavar="SECRET_NAME")
    ap.add_argument("--only", metavar="SECRET_NAME", help="ask for just this one secret (hidden prompt)")
    ap.add_argument("--secrets-only", action="store_true", help="skip the config questions; only ask for secrets (hidden prompts)")
    a = ap.parse_args()
    if a.reveal:
        reveal(a.profile, a.reveal)
    elif a.show:
        show(a.profile)
    elif a.check:
        sys.exit(check(a.profile))
    elif a.push_aws:
        push_aws(a.profile, a.aws_profile)
    else:
        setup(a.profile, a.secrets_only or bool(a.only), a.only)
