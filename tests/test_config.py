from __future__ import annotations

import os

import pytest

from litellm_lens.config import (
    HEALTH_CHECK_KEY,
    ConfigError,
    ModelGroup,
    ReferencePrices,
    Settings,
    load_settings,
    settings_from,
)


def test_defaults():
    s = settings_from({})
    assert s == Settings()
    assert s.database_url == ""
    assert s.schema == "public"
    assert s.exclude_api_keys == (HEALTH_CHECK_KEY,)
    assert s.connect_timeout == 10
    assert s.statement_timeout_ms == 30_000
    assert s.history_months == 3
    assert s.premium == ModelGroup("Claude", "claude")
    assert "127.0.0.1:*" in s.allowed_hosts and "localhost:*" in s.allowed_hosts
    assert "http://localhost:*" in s.allowed_origins


def test_load_settings_ignores_the_repo_env_file():
    # The autouse fixture points LITELLM_LENS_ENV_FILE at a missing file.
    assert load_settings() == Settings()


def test_own_database_url_is_used():
    s = settings_from({"LITELLM_LENS_DATABASE_URL": " postgresql://a/x ", "DATABASE_URL": "postgresql://b/y"})
    assert s.database_url == "postgresql://a/x"


def test_generic_database_url_is_ignored():
    assert settings_from({"DATABASE_URL": "postgresql://b/y"}).database_url == ""


def test_no_url_leaves_conninfo_empty_for_libpq_defaults():
    assert settings_from({"PGHOST": "db.example.com"}).database_url == ""


@pytest.mark.parametrize("schema", ["litellm", "_x1", "Spend_2"])
def test_schema_accepts_identifiers(schema):
    assert settings_from({"LITELLM_LENS_SCHEMA": schema}).schema == schema


def test_blank_schema_means_public():
    assert settings_from({"LITELLM_LENS_SCHEMA": "  "}).schema == "public"


@pytest.mark.parametrize("schema", ['a"b', "a.b", "1abc", "a b", "x;drop table y"])
def test_schema_rejects_non_identifiers(schema):
    with pytest.raises(ConfigError, match="LITELLM_LENS_SCHEMA"):
        settings_from({"LITELLM_LENS_SCHEMA": schema})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ()),
        (" , ", ()),
        ("a", ("a",)),
        (" a , b ,, c ", ("a", "b", "c")),
    ],
)
def test_exclude_api_keys(raw, expected):
    assert settings_from({"LITELLM_LENS_EXCLUDE_API_KEYS": raw}).exclude_api_keys == expected


def test_exclude_api_keys_unset_keeps_health_check_key():
    assert settings_from({}).exclude_api_keys == (HEALTH_CHECK_KEY,)


def test_timeouts():
    s = settings_from({"LITELLM_LENS_CONNECT_TIMEOUT": " 3 ", "LITELLM_LENS_STATEMENT_TIMEOUT": "45"})
    assert s.connect_timeout == 3
    assert s.statement_timeout_ms == 45_000
    assert settings_from({"LITELLM_LENS_STATEMENT_TIMEOUT": "0"}).statement_timeout_ms == 0


@pytest.mark.parametrize("name", ["LITELLM_LENS_CONNECT_TIMEOUT", "LITELLM_LENS_STATEMENT_TIMEOUT"])
@pytest.mark.parametrize(("raw", "message"), [("-1", "negative"), ("1.5", "whole number"), ("ten", "whole number")])
def test_timeouts_reject_bad_values(name, raw, message):
    with pytest.raises(ConfigError, match=message):
        settings_from({name: raw})


def test_history_months():
    assert settings_from({"LITELLM_LENS_HISTORY_MONTHS": " 6 "}).history_months == 6
    assert settings_from({"LITELLM_LENS_HISTORY_MONTHS": "24"}).history_months == 24


@pytest.mark.parametrize(
    ("raw", "message"), [("0", "from 1 to 24"), ("25", "from 1 to 24"), ("-1", "negative"), ("x", "whole")]
)
def test_history_months_rejects_bad_values(raw, message):
    with pytest.raises(ConfigError, match=message):
        settings_from({"LITELLM_LENS_HISTORY_MONTHS": raw})


@pytest.mark.parametrize("group", ["premium", "flagship", "savings"])
def test_model_groups_parse_label_and_regex(group):
    s = settings_from({f"LITELLM_LENS_{group.upper()}_MODELS": " GPT = ^gpt-(4|5) "})
    assert getattr(s, group) == ModelGroup("GPT", "^gpt-(4|5)")


