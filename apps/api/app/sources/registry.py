from app.core.config import get_settings
from app.sources.ashby import AshbySource
from app.sources.companies_house import CompaniesHouseSource
from app.sources.first_party import FirstPartyWebSource
from app.sources.gdelt import GdeltSource
from app.sources.github import GitHubSource
from app.sources.greenhouse import GreenhouseSource
from app.sources.http import SourceHttpClient
from app.sources.lever import LeverSource
from app.sources.opencorporates import OpenCorporatesSource
from app.sources.rss import RssSource
from app.sources.sec import SecEdgarSource
from app.sources.statuspage import StatusPageSource

SOURCE_META = {
    "gdelt": {"category": "news", "label": "GDELT", "first_party": False},
    "sec_edgar": {"category": "financial", "label": "SEC EDGAR", "first_party": False},
    "github": {"category": "engineering", "label": "GitHub", "first_party": False},
    "companies_house": {"category": "registry", "label": "Companies House", "first_party": False},
    "greenhouse": {"category": "talent", "label": "Greenhouse", "first_party": True},
    "lever": {"category": "talent", "label": "Lever", "first_party": True},
    "ashby": {"category": "talent", "label": "Ashby", "first_party": True},
    "rss": {"category": "first_party", "label": "First-party RSS", "first_party": True},
    "statuspage": {"category": "operations", "label": "Statuspage", "first_party": True},
    "first_party_web": {"category": "first_party", "label": "Company websites", "first_party": True},
    "opencorporates": {"category": "registry", "label": "OpenCorporates", "first_party": False},
}


def _client_for(policy):
    settings = get_settings()
    return SourceHttpClient(
        user_agent=settings.source_user_agent,
        max_attempts=policy.max_attempts,
        min_request_interval_seconds=policy.min_request_interval_seconds,
        base_backoff_seconds=policy.base_backoff_seconds,
        max_backoff_seconds=policy.max_backoff_seconds,
    )


def build_sources():
    settings = get_settings()
    return {
        "gdelt": GdeltSource(_client_for(GdeltSource.policy)),
        "github": GitHubSource(_client_for(GitHubSource.policy), token=settings.github_token),
        "sec_edgar": SecEdgarSource(_client_for(SecEdgarSource.policy)),
        "companies_house": CompaniesHouseSource(
            _client_for(CompaniesHouseSource.policy),
            api_key=settings.companies_house_api_key,
            company_numbers=settings.companies_house_company_number_list,
        ),
        "greenhouse": GreenhouseSource(_client_for(GreenhouseSource.policy)),
        "lever": LeverSource(_client_for(LeverSource.policy)),
        "ashby": AshbySource(_client_for(AshbySource.policy)),
        "rss": RssSource(_client_for(RssSource.policy)),
        "statuspage": StatusPageSource(_client_for(StatusPageSource.policy)),
        "first_party_web": FirstPartyWebSource(_client_for(FirstPartyWebSource.policy)),
        "opencorporates": OpenCorporatesSource(_client_for(OpenCorporatesSource.policy), settings.open_corporates_api_token),
    }


def source_policies():
    return {name: adapter.policy for name, adapter in {
        "gdelt": GdeltSource,
        "github": GitHubSource,
        "sec_edgar": SecEdgarSource,
        "companies_house": CompaniesHouseSource,
        "greenhouse": GreenhouseSource,
        "lever": LeverSource,
        "ashby": AshbySource,
        "rss": RssSource,
        "statuspage": StatusPageSource,
        "first_party_web": FirstPartyWebSource,
        "opencorporates": OpenCorporatesSource,
    }.items()}


def source_configured(name: str, adapter) -> bool:
    if name == "companies_house":
        return bool(getattr(adapter, "api_key", None) and getattr(adapter, "company_numbers", []))
    if name == "opencorporates":
        return bool(getattr(adapter, "api_token", None))
    return True
