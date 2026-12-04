import contextlib
import csv
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from youtube_email_scraper import cli

from .helpers import ROW_WITHOUT_EMAIL, SAMPLE_ROW, TOKEN, FakeHTTP, http_error, run_object

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def run_cli(argv, replies=None, env=None, out=None):
    """Run cli.main with fake HTTP; return (exit_code, stdout, stderr, fake)."""
    fake = FakeHTTP(replies or [])
    out, err = out or io.StringIO(), io.StringIO()
    environ = {"APIFY_TOKEN": TOKEN} if env is None else env
    with mock.patch("urllib.request.urlopen", fake), mock.patch.dict(os.environ, environ, clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue() if isinstance(out, io.StringIO) else None, err.getvalue(), fake


def legacy_stdout():
    """A stdout like a redirected one on Windows with Python 3.14 or older: a cp1252 code page."""
    raw = io.BytesIO()
    return raw, io.TextIOWrapper(raw, encoding="cp1252", newline="")


class HelpTests(unittest.TestCase):
    def test_help(self):
        code, out, _, fake = run_cli(["--help"])
        self.assertEqual(code, 0)
        for text in ("APIFY_TOKEN", "--channel", "--keyword", "--max-creators", "bills the run",
                     "https://apify.com/flash_scraper/creator-leads-scraper/pricing"):
            self.assertIn(text, out)
        self.assertEqual(fake.requests, [])

    def test_python_dash_m_help(self):
        env = {key: value for key, value in os.environ.items() if key != "APIFY_TOKEN"}
        proc = subprocess.run([sys.executable, "-m", "youtube_email_scraper", "--help"],
                              cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage: python -m youtube_email_scraper", proc.stdout)


class DryRunTests(unittest.TestCase):
    def test_dry_run_prints_the_input_and_needs_no_token(self):
        code, out, _, fake = run_cli(["--channel", "@LinusTechTips", "--max-creators", "1", "--dry-run"],
                                     env={})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"platforms": ["youtube"], "channels": ["@LinusTechTips"],
                                           "maxCreators": 1, "enrichEmails": True})
        self.assertEqual(fake.requests, [])

    def test_flags_map_to_actor_fields(self):
        argv = ["-k", "home barista", "-k", "espresso", "-n", "30", "--per-keyword", "40",
                "--only-with-email", "--only-verified-email", "--min-subscribers", "5000",
                "--max-subscribers", "50000", "--active-within-days", "30", "--only-new",
                "--no-website-crawl", "--dry-run"]
        code, out, _, _ = run_cli(argv)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {
            "platforms": ["youtube"], "searchKeywords": ["home barista", "espresso"],
            "maxCreators": 30, "maxResults": 40, "onlyWithEmail": True, "onlyVerifiedEmail": True,
            "minFollowers": 5000, "maxFollowers": 50000, "activeWithinDays": 30,
            "onlyNewCreators": True, "enrichEmails": False})

    def test_channels_file_and_input_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            channels = pathlib.Path(tmp, "channels.txt")
            channels.write_text("# my list\n@mkbhd\n\nhttps://www.youtube.com/@veritasium\n", encoding="utf-8")
            extra = pathlib.Path(tmp, "extra.json")
            extra.write_text(json.dumps({"minScore": 60, "emailDomains": ["@gmail.com"]}), encoding="utf-8")
            code, out, _, _ = run_cli(["--channels-file", str(channels), "--input", str(extra),
                                       "-n", "2", "--dry-run"])
        self.assertEqual(code, 0)
        sent = json.loads(out)
        self.assertEqual(sent["channels"], ["@mkbhd", "https://www.youtube.com/@veritasium"])
        self.assertEqual((sent["minScore"], sent["emailDomains"]), (60, ["@gmail.com"]))

    def test_input_file_must_be_an_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.json")
            extra.write_text("[1, 2]", encoding="utf-8")
            code, _, err, _ = run_cli(["-c", "@mkbhd", "--input", str(extra), "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("JSON object", err)

    def test_warns_when_more_channels_than_max_creators(self):
        code, _, err, _ = run_cli(["-c", "@a", "-c", "@b", "-c", "@c", "-n", "2", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("3 channels listed but --max-creators is 2", err)

    def test_warns_about_short_timeouts(self):
        code, _, err, _ = run_cli(["-c", "@a", "--timeout", "120", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("use 300 or more", err)


class UsageErrorTests(unittest.TestCase):
    def test_nothing_to_look_up(self):
        code, _, err, fake = run_cli(["--max-creators", "5"])
        self.assertEqual(code, 2)
        self.assertIn("at least one YouTube channel or search keyword", err)
        self.assertEqual(fake.requests, [])

    def test_out_of_range_values(self):
        for argv in (["-c", "@a", "-n", "0"], ["-c", "@a", "-n", "301"], ["-c", "@a", "--per-keyword", "41"],
                     ["-c", "@a", "--timeout", "-1"], ["-c", "@a", "--max-charge-usd", "0"]):
            with self.subTest(argv=argv):
                code, _, _, fake = run_cli(argv)
                self.assertEqual(code, 2)
                self.assertEqual(fake.requests, [])

    def test_missing_token(self):
        code, out, err, fake = run_cli(["-c", "@mkbhd"], env={})
        self.assertEqual(code, 2)
        self.assertIn("APIFY_TOKEN", err)
        self.assertEqual(out, "")
        self.assertEqual(fake.requests, [])


class RunTests(unittest.TestCase):
    def test_json_output_to_a_file(self):
        replies = [run_object("READY"), run_object("RUNNING"),
                   run_object("SUCCEEDED", message="Delivered 2 creators."), [SAMPLE_ROW, ROW_WITHOUT_EMAIL]]
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp, "rows.json")
            code, out, err, fake = run_cli(["-c", "@examplechannel", "-c", "@quietchannel",
                                            "-o", str(target)], replies)
            rows = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(rows, [SAMPLE_ROW, ROW_WITHOUT_EMAIL])
        self.assertIn("https://console.apify.com/actors/runs/RUN123", err)
        self.assertIn("Run SUCCEEDED: 2 row(s)", err)
        self.assertIn("1 with an email", err)
        self.assertIn("Delivered 2 creators.", err)
        self.assertNotIn(TOKEN, err)
        sent = json.loads(fake.requests[0].data)
        self.assertEqual(sent["channels"], ["@examplechannel", "@quietchannel"])

    def test_csv_output_to_stdout(self):
        replies = [run_object("SUCCEEDED"), [SAMPLE_ROW, dict(ROW_WITHOUT_EMAIL, extra_emails=["a@b.c"])]]
        code, out, _, _ = run_cli(["-c", "@examplechannel", "--format", "csv", "-q"], replies)
        self.assertEqual(code, 0)
        rows = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual(list(rows[0].keys()), list(SAMPLE_ROW.keys()))
        self.assertEqual(rows[0]["email"], "business@example.com")
        self.assertEqual(rows[0]["followers_estimated"], "true")
        self.assertEqual(rows[1]["email"], "")
        self.assertEqual(rows[1]["extra_emails"], '["a@b.c"]')

    def test_jsonl_and_view(self):
        replies = [run_object("SUCCEEDED"), [{"handle": "examplechannel", "email": "business@example.com"}]]
        code, out, _, fake = run_cli(["-c", "@examplechannel", "--view", "email_ready", "--format", "jsonl"],
                                     replies)
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(line) for line in out.splitlines()],
                         [{"handle": "examplechannel", "email": "business@example.com"}])
        self.assertIn("view=email_ready", fake.urls[-1])

    def test_timeout_and_charge_cap_reach_the_api(self):
        replies = [run_object("SUCCEEDED"), []]
        code, _, _, fake = run_cli(["-c", "@a", "--timeout", "900", "--max-charge-usd", "0.5", "-q"], replies)
        self.assertEqual(code, 0)
        self.assertIn("timeout=900", fake.urls[0])
        self.assertIn("maxTotalChargeUsd=0.5", fake.urls[0])
        code, _, _, fake = run_cli(["-c", "@a", "--timeout", "0", "-q"], [run_object("SUCCEEDED"), []])
        self.assertNotIn("timeout=", fake.urls[0])

    def test_zero_rows_is_still_a_success(self):
        replies = [run_object("SUCCEEDED", message="0 creators delivered: the handle was not found."), []]
        code, out, err, _ = run_cli(["-c", "@nosuchchannel"], replies)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])
        self.assertIn("the handle was not found", err)

    def test_a_run_that_did_not_succeed_exits_3_but_keeps_its_rows(self):
        replies = [run_object("RUNNING"), run_object("TIMED-OUT"), [SAMPLE_ROW]]
        code, out, err, _ = run_cli(["-k", "home barista"], replies)
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out), [SAMPLE_ROW])
        self.assertIn("TIMED-OUT", err)

    def test_api_error_exits_1(self):
        error = http_error(402, {"error": {"type": "not-enough-usage-to-run-paid-actor",
                                           "message": "You do not have enough credit."}})
        code, out, err, _ = run_cli(["-c", "@mkbhd"], [error])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("HTTP 402", err)
        self.assertIn("enough credit", err)
        self.assertNotIn(TOKEN, err)


