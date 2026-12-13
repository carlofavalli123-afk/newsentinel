from newsintel.config.settings import load_settings


def test_keys_from_file_and_env(tmp_path, monkeypatch):
    (tmp_path / "settings.toml").write_text('[api_keys]\nfred = "filekey"\nbls = "blsfile"\n')
    monkeypatch.setenv("NEWSINTEL_BLS_API_KEY", "envkey")
    monkeypatch.delenv("NEWSINTEL_FRED_API_KEY", raising=False)
    s = load_settings(tmp_path)
    assert s.api_key("fred") == "filekey"
    assert s.api_key("bls") == "envkey"  # environment wins
    assert s.api_key("bea") is None


def test_repr_never_contains_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWSINTEL_FRED_API_KEY", "supersecret123")
    s = load_settings(tmp_path)
    assert "supersecret123" not in repr(s)
    assert "fred" in repr(s)


def test_missing_settings_file_is_fine(tmp_path, monkeypatch):
    for var in ("NEWSINTEL_FRED_API_KEY", "NEWSINTEL_BLS_API_KEY", "NEWSINTEL_BEA_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    s = load_settings(tmp_path)
    assert s.api_keys == {}
    assert s.database_path.parent == tmp_path
