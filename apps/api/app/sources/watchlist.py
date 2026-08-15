# Backwards-compatible imports for older modules.
from app.sources.catalog import GDELT_WATCHLIST

# Existing GitHub adapter historically consumed a list of org strings.
from app.sources.catalog import GITHUB_ORGS as _GITHUB_ORG_RECORDS

GITHUB_ORGS = [item["org"] for item in _GITHUB_ORG_RECORDS]
SEC_TICKERS = ["AAPL", "MSFT", "NVDA", "PLTR", "COIN"]
