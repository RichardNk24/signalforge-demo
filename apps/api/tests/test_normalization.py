from app.services.normalization import normalize_company_name, normalize_domain, normalize_text


def test_normalize_domain_removes_scheme_www_and_path():
    assert normalize_domain("https://www.Acme.AI/about") == "acme.ai"


def test_normalize_company_name_removes_legal_suffix():
    assert normalize_company_name("Acme AI, Inc.") == "acme ai"


def test_normalize_text_removes_accents_and_punctuation():
    assert normalize_text("Société Générale — AI") == "societe generale ai"
