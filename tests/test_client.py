import json
import os
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from youtube_email_scraper import client as mod
from youtube_email_scraper.client import (
    ApifyError,
    CreatorLeadsClient,
    MissingTokenError,
    RunFailedError,
    build_input,
    find_channel_emails,
)

from .helpers import ROW_WITHOUT_EMAIL, SAMPLE_ROW, TOKEN, FakeHTTP, NoSleep, http_error, run_object


def make_client(replies, **kwargs):
    fake = FakeHTTP(replies)
    sleep = NoSleep()
    client = CreatorLeadsClient(TOKEN, urlopen=fake, sleep=sleep, **kwargs)
    return client, fake, sleep


def query_of(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class BuildInputTests(unittest.TestCase):
    def test_channel_lookup_matches_the_documented_example(self):
        self.assertEqual(
            build_input(["@LinusTechTips"], max_creators=1),
            {"platforms": ["youtube"], "channels": ["@LinusTechTips"], "maxCreators": 1,
             "enrichEmails": True},
        )

    def test_keyword_search_with_every_filter(self):
        self.assertEqual(
            build_input(
                keywords=["home barista"], max_creators=30, channels_per_keyword=40,
                only_with_email=True, only_verified_email=True, min_subscribers=5000,
                max_subscribers=50000, active_within_days=30, crawl_websites=False, only_new=True,
            ),
            {"platforms": ["youtube"], "searchKeywords": ["home barista"], "maxCreators": 30,
             "maxResults": 40, "onlyWithEmail": True, "onlyVerifiedEmail": True,
             "minFollowers": 5000, "maxFollowers": 50000, "activeWithinDays": 30,
             "onlyNewCreators": True, "enrichEmails": False},
        )

    def test_strips_blanks_and_duplicates(self):
        run_input = build_input([" @mkbhd ", "", "@mkbhd", "@veritasium"], ["  vegan meal prep "])
        self.assertEqual(run_input["channels"], ["@mkbhd", "@veritasium"])
        self.assertEqual(run_input["searchKeywords"], ["vegan meal prep"])

    def test_a_single_string_is_one_channel(self):
        self.assertEqual(build_input("@mkbhd")["channels"], ["@mkbhd"])

    def test_needs_something_to_look_up(self):
        # Without a target the actor would run its sample keyword and bill for it.
        with self.assertRaises(ValueError):
            build_input()
        with self.assertRaises(ValueError):
            build_input(["  "], [])

    def test_extra_fields_are_merged_last_and_count_as_targets(self):
        run_input = build_input(extra={"platforms": ["tiktok"], "profiles": ["gymshark"]})
        self.assertEqual(run_input["platforms"], ["tiktok"])
        self.assertEqual(run_input["profiles"], ["gymshark"])
        run_input = build_input(["@mkbhd"], extra={"maxCreators": 5, "minScore": 50})
        self.assertEqual((run_input["maxCreators"], run_input["minScore"]), (5, 50))
        with self.assertRaises(ValueError):
            build_input(["@mkbhd"], extra=["not", "a", "dict"])

    def test_rejects_values_the_input_schema_rejects(self):
        bad = [
            dict(max_creators=0), dict(max_creators=301), dict(max_creators=True),
            dict(max_creators="10"), dict(channels_per_keyword=0), dict(channels_per_keyword=41),
            dict(min_subscribers=-1), dict(min_subscribers=500, max_subscribers=100),
            dict(active_within_days=3651),
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_input(["@mkbhd"], **kwargs)
        with self.assertRaises(ValueError):
            build_input([f"@c{i}" for i in range(301)], max_creators=300)
        with self.assertRaises(ValueError):
            build_input(keywords=[f"kw {i}" for i in range(51)])
        with self.assertRaises(ValueError):
            build_input([123])

    def test_schema_limits_are_accepted(self):
        run_input = build_input([f"@c{i}" for i in range(300)], [f"kw {i}" for i in range(50)],
                                max_creators=300, channels_per_keyword=40, active_within_days=3650)
        self.assertEqual(len(run_input["channels"]), 300)


class TokenTests(unittest.TestCase):
    def test_missing_token_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MissingTokenError) as ctx:
                CreatorLeadsClient()
        self.assertIn("APIFY_TOKEN", str(ctx.exception))

    def test_blank_token_counts_as_missing(self):
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "   "}, clear=True):
            with self.assertRaises(MissingTokenError):
                CreatorLeadsClient()

    def test_token_comes_from_env_and_only_travels_in_the_header(self):
        fake = FakeHTTP([run_object()])
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": TOKEN}, clear=True):
            client = CreatorLeadsClient(urlopen=fake)
        client.start_run(build_input(["@mkbhd"]))
        request = fake.requests[0]
        self.assertEqual(request.get_header("Authorization"), f"Bearer {TOKEN}")
        self.assertNotIn(TOKEN, request.full_url)
        self.assertNotIn(TOKEN, repr(client))


