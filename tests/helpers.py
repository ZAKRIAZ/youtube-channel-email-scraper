"""Test doubles: a fake urlopen that records requests and replays scripted replies."""

import email.message
import io
import json
import urllib.error

TOKEN = "test-token-not-a-real-apify-token"

SAMPLE_ROW = {
    "platform": "youtube",
    "handle": "examplechannel",
    "name": "Example Channel",
    "profile_url": "https://www.youtube.com/@examplechannel",
    "followers": 15600000,
    "followers_estimated": True,
    "email": "business@example.com",
    "email_source": "bio",
    "extra_emails": None,
    "email_status": "risky",
    "has_email": True,
    "lead_score": 82,
    "discovered_via": "input",
}

ROW_WITHOUT_EMAIL = dict(SAMPLE_ROW, handle="quietchannel", email=None, email_source=None,
                         email_status="missing", has_email=False)


def run_object(status="RUNNING", run_id="RUN123", dataset_id="DS456", message=None):
    return {"data": {"id": run_id, "status": status, "defaultDatasetId": dataset_id,
                     "statusMessage": message}}


def http_error(code, body=None, headers=None, url="https://api.apify.com/v2/x"):
    hdrs = email.message.Message()
    for key, value in (headers or {}).items():
        hdrs[key] = value
    raw = json.dumps(body).encode() if isinstance(body, dict) else (body or b"")
    return urllib.error.HTTPError(url, code, "error", hdrs, io.BytesIO(raw))


class FakeResponse:
    def __init__(self, payload):
        self._raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHTTP:
    """Stands in for urllib.request.urlopen."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if not self.replies:
            raise AssertionError(f"unexpected request: {request.get_method()} {request.full_url}")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return FakeResponse(reply)

    @property
    def urls(self):
        return [request.full_url for request in self.requests]


class NoSleep:
    def __init__(self):
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)
