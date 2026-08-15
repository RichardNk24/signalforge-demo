# Real public endpoints used as demo anchors. These are deliberately explicit so the
# provenance chain is inspectable and the demo does not pretend to solve arbitrary-web
# discovery before the semantic extraction phase.

GDELT_WATCHLIST = [
    {"name": "OpenAI", "domain": "openai.com"},
    {"name": "Anthropic", "domain": "anthropic.com"},
    {"name": "Hugging Face", "domain": "huggingface.co"},
    {"name": "Mistral AI", "domain": "mistral.ai"},
    {"name": "Vercel", "domain": "vercel.com"},
    {"name": "ClickHouse", "domain": "clickhouse.com"},
    {"name": "Revolut", "domain": "revolut.com"},
    {"name": "Klarna", "domain": "klarna.com"},
]

GITHUB_ORGS = [
    {"org": "openai", "name": "OpenAI", "domain": "openai.com"},
    {"org": "huggingface", "name": "Hugging Face", "domain": "huggingface.co"},
    {"org": "vercel", "name": "Vercel", "domain": "vercel.com"},
    {"org": "ClickHouse", "name": "ClickHouse", "domain": "clickhouse.com"},
    {"org": "stripe", "name": "Stripe", "domain": "stripe.com"},
    {"org": "mistralai", "name": "Mistral AI", "domain": "mistral.ai"},
]

GREENHOUSE_BOARDS = [
    {"board": "anthropic", "name": "Anthropic", "domain": "anthropic.com"},
    {"board": "clickhouse", "name": "ClickHouse", "domain": "clickhouse.com"},
    {"board": "stripe", "name": "Stripe", "domain": "stripe.com"},
]

ASHBY_BOARDS = [
    {"board": "openai", "name": "OpenAI", "domain": "openai.com"},
    {"board": "vercel", "name": "Vercel", "domain": "vercel.com"},
]

LEVER_SITES = [
    {"site": "mistral", "name": "Mistral AI", "domain": "mistral.ai", "region": "global"},
]

RSS_FEEDS = [
    {"url": "https://openai.com/news/rss.xml", "name": "OpenAI", "domain": "openai.com"},
]

STATUSPAGES = [
    {"url": "https://status.openai.com/api/v2/incidents.json", "name": "OpenAI", "domain": "openai.com"},
    {"url": "https://status.anthropic.com/api/v2/incidents.json", "name": "Anthropic", "domain": "anthropic.com"},
]

FIRST_PARTY_PAGES = [
    {"url": "https://www.anthropic.com/news", "name": "Anthropic", "domain": "anthropic.com", "kind": "newsroom"},
    {"url": "https://clickhouse.com/blog", "name": "ClickHouse", "domain": "clickhouse.com", "kind": "blog"},
    {"url": "https://vercel.com/changelog", "name": "Vercel", "domain": "vercel.com", "kind": "changelog"},
]