def test_model_group_pattern_may_contain_equals_sign():
    assert settings_from({"LITELLM_LENS_PREMIUM_MODELS": "Eq=a=b"}).premium == ModelGroup("Eq", "a=b")


@pytest.mark.parametrize("raw", ["no-separator", "=^claude", "Claude=", " = "])
def test_model_group_shape_errors(raw):
    with pytest.raises(ConfigError, match="Label=regex"):
        settings_from({"LITELLM_LENS_PREMIUM_MODELS": raw})


def test_model_group_bad_regex():
    with pytest.raises(ConfigError, match="invalid regular expression"):
        settings_from({"LITELLM_LENS_FLAGSHIP_MODELS": "Opus=(opus"})


def test_reference_prices():
    s = settings_from({"LITELLM_LENS_REFERENCE_PRICES": " GPT 5 = 1.25, 0, 0.125 ,10 "})
    assert s.reference == ReferencePrices("GPT 5", 1.25, 0.0, 0.125, 10.0)


@pytest.mark.parametrize(
    "raw",
    [
        "Model=1,2,3",  # too few
        "Model=1,2,3,4,5",  # too many
        "Model=1,2,x,4",  # not a number
        "Model=1,-2,3,4",  # negative
        "=1,2,3,4",  # no name
        "1,2,3,4",  # no separator
    ],
)
def test_reference_prices_errors(raw):
    with pytest.raises(ConfigError, match="LITELLM_LENS_REFERENCE_PRICES"):
        settings_from({"LITELLM_LENS_REFERENCE_PRICES": raw})


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "NaN"])
def test_reference_prices_reject_non_finite(bad):
    with pytest.raises(ConfigError, match="LITELLM_LENS_REFERENCE_PRICES"):
        settings_from({"LITELLM_LENS_REFERENCE_PRICES": f"Model=1,{bad},1,1"})


@pytest.mark.parametrize("schema", ['x"y', "a.b", ""])
def test_settings_validates_schema_itself(schema):
    with pytest.raises(ConfigError, match="LITELLM_LENS_SCHEMA"):
        Settings(schema=schema)


@pytest.mark.parametrize(
    ("name", "field"),
    [("LITELLM_LENS_ALLOWED_HOSTS", "allowed_hosts"), ("LITELLM_LENS_ALLOWED_ORIGINS", "allowed_origins")],
)
def test_allowed_hosts_and_origins(name, field):
    s = settings_from({name: " spend.example.com , https://spend.example.com:* ,, "})
    assert getattr(s, field) == ("spend.example.com", "https://spend.example.com:*")
    assert getattr(settings_from({name: "  "}), field) == getattr(Settings(), field)


# load_dotenv writes to os.environ; each test registers the names its file sets so
# they are removed again at teardown.
FILE_VAR = "LITELLM_LENS_SCHEMA"


@pytest.fixture
def env_file_from_cwd(monkeypatch, tmp_path):
    """No LITELLM_LENS_ENV_FILE, and a working directory away from the repo's .env."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LITELLM_LENS_ENV_FILE")
    monkeypatch.setenv(FILE_VAR, "unset")
    monkeypatch.delenv(FILE_VAR)
    return tmp_path


def test_env_file_in_cwd_is_loaded(env_file_from_cwd):
    (env_file_from_cwd / ".env").write_text(f"{FILE_VAR}=from_cwd\n")
    assert load_settings().schema == "from_cwd"


def test_env_file_in_parent_is_not_searched(env_file_from_cwd, monkeypatch):
    (env_file_from_cwd / ".env").write_text(f"{FILE_VAR}=from_parent\n")
    child = env_file_from_cwd / "child"
    child.mkdir()
    monkeypatch.chdir(child)
    assert load_settings().schema == "public"
    assert FILE_VAR not in os.environ


def test_explicit_env_file_is_loaded(monkeypatch, tmp_path):
    monkeypatch.setenv(FILE_VAR, "unset")
    monkeypatch.delenv(FILE_VAR)
    path = tmp_path / "custom.env"
    path.write_text(f"{FILE_VAR}=from_file\n")
    monkeypatch.setenv("LITELLM_LENS_ENV_FILE", str(path))
    assert load_settings().schema == "from_file"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root can read any file")
def test_unreadable_env_file_is_an_error(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    path.write_text(f"{FILE_VAR}=secret\n")
    path.chmod(0)
    monkeypatch.setenv("LITELLM_LENS_ENV_FILE", str(path))
    try:
        with pytest.raises(ConfigError, match="cannot read"):
            load_settings()
    finally:
        path.chmod(0o600)