class StartRunTests(unittest.TestCase):
    def test_posts_the_input_to_the_actor(self):
        client, fake, _ = make_client([run_object()])
        run_input = build_input(["@LinusTechTips"], max_creators=1)
        run = client.start_run(run_input)
        self.assertEqual(run["id"], "RUN123")
        request = fake.requests[0]
        self.assertEqual(request.get_method(), "POST")
        parts = urllib.parse.urlsplit(request.full_url)
        self.assertEqual(parts.netloc, "api.apify.com")
        self.assertEqual(parts.path, "/v2/acts/flash_scraper~creator-leads-scraper/runs")
        self.assertEqual(query_of(request.full_url), {"timeout": "600"})
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data), run_input)

    def test_timeout_and_charge_cap_options(self):
        client, fake, _ = make_client([run_object(), run_object()])
        client.start_run(build_input(["@mkbhd"]), timeout_secs=None)
        self.assertEqual(query_of(fake.urls[0]), {})
        client.start_run(build_input(["@mkbhd"]), timeout_secs=900, max_total_charge_usd=0.05)
        self.assertEqual(query_of(fake.urls[1]), {"timeout": "900", "maxTotalChargeUsd": "0.05"})

    def test_actor_id_without_a_slash_is_used_as_is(self):
        client, fake, _ = make_client([run_object()], actor_id="AbC123xyz")
        client.start_run(build_input(["@mkbhd"]))
        self.assertEqual(urllib.parse.urlsplit(fake.urls[0]).path, "/v2/acts/AbC123xyz/runs")

    def test_api_error_carries_the_api_message_but_never_the_token(self):
        error = http_error(401, {"error": {"type": "token-not-valid",
                                           "message": "Authentication token is not valid."}})
        client, _, _ = make_client([error])
        with self.assertRaises(ApifyError) as ctx:
            client.start_run(build_input(["@mkbhd"]))
        self.assertEqual(ctx.exception.status, 401)
        self.assertEqual(ctx.exception.error_type, "token-not-valid")
        self.assertIn("Authentication token is not valid.", str(ctx.exception))
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_post_is_not_repeated_after_a_network_error(self):
        # The run may have started even though the reply was lost: never start a second one.
        client, fake, sleep = make_client([urllib.error.URLError("connection reset")])
        with self.assertRaises(ApifyError):
            client.start_run(build_input(["@mkbhd"]))
        self.assertEqual(len(fake.requests), 1)
        self.assertEqual(sleep.calls, [])

    def test_post_is_repeated_after_a_rate_limit_refusal(self):
        client, fake, sleep = make_client([http_error(429, headers={"Retry-After": "3"}), run_object()])
        self.assertEqual(client.start_run(build_input(["@mkbhd"]))["id"], "RUN123")
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(sleep.calls, [3.0])

    def test_post_is_not_repeated_after_a_server_error(self):
        client, fake, _ = make_client([http_error(500, b"oops")])
        with self.assertRaises(ApifyError) as ctx:
            client.start_run(build_input(["@mkbhd"]))
        self.assertEqual(ctx.exception.status, 500)
        self.assertEqual(len(fake.requests), 1)

    def test_a_reply_that_is_not_json_is_an_error(self):
        client, _, _ = make_client([b"<html>bad gateway</html>"])
        with self.assertRaises(ApifyError):
            client.start_run(build_input(["@mkbhd"]))


