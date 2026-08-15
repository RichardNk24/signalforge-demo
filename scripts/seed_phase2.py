import json
import time
import urllib.request

API = "http://localhost:8000/v1/observations"

OBSERVATIONS = [
    {
        "source": "company_site",
        "event_type": "executive_hire",
        "company": {"name": "Acme AI, Inc.", "domain": "https://www.acme.ai/about"},
        "observed_at": "2026-08-13T15:30:00Z",
        "payload": {"person": "Jane Smith", "role": "VP Sales", "previous_company": "Stripe"},
    },
    {
        "source": "news",
        "event_type": "executive_hire",
        "company": {"name": "ACME AI", "domain": "acme.ai"},
        "observed_at": "2026-08-13T15:48:00Z",
        "payload": {
            "person": "Jane C. Smith",
            "title": "Vice President of Sales",
            "previous_employer": "Stripe",
            "headline": "Former Stripe leader Jane Smith joins Acme AI",
        },
    },
    {
        "source": "linkedin",
        "event_type": "executive_hire",
        "company": {"name": "Acme Artificial Intelligence", "domain": "www.acme.ai"},
        "observed_at": "2026-08-13T16:05:00Z",
        "payload": {"person": "Jane Smith", "role": "VP, Sales", "previous_company": "Stripe"},
    },
    {
        "source": "news",
        "event_type": "executive_hire",
        "company": {"name": "Acme AI", "domain": "acme.ai"},
        "observed_at": "2026-08-13T18:00:00Z",
        "payload": {"person": "John Doe", "role": "Chief Financial Officer", "previous_company": "Square"},
    },
]

for observation in OBSERVATIONS:
    body = json.dumps(observation).encode()
    request = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        print(response.read().decode())
    time.sleep(0.15)
