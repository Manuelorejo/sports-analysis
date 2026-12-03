from scout.config import Settings


def test_supabase_env_name_variants(monkeypatch):
    for k in ("SUPABASE_URL", "SUPABASE_KEY", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY",
              "NEXT_PUBLIC_SUPABASE_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    s = Settings(_env_file=None)
    assert (s.supabase_url, s.supabase_key) == ("https://x.supabase.co", "sb_secret_test")


def test_supabase_classic_names(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://y.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "service-role")
    monkeypatch.delenv("NEXT_PUBLIC_SUPABASE_URL", raising=False)
    s = Settings(_env_file=None)
    assert s.supabase_url == "https://y.supabase.co" and s.supabase_key == "service-role"


def test_publishable_key_is_never_used(monkeypatch):
    for k in ("SUPABASE_KEY", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_x")
    assert Settings(_env_file=None).supabase_key is None