class LegacyCodePageTests(unittest.TestCase):
    """Rows hold emoji and accented text; a cp1252 stdout must not crash or write non-UTF-8 bytes."""

    ROW = dict(SAMPLE_ROW, name="Café – Crème ☕🚀")

    def test_json_rows_reach_a_legacy_stdout_as_utf8(self):
        raw, legacy = legacy_stdout()
        code, _, err, _ = run_cli(["-c", "@examplechannel"], [run_object("SUCCEEDED"), [self.ROW]], out=legacy)
        legacy.flush()
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw.getvalue().decode("utf-8")), [self.ROW])

    def test_csv_rows_reach_a_legacy_stdout_as_utf8(self):
        raw, legacy = legacy_stdout()
        code, _, err, _ = run_cli(["-c", "@examplechannel", "--format", "csv"],
                                  [run_object("SUCCEEDED"), [self.ROW]], out=legacy)
        legacy.flush()
        self.assertEqual(code, 0, err)
        rows = list(csv.DictReader(io.StringIO(raw.getvalue().decode("utf-8"))))
        self.assertEqual(rows[0]["name"], "Café – Crème ☕🚀")

    def test_dry_run_input_reaches_a_legacy_stdout_as_utf8(self):
        raw, legacy = legacy_stdout()
        code, _, err, _ = run_cli(["-k", "café ☕", "--dry-run"], env={}, out=legacy)
        legacy.flush()
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw.getvalue().decode("utf-8"))["searchKeywords"], ["café ☕"])


class WriteRowsTests(unittest.TestCase):
    def test_csv_columns_follow_first_seen_order(self):
        stream = io.StringIO()
        cli.write_rows([{"a": 1, "b": None}, {"b": True, "c": {"x": 1}}], "csv", stream)
        self.assertEqual(stream.getvalue().splitlines(), ["a,b,c", "1,,", ',true,"{""x"": 1}"'])

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            cli.write_rows([], "xml", io.StringIO())


if __name__ == "__main__":
    unittest.main()
