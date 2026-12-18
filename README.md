# YouTube Channel Email Scraper

**Find a YouTuber's email address from their channel @handle, URL or a niche keyword.** A YouTube email scraper and YouTube channel email finder for creator outreach: each channel comes back as one row with the email the creator published (in the About text, a recent video description or on their linked website, MX-checked), plus subscribers, website, social links and a 0-100 lead score.

**How it works, plainly:** this repository is a small Python client and command line for the [YouTube Email Scraper: Creator & Channel Email Finder + TikTok](https://apify.com/flash_scraper/creator-leads-scraper) actor on Apify. It is published by Flash Scrape, the developer of that actor. Nothing is scraped on your machine: the client starts the actor on **your own Apify account** with **your own Apify API token** (the `APIFY_TOKEN` environment variable), waits for the run and downloads the rows. **Apify bills the run to your Apify account** at the actor's per-row price: from **$3.00 per 1,000 YouTube channels on the Apify Free plan** ([pricing](https://apify.com/flash_scraper/creator-leads-scraper/pricing)).

![Real run: YouTube creators with business emails and email checks](assets/demo.gif)

## Quick start (Python)

1. Create an Apify account, then create an API token in [Console > Settings > API & Integrations](https://console.apify.com/settings/integrations) ("Create a new token"; Apify shows its value only once).
2. `export APIFY_TOKEN=<your token>`
3. `pip install apify-client` (version 3 or later; its current release needs Python 3.11+)

```python
import os
from datetime import timedelta
from apify_client import ApifyClient  # pip install apify-client

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/creator-leads-scraper").call(
    run_input={"platforms": ["youtube"], "channels": ["@LinusTechTips"], "maxCreators": 1},
    run_timeout=timedelta(seconds=300))
for row in client.dataset(run.default_dataset_id).list_items().items:
    print(row["handle"], row["email"], row["email_status"], row["followers"])
```

For the row our test run of this lookup returned on 2026-12-04, the `print` line outputs:

```text
LinusTechTips partnerships@linusmediagroup.com deliverable 16900000
```

The same script is in [examples/quickstart_apify_client.py](examples/quickstart_apify_client.py).

## Command line (this repo, no dependencies)

The client in this repo uses only the Python standard library (Python 3.9 or newer). Clone or download the repository, then run from its folder:

```bash
export APIFY_TOKEN=<your token>

# one channel
python -m youtube_email_scraper --channel @LinusTechTips --max-creators 1

# discover channels by keyword, keep only the ones with an email, save a CSV
python -m youtube_email_scraper -k "vegan meal prep" -n 30 --only-with-email --format csv -o leads.csv

# a list of channels, only the email columns
python -m youtube_email_scraper --channels-file examples/channels.txt -n 3 --view email_ready

# see the exact actor input without calling Apify (no token needed, no cost)
python -m youtube_email_scraper --channel @mkbhd --dry-run

python -m youtube_email_scraper --help
```

Rows go to stdout (or `-o FILE`) as `json`, `jsonl` or `csv`; the run link, status and status message go to stderr. Exit codes: `0` the run succeeded (also when it delivered zero rows: the status message says why), `1` Apify API error, `2` bad arguments or no token, `3` the run ended `FAILED`, `ABORTED` or `TIMED-OUT` (the rows it delivered before that are still written).

The default run timeout is 600 seconds (`--timeout`). Use 300 seconds or more: the actor keeps up to 90 seconds of the run timeout in reserve for its final push, so a very short timeout leaves little time to fetch channels. Raise it for big keyword runs (`--timeout 0` uses the actor's own default, 3600 seconds).

As a library:

```python
from youtube_email_scraper import CreatorLeadsClient, build_input

client = CreatorLeadsClient()  # reads APIFY_TOKEN
result = client.run(build_input(["@LinusTechTips"], max_creators=1), timeout_secs=300)
print(result.status, result.status_message, result.console_url)
for row in result.with_email:
    print(row["handle"], row["email"], row["email_source"], row["email_status"])
```

`find_channel_emails(["@LinusTechTips"], max_creators=1)` does the same in one call and raises `RunFailedError` (with the delivered rows in `.result.items`) when the run does not succeed.

## curl (one HTTP call)

```bash
curl -X POST "https://api.apify.com/v2/acts/flash_scraper~creator-leads-scraper/run-sync-get-dataset-items?timeout=300" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"platforms": ["youtube"], "channels": ["@LinusTechTips"], "maxCreators": 1}'
```

The answer is a JSON array of rows. This endpoint waits at most 300 seconds for the run to finish and answers `408 Request Timeout` if it has not ([Apify API docs](https://docs.apify.com/api/v2/act-run-sync-get-dataset-items-post)), so use it for small lookups and the Python client for bigger runs.

## Inputs

The client sends the actor input below. `--input FILE` merges any other field of the actor's [input schema](https://apify.com/flash_scraper/creator-leads-scraper/input-schema) (for example `emailDomains`, `minScore` or `webhookUrl`).

| Actor field | CLI option | What it does |
|---|---|---|
| `channels` | `--channel`, `--channels-file` | YouTube channels: `@handles`, channel URLs, `UC…` channel ids, or video, Shorts and `youtu.be` links (read as the channel that uploaded them). Up to 300. A handle that does not exist is reported in the status message and not billed. |
| `searchKeywords` | `--keyword` | YouTube search keywords, up to 50. Each keyword finds about 30 channels; `matched_keyword` says which keyword found a row. |
| `maxCreators` | `--max-creators` | Channels to deliver and pay for, 1-300, default 10. The run stops at this number and never looks up the rest of a longer list. |
| `maxResults` | `--per-keyword` | Channels per keyword on the first search, 1-40, default 20. |
| `onlyWithEmail` | `--only-with-email` | Deliver (and bill) only channels with an email. With keywords, the run keeps discovering in up to 3 extra waves until `maxCreators` such rows are delivered or every channel found was tried. |
| `onlyVerifiedEmail` | `--only-verified-email` | Keep only channels whose email graded `deliverable`, `risky` or `unknown`; rows with no email or an `undeliverable` one are dropped before billing. |
| `minFollowers`, `maxFollowers` | `--min-subscribers`, `--max-subscribers` | Subscriber band. YouTube rounds subscriber counts. `0` = no limit. |
| `activeWithinDays` | `--active-within-days` | Drop channels whose latest dated upload is older than this many days (approximate; channels that show no dated uploads are kept). |
| `onlyNewCreators` | `--only-new` | For scheduled runs: skip channels that an earlier `onlyNewCreators` run of the same search (same channels or keywords and subscriber bounds) already delivered, so they are not billed again. A channel the watch has not seen for 90 days is forgotten. |
| `enrichEmails` | on by default, `--no-website-crawl` turns it off | Visit the website each channel links to for emails and social links. |
| `platforms` | `--input` | This client sends `["youtube"]`. The actor can also read TikTok and Instagram profiles from handles you supply (it cannot search those platforms by keyword). |

Run options: `--timeout` (seconds, default 600), `--max-charge-usd` (asks Apify to cap what the run may charge), `--view` (`overview`, `email_ready`, `by_platform`, `socials` or `all_columns`: the actor's column views), `--format`, `--output`, `--dry-run`.

## Example output

A real row, unmodified, from our test run of the actor's current code on 2026-12-04 with the input in [examples/input_channel_lookup.json](examples/input_channel_lookup.json). It is trimmed here to 37 of its 54 columns; the full row is in [examples/linustechtips_output.json](examples/linustechtips_output.json). The email is the sponsorship address the channel publishes in its About text.

```json
{
  "platform": "youtube",
  "handle": "LinusTechTips",
  "name": "Linus Tech Tips",
  "profile_url": "https://www.youtube.com/@LinusTechTips",
  "user_id": "UCXuqSBlHAE6Xw-yeJA0Tunw",
  "bio": "Linus Tech Tips is a passionate team of \"professionally curious\" experts in consumer technology and video production who aim to educate and entertain.\n\nSponsorship Inquiries: partnerships@linusmediagroup.com\n",
  "country": "Canada",
  "account_created_at": "2008-11-24",
  "followers": 16900000,
  "followers_estimated": true,
  "posts_count": 8028,
  "total_views": 10074781636,
  "posts_per_week": 6.44,
  "posts_sampled": 12,
  "last_post_at": "2026-12-03",
  "verified": true,
  "email": "partnerships@linusmediagroup.com",
  "email_source": "bio",
  "extra_emails": null,
  "email_status": "deliverable",
  "has_email": true,
  "website": "https://www.lttstore.com/",
  "domain": "lttstore.com",
  "other_links": "https://www.floatplane.com/ltt, https://www.lttlabs.com/",
  "instagram_url": "https://www.instagram.com/linustech/",
  "tiktok_url": "https://www.tiktok.com/@linustech",
  "facebook_url": "https://www.facebook.com/LinusTech/",
  "twitter_url": "https://twitter.com/LinusTech",
  "lead_score": 88,
  "lead_grade": "A",
  "lead_tier": "hot",
  "also_on_platforms": "facebook,instagram,tiktok,twitter",
  "discovered_via": "input",
  "scraped_at": "2026-12-04T16:24:08.842552+00:00",
  "avg_views_per_video": 1254955,
  "matched_keyword": null,
  "has_business_email": true
}
```

How to read it: `email_source: "bio"` means the address came from the About text. `has_business_email: true` means the channel also shows YouTube's "View email address" button; the address behind that button is not read. `followers` is YouTube's rounded subscriber count (`followers_estimated: true`), while `total_views` and `posts_count` are exact. This one-channel lookup is 1 row: $0.003 on the Apify Free plan.

## Where the emails come from

1. **The About text** of the channel.
2. **The channel's latest 15 video descriptions**, read only when the About text has no email, after the website crawl and only in the time the later steps do not need. An address found there is used only when it passes the actor's rules (for example a business label such as "Business inquiries:" before it and two or more descriptions carrying it, or the channel's handle in the address); words such as "sponsored", "music" or "giveaway" before it veto it.
3. **The website the channel links to**: home, `/contact` and `/about`. Linktree-style pages are resolved, and a link shortener is followed to its destination; if that does not resolve to a real site, the row gets no email rather than somebody else's.

The best address is then graded in `email_status` (`deliverable`, `risky`, `undeliverable`, `unknown`, or `missing` when there is none) by DNS checks only: syntax, a mail-server lookup, role addresses such as `info@` (graded `risky`) and a list of about 8,000 disposable domains. No mailbox is probed. Nothing is guessed: no `firstname@domain` pattern is ever built.

## Pricing

You pay per row delivered after your filters. These are the prices on the actor's [pricing tab](https://apify.com/flash_scraper/creator-leads-scraper/pricing), read 2026-12-18 from the public Apify Store API; the tab is authoritative, and the columns are Apify plans.

| What is charged | Free | Starter | Scale | Business |
|---|---|---|---|---|
| Creator lead: one YouTube channel delivered | $3.00 / 1,000 | $2.70 / 1,000 | $2.55 / 1,000 | $2.40 / 1,000 |
| TikTok or Instagram creator lead (only if you add those platforms) | $4.00 / 1,000 | $3.60 / 1,000 | $3.40 / 1,000 | $3.20 / 1,000 |
| AI cold opener (only with `writeOpeners` and your own OpenAI or Anthropic key) | $2.00 / 1,000 | $1.80 / 1,000 | $1.70 / 1,000 | $1.60 / 1,000 |
| Platform usage | Included | Included | Included | Included |

- Apify bills these charges to the Apify account whose token you use.
- The Apify Free plan includes $5 of monthly credit, which covers up to 1,666 YouTube channels at $3.00 per 1,000.
- Not charged: channels removed by your filters, handles that do not exist or were blocked, and a run that delivers zero rows.
- `--max-charge-usd` (or `max_total_charge_usd` in Python) asks Apify to cap what one run may charge.

## Limits

- **Only emails the creator published.** A row gets an email only when the creator put one in the About text, a recent video description or on the linked website. A channel that published none comes back with `email: null` and `email_status: "missing"`.
- **The "View email address" button is not read.** Revealing that address needs a Google sign-in and a reCAPTCHA and has a small daily quota; the actor runs logged-out. `has_business_email` only tells you the button is there.
- **Not every channel has a public email.** On a 238-channel run from 12 keywords (2026-11-23), 144 channels ended with an email: 58 from the About text, 31 from recent video descriptions and 55 from the linked website. A 20-channel `fitness coach` search found 5 emails (2026-10-01). Broad keywords return small channels that publish nothing.
- **`deliverable` is not a mailbox guarantee.** No mailbox is probed, so an address on a catch-all domain, or a deleted mailbox on a domain that still has mail servers, can grade `deliverable`.
- **Subscriber counts are rounded by YouTube** (`followers_estimated: true`). Total views and video counts are exact.
- **No phone numbers, no engagement rate, no audience demographics, no follower lists, no DM sending.** `engagement_rate_pct` is null on every row; YouTube rows carry the lifetime `avg_views_per_video` and an approximate posting cadence instead.
- **Volume comes from more keywords.** Each keyword finds about 30 channels (`maxResults` is capped at 40), and one run delivers at most 300 channels.
- **TikTok and Instagram cannot be searched by keyword** in this actor: they are read only from handles you supply.

## FAQ

### How do I find a YouTuber's email address?

Look the channel up by its @handle: `python -m youtube_email_scraper --channel @handle --max-creators 1`. The actor reads the channel's About text, then the website it links to, and, when the About text has no email, its latest 15 video descriptions (time permitting). The best address lands in `email`, with its source in `email_source` and a DNS grade in `email_status`. If the creator published no address anywhere public, `email` is `null`.

### Can it get the email behind YouTube's "View email address" button?

No. Revealing that address needs a Google sign-in and a reCAPTCHA and has a small daily quota, and the actor runs logged-out. When the button exists, the row says `has_business_email: true`, so you know the channel has an address you can reveal yourself on YouTube.

### How much does a YouTube email scraper run cost?

$3.00 per 1,000 YouTube channels delivered on the Apify Free plan ($0.003 per channel), less on paid Apify plans, with platform usage included. The Free plan's $5 monthly credit covers up to 1,666 YouTube channels. Channels removed by your filters and runs that deliver nothing are not charged.

### Do I need a YouTube API key, a Google login or a proxy?

No. The actor reads public YouTube pages logged-out, with no YouTube Data API key, no cookie and no proxy. You need an Apify account and its API token, because the run happens on Apify and Apify bills it to that account.

### What share of YouTube channels have a public email?

It depends on the niche. In the actor's measurement on 2026-11-23, 144 of 238 channels found by 12 keywords (60.5%) ended with an email. Use `--only-with-email` to receive, and pay for, only the rows that carry an address.

### Is it legal to scrape YouTube channel emails?

The actor collects only public data that anyone can see without logging in. How you use the addresses is the regulated part: use them for legitimate outreach and follow YouTube's terms and anti-spam law such as CAN-SPAM and GDPR when you contact creators. This is not legal advice.

## Other ways to run it

- **n8n (no code, on a schedule):** import the ready-made workflow in [`n8n/`](n8n/): it runs the actor and writes new rows to Google Sheets ([setup](n8n/README.md)).
- **No code:** open the [actor page](https://apify.com/flash_scraper/creator-leads-scraper) and run it in Apify Console, or start from the example task [Find fitness YouTube creators with emails](https://apify.com/flash_scraper/creator-leads-scraper/examples/fitness-youtube-creators-emails).
- **AI agents (Claude, ChatGPT, Cursor):** connect the Apify MCP server at `https://mcp.apify.com?tools=flash_scraper/creator-leads-scraper`.

## Development

```text
youtube_email_scraper/   client.py (Apify REST client) and cli.py (python -m youtube_email_scraper)
tests/                   unit tests; HTTP is mocked, so they need no network and no token
examples/                the real output row, example inputs, the apify-client quick start
```

Run the tests from the repository root with `python -m unittest discover` (Python 3.9 or newer).

## Guides

- [YouTube Email Finder: Find YouTube Channel Emails by Keyword](https://zakriaz.github.io/flash-scrape-blog/find-youtube-tiktok-creator-emails/): how to find YouTube channel emails by keyword, and TikTok or Instagram emails by handle, in one run.
- [Best YouTube Email Scrapers on Apify in 2026, Compared](https://zakriaz.github.io/flash-scrape-blog/best-youtube-email-scrapers-apify-2026/): a dated comparison of YouTube email scrapers on the Apify Store.

## License

[MIT](LICENSE)
