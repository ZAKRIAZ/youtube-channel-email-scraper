"""YouTube channel email finder: a small client for the Creator Leads Scraper actor on Apify.

It starts the actor on your own Apify account (token from the APIFY_TOKEN environment
variable), waits for the run and returns one row per YouTube channel. Apify bills the
run to your account: https://apify.com/flash_scraper/creator-leads-scraper/pricing
"""

__version__ = "0.1.0"

from .client import (  # noqa: E402
    ACTOR_ID,
    ACTOR_URL,
    ApifyError,
    CreatorLeadsClient,
    MissingTokenError,
    RunFailedError,
    RunResult,
    build_input,
    find_channel_emails,
)

__all__ = [
    "__version__",
    "ACTOR_ID",
    "ACTOR_URL",
    "ApifyError",
    "CreatorLeadsClient",
    "MissingTokenError",
    "RunFailedError",
    "RunResult",
    "build_input",
    "find_channel_emails",
]
