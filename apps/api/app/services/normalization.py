import re
import unicodedata
from urllib.parse import urlparse


_CORPORATE_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "company", "co",
    "ltd", "limited", "llc", "plc", "gmbh", "sa", "sas", "sarl",
}


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def normalize_company_name(value: str) -> str:
    tokens = normalize_text(value).split()
    while tokens and tokens[-1] in _CORPORATE_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_domain(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip().lower()
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "").strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host or None
