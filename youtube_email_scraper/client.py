"""Client for the Creator Leads Scraper actor on Apify, used as a YouTube channel email finder.

This module does not scrape YouTube itself. It starts the Apify actor
``flash_scraper/creator-leads-scraper`` on your own Apify account with your own API
token, waits for the run to finish and downloads the rows. Apify bills the run to
your account at the actor's per-row price:
https://apify.com/flash_scraper/creator-leads-scraper/pricing

Standard library only. The token is read from the ``APIFY_TOKEN`` environment
variable and is only ever sent in the ``Authorization`` header, never in a URL,
an error message or a repr.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence

__all__ = [
    "ACTOR_ID",
    "ACTOR_URL",
    "API_BASE_URL",
    "TOKEN_ENV_VAR",
    "DATASET_VIEWS",
    "DEFAULT_RUN_TIMEOUT_SECS",
    "ApifyError",
    "MissingTokenError",
    "RunFailedError",
    "RunResult",
    "CreatorLeadsClient",
    "build_input",
    "find_channel_emails",
]

ACTOR_ID = "flash_scraper/creator-leads-scraper"
ACTOR_URL = "https://apify.com/flash_scraper/creator-leads-scraper"
API_BASE_URL = "https://api.apify.com/v2"
TOKEN_ENV_VAR = "APIFY_TOKEN"
USER_AGENT = "youtube-email-scraper-client/0.1.0 (python urllib)"

# Run timeout sent with every run unless you pass another one. The actor keeps up to
# 90 seconds of the run timeout in reserve for its final push, so a very short timeout
# leaves little time to fetch channels: use 300 seconds or more.
DEFAULT_RUN_TIMEOUT_SECS = 600
DEFAULT_MAX_CREATORS = 10

# Limits copied from the actor's input schema.
MAX_CREATORS_LIMIT = 300  # maxCreators: 1-300
MAX_PER_KEYWORD = 40  # maxResults: 1-40
MAX_KEYWORDS = 50  # searchKeywords: at most 50 entries
MAX_CHANNELS = 300  # channels: at most 300 entries
MAX_ACTIVE_WITHIN_DAYS = 3650  # activeWithinDays: 0-3650

TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"})
# Column views defined in the actor's dataset schema (?view=... on the items endpoint).
DATASET_VIEWS = ("overview", "email_ready", "by_platform", "socials", "all_columns")

# Input keys that name something for the actor to look up.
_TARGET_KEYS = ("channels", "searchKeywords", "profiles", "usernames")


class ApifyError(RuntimeError):
    """An Apify API call failed. The message never contains your API token."""

    def __init__(self, message: str, *, status: Optional[int] = None, error_type: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.error_type = error_type


class MissingTokenError(ApifyError):
    """No Apify API token was given and APIFY_TOKEN is not set."""


class RunFailedError(ApifyError):
    """The actor run ended in FAILED, ABORTED or TIMED-OUT.

    ``result`` holds the run and any rows it delivered before it stopped.
    """

    def __init__(self, result: "RunResult"):
        super().__init__(
            f"Actor run {result.run_id} ended {result.status}: {result.status_message or 'no status message'}"
        )
        self.result = result


@dataclass
class RunResult:
    """One finished actor run and the rows it delivered."""

    run_id: str
    status: str
    status_message: Optional[str]
    dataset_id: Optional[str]
    items: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.status == "SUCCEEDED"

    @property
    def console_url(self) -> str:
        """The run's page in Apify Console (log, cost, storages)."""
        return f"https://console.apify.com/actors/runs/{self.run_id}"

    @property
    def with_email(self) -> List[Dict[str, Any]]:
        """Rows that carry an email address."""
        return [row for row in self.items if row.get("email")]