class WaitAndItemsTests(unittest.TestCase):
    def test_wait_polls_until_the_run_ends(self):
        replies = [run_object("RUNNING"), run_object("RUNNING"), run_object("SUCCEEDED")]
        client, fake, _ = make_client(replies)
        seen = []
        run = client.wait_for_run("RUN123", on_status=lambda r: seen.append(r["status"]))
        self.assertEqual(run["status"], "SUCCEEDED")
        self.assertEqual(seen, ["RUNNING", "SUCCEEDED"])
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(urllib.parse.urlsplit(fake.urls[0]).path, "/v2/actor-runs/RUN123")
        self.assertEqual(query_of(fake.urls[0]), {"waitForFinish": "60"})

    def test_wait_gives_up_at_max_wait(self):
        client, _, _ = make_client([run_object("RUNNING")])
        with self.assertRaises(ApifyError) as ctx:
            client.wait_for_run("RUN123", max_wait_secs=0)
        self.assertIn("keeps running", str(ctx.exception))

    def test_get_is_retried_after_server_and_network_errors(self):
        replies = [http_error(502, b"bad gateway"), urllib.error.URLError("reset"), run_object("SUCCEEDED")]
        client, fake, sleep = make_client(replies)
        self.assertEqual(client.get_run("RUN123")["status"], "SUCCEEDED")
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(len(sleep.calls), 2)

    def test_get_gives_up_after_max_retries(self):
        client, fake, _ = make_client([http_error(503, b"down")] * 3, max_retries=2)
        with self.assertRaises(ApifyError) as ctx:
            client.get_run("RUN123")
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(len(fake.requests), 3)

    def test_items_are_read_page_by_page(self):
        rows = [dict(SAMPLE_ROW, handle=f"c{i}") for i in range(5)]
        client, fake, _ = make_client([rows[:2], rows[2:4], rows[4:]])
        self.assertEqual(list(client.iter_items("DS456", page_size=2)), rows)
        offsets = [query_of(url)["offset"] for url in fake.urls]
        self.assertEqual(offsets, ["0", "2", "4"])
        self.assertEqual(urllib.parse.urlsplit(fake.urls[0]).path, "/v2/datasets/DS456/items")

    def test_view_is_passed_through_and_checked(self):
        client, fake, _ = make_client([[SAMPLE_ROW]])
        client.get_items("DS456", view="email_ready")
        self.assertEqual(query_of(fake.urls[0])["view"], "email_ready")
        with self.assertRaises(ValueError):
            client.get_items("DS456", view="not_a_view")


class RunTests(unittest.TestCase):
    def test_run_starts_waits_and_downloads(self):
        replies = [run_object("READY"), run_object("SUCCEEDED", message="Delivered 2 creators."),
                   [SAMPLE_ROW, ROW_WITHOUT_EMAIL]]
        client, fake, _ = make_client(replies)
        result = client.run(build_input(["@examplechannel", "@quietchannel"]))
        self.assertTrue(result.succeeded)
        self.assertEqual(result.run_id, "RUN123")
        self.assertEqual(result.dataset_id, "DS456")
        self.assertEqual(result.status_message, "Delivered 2 creators.")
        self.assertEqual(result.items, [SAMPLE_ROW, ROW_WITHOUT_EMAIL])
        self.assertEqual(result.with_email, [SAMPLE_ROW])
        self.assertEqual(result.console_url, "https://console.apify.com/actors/runs/RUN123")
        self.assertEqual([r.get_method() for r in fake.requests], ["POST", "GET", "GET"])

    def test_rows_are_downloaded_even_when_the_run_timed_out(self):
        replies = [run_object("RUNNING"), run_object("TIMED-OUT"), [SAMPLE_ROW]]
        client, _, _ = make_client(replies)
        result = client.run(build_input(keywords=["home barista"]))
        self.assertFalse(result.succeeded)
        self.assertEqual(result.items, [SAMPLE_ROW])

    def test_find_channel_emails_returns_rows(self):
        fake = FakeHTTP([run_object("RUNNING"), run_object("SUCCEEDED"), [SAMPLE_ROW]])
        with mock.patch("urllib.request.urlopen", fake), \
                mock.patch.dict(os.environ, {"APIFY_TOKEN": TOKEN}, clear=True):
            rows = find_channel_emails(["@examplechannel"], max_creators=1)
        self.assertEqual(rows, [SAMPLE_ROW])
        self.assertEqual(json.loads(fake.requests[0].data)["maxCreators"], 1)

    def test_find_channel_emails_raises_with_the_partial_rows(self):
        fake = FakeHTTP([run_object("RUNNING"), run_object("FAILED", message="boom"), [SAMPLE_ROW]])
        with mock.patch("urllib.request.urlopen", fake), \
                mock.patch.dict(os.environ, {"APIFY_TOKEN": TOKEN}, clear=True):
            with self.assertRaises(RunFailedError) as ctx:
                find_channel_emails(["@examplechannel"])
        self.assertEqual(ctx.exception.result.items, [SAMPLE_ROW])
        self.assertIn("FAILED", str(ctx.exception))


class ConstantsTests(unittest.TestCase):
    def test_constants_match_the_actor(self):
        self.assertEqual(mod.ACTOR_ID, "flash_scraper/creator-leads-scraper")
        self.assertEqual(mod.ACTOR_URL, "https://apify.com/flash_scraper/creator-leads-scraper")
        self.assertGreaterEqual(mod.DEFAULT_RUN_TIMEOUT_SECS, 300)
        self.assertEqual(mod.DATASET_VIEWS,
                         ("overview", "email_ready", "by_platform", "socials", "all_columns"))


if __name__ == "__main__":
    unittest.main()