def _clean_list(values: Optional[Sequence[str]], name: str) -> List[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    cleaned: List[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"{name}: expected text, got {type(value).__name__}")
        value = value.strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def _check_int(name: str, value: Any, low: int, high: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")
    if value < low or (high is not None and value > high):
        bounds = f"{low}-{high}" if high is not None else f"{low} or more"
        raise ValueError(f"{name} must be {bounds}, got {value}")
    return value


def build_input(
    channels: Optional[Sequence[str]] = None,
    keywords: Optional[Sequence[str]] = None,
    *,
    max_creators: int = DEFAULT_MAX_CREATORS,
    channels_per_keyword: Optional[int] = None,
    only_with_email: bool = False,
    only_verified_email: bool = False,
    min_subscribers: int = 0,
    max_subscribers: int = 0,
    active_within_days: int = 0,
    crawl_websites: bool = True,
    only_new: bool = False,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the actor input for a YouTube-only run.

    channels: @handles, channel URLs, ``UC...`` channel ids or video links.
    keywords: YouTube search keywords; each finds about 30 channels.
    max_creators: channels to deliver (and pay for), 1-300. The actor stops at this
        number and never looks up the rest of a longer channel list.
    extra: any other actor input fields, merged last (they win).
    """
    channel_list = _clean_list(channels, "channels")
    keyword_list = _clean_list(keywords, "keywords")
    if len(channel_list) > MAX_CHANNELS:
        raise ValueError(f"at most {MAX_CHANNELS} channels per run, got {len(channel_list)}")
    if len(keyword_list) > MAX_KEYWORDS:
        raise ValueError(f"at most {MAX_KEYWORDS} keywords per run, got {len(keyword_list)}")
    _check_int("max_creators", max_creators, 1, MAX_CREATORS_LIMIT)
    if channels_per_keyword is not None:
        _check_int("channels_per_keyword", channels_per_keyword, 1, MAX_PER_KEYWORD)
    _check_int("min_subscribers", min_subscribers, 0)
    _check_int("max_subscribers", max_subscribers, 0)
    if min_subscribers and max_subscribers and max_subscribers < min_subscribers:
        raise ValueError("max_subscribers is below min_subscribers")
    _check_int("active_within_days", active_within_days, 0, MAX_ACTIVE_WITHIN_DAYS)

    run_input: Dict[str, Any] = {"platforms": ["youtube"]}
    if channel_list:
        run_input["channels"] = channel_list
    if keyword_list:
        run_input["searchKeywords"] = keyword_list
    run_input["maxCreators"] = max_creators
    if channels_per_keyword is not None:
        run_input["maxResults"] = channels_per_keyword
    if only_with_email:
        run_input["onlyWithEmail"] = True
    if only_verified_email:
        run_input["onlyVerifiedEmail"] = True
    if min_subscribers:
        run_input["minFollowers"] = min_subscribers
    if max_subscribers:
        run_input["maxFollowers"] = max_subscribers
    if active_within_days:
        run_input["activeWithinDays"] = active_within_days
    if only_new:
        run_input["onlyNewCreators"] = True
    run_input["enrichEmails"] = bool(crawl_websites)
    if extra:
        if not isinstance(extra, Mapping):
            raise ValueError("extra must be a JSON object / dict of actor input fields")
        run_input.update(extra)
    if not any(run_input.get(key) for key in _TARGET_KEYS):
        # Without a target the actor would run its own sample keyword, and you would pay for it.
        raise ValueError("give at least one YouTube channel or search keyword")
    return run_input


def _data(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        return payload["data"]
    raise ApifyError("unexpected response from the Apify API (no 'data' object)")


def _error_details(exc: urllib.error.HTTPError) -> tuple:
    try:
        body = exc.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - the status code is still worth reporting
        body = ""
    try:
        error = json.loads(body).get("error") or {}
        return error.get("message") or body[:300], error.get("type")
    except (ValueError, AttributeError):
        return body[:300], None


def _retry_after(exc: Optional[urllib.error.HTTPError], attempt: int) -> float:
    if exc is not None and exc.headers is not None:
        value = exc.headers.get("Retry-After")
        if value and value.strip().isdigit():
            return min(float(value.strip()), 60.0)
    return float(min(2 ** (attempt + 1), 30))


class CreatorLeadsClient:
    """Run the Creator Leads Scraper actor through the Apify REST API.

    token: your Apify API token. Defaults to the APIFY_TOKEN environment variable.
    actor_id: ``username/actor-name`` or an actor id.
    urlopen, sleep: injection points for tests.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        actor_id: str = ACTOR_ID,
        base_url: str = API_BASE_URL,
        http_timeout: float = 120.0,
        max_retries: int = 4,
        urlopen: Optional[Callable[..., Any]] = None,
        sleep: Optional[Callable[[float], None]] = None,
    ):
        if token is None:
            token = os.environ.get(TOKEN_ENV_VAR, "")
        token = (token or "").strip()
        if not token:
            raise MissingTokenError(
                f"No Apify API token: set the {TOKEN_ENV_VAR} environment variable to the token "
                "from https://console.apify.com/settings/integrations"
            )
        self._token = token
        self.actor_id = actor_id.strip()
        self.base_url = base_url.rstrip("/")
        # GET /actor-runs/{id}?waitForFinish=60 is held open for up to 60 s.
        self.http_timeout = max(float(http_timeout), 75.0)
        self.max_retries = max(int(max_retries), 0)
        self._urlopen = urlopen or urllib.request.urlopen
        self._sleep = sleep or time.sleep

    def __repr__(self) -> str:
        return f"{type(self).__name__}(actor_id={self.actor_id!r}, base_url={self.base_url!r})"

    @property
    def _actor_path(self) -> str:
        return urllib.parse.quote(self.actor_id.replace("/", "~"), safe="~")

    def _request(self, method: str, path: str, *, query: Optional[Mapping[str, Any]] = None,
                 body: Any = None) -> Any:
        url = self.base_url + path
        params = {key: value for key, value in (query or {}).items() if value is not None}
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with self._urlopen(request, timeout=self.http_timeout) as response:
                    raw = response.read()
            except urllib.error.HTTPError as exc:
                # A 429 means the API refused the request, so even a POST is safe to repeat.
                retriable = exc.code == 429 or (method == "GET" and exc.code >= 500)
                if retriable and attempt < attempts - 1:
                    self._sleep(_retry_after(exc, attempt))
                    continue
                message, error_type = _error_details(exc)
                raise ApifyError(f"{method} {path} -> HTTP {exc.code}: {message}",
                                 status=exc.code, error_type=error_type) from None
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                # Never repeat a POST after a network error: the run may have started.
                if method == "GET" and attempt < attempts - 1:
                    self._sleep(_retry_after(None, attempt))
                    continue
                reason = getattr(exc, "reason", None) or exc.__class__.__name__
                raise ApifyError(f"{method} {path} -> network error: {reason}") from None
            if not raw.strip():
                return None
            try:
                return json.loads(raw.decode("utf-8"))
            except ValueError:
                raise ApifyError(f"{method} {path} -> response is not JSON") from None
        raise ApifyError(f"{method} {path} -> gave up after {attempts} attempts")  # pragma: no cover

    def start_run(self, run_input: Mapping[str, Any], *,
                  timeout_secs: Optional[int] = DEFAULT_RUN_TIMEOUT_SECS,
                  max_total_charge_usd: Optional[float] = None,
                  memory_mbytes: Optional[int] = None) -> Dict[str, Any]:
        """Start one run and return the run object without waiting.

        timeout_secs=None uses the actor's own default timeout (3600 s).
        max_total_charge_usd caps what Apify may charge for this run.
        """
        query = {
            "timeout": timeout_secs,
            "maxTotalChargeUsd": max_total_charge_usd,
            "memory": memory_mbytes,
        }
        return _data(self._request("POST", f"/acts/{self._actor_path}/runs", query=query,
                                   body=dict(run_input)))

    def get_run(self, run_id: str, *, wait_secs: int = 0) -> Dict[str, Any]:
        """Read a run; wait_secs (0-60) asks the API to hold the reply until the run ends."""
        query = {"waitForFinish": min(max(int(wait_secs), 0), 60)} if wait_secs else None
        return _data(self._request("GET", f"/actor-runs/{urllib.parse.quote(run_id)}", query=query))

    def wait_for_run(self, run_id: str, *, max_wait_secs: Optional[float] = None,
                     on_status: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """Poll until the run reaches SUCCEEDED, FAILED, ABORTED or TIMED-OUT."""
        started = time.monotonic()
        last_status = None
        while True:
            run = self.get_run(run_id, wait_secs=60)
            status = run.get("status")
            if on_status is not None and status != last_status:
                on_status(run)
            last_status = status
            if status in TERMINAL_STATUSES:
                return run
            if max_wait_secs is not None and time.monotonic() - started >= max_wait_secs:
                raise ApifyError(f"run {run_id} is still {status} after {max_wait_secs:g} s; "
                                 "it keeps running on Apify")

    def iter_items(self, dataset_id: str, *, view: Optional[str] = None,
                   page_size: int = 1000) -> Iterator[Dict[str, Any]]:
        """Yield every row of a dataset, page by page."""
        if view is not None and view not in DATASET_VIEWS:
            raise ValueError(f"view must be one of {', '.join(DATASET_VIEWS)}")
        offset = 0
        while True:
            page = self._request("GET", f"/datasets/{urllib.parse.quote(dataset_id)}/items",
                                 query={"format": "json", "offset": offset, "limit": page_size,
                                        "view": view})
            if not isinstance(page, list):
                raise ApifyError("unexpected response from the Apify API (dataset items are not a list)")
            for row in page:
                yield row
            if len(page) < page_size:
                return
            offset += len(page)

    def get_items(self, dataset_id: str, *, view: Optional[str] = None) -> List[Dict[str, Any]]:
        return list(self.iter_items(dataset_id, view=view))

    def run(self, run_input: Mapping[str, Any], *,
            timeout_secs: Optional[int] = DEFAULT_RUN_TIMEOUT_SECS,
            max_total_charge_usd: Optional[float] = None,
            view: Optional[str] = None,
            on_status: Optional[Callable[[Dict[str, Any]], None]] = None) -> RunResult:
        """Start a run, wait for it and download its rows (also after FAILED/TIMED-OUT)."""
        run = self.start_run(run_input, timeout_secs=timeout_secs,
                             max_total_charge_usd=max_total_charge_usd)
        if on_status is not None:
            on_status(run)
        if run.get("status") not in TERMINAL_STATUSES:
            run = self.wait_for_run(run["id"], on_status=on_status)
        dataset_id = run.get("defaultDatasetId")
        items = self.get_items(dataset_id, view=view) if dataset_id else []
        return RunResult(run_id=run["id"], status=run.get("status", ""),
                         status_message=run.get("statusMessage"), dataset_id=dataset_id,
                         items=items)


def find_channel_emails(
    channels: Optional[Sequence[str]] = None,
    keywords: Optional[Sequence[str]] = None,
    *,
    token: Optional[str] = None,
    timeout_secs: Optional[int] = DEFAULT_RUN_TIMEOUT_SECS,
    max_total_charge_usd: Optional[float] = None,
    **input_options: Any,
) -> List[Dict[str, Any]]:
    """Look up YouTube channels and return one row per channel delivered.

    >>> rows = find_channel_emails(["@LinusTechTips"], max_creators=1)  # doctest: +SKIP
    >>> rows[0]["email"], rows[0]["email_status"]  # doctest: +SKIP

    Raises RunFailedError (with ``.result.items``) when the run does not succeed.
    """
    client = CreatorLeadsClient(token)
    result = client.run(build_input(channels, keywords, **input_options),
                        timeout_secs=timeout_secs, max_total_charge_usd=max_total_charge_usd)
    if not result.succeeded:
        raise RunFailedError(result)
    return result.items
