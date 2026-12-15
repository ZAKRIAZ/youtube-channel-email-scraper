# n8n workflow: new YouTube creator leads with emails to Google Sheets, every week

A ready-to-import [n8n](https://n8n.io) workflow that runs [Creator Leads Scraper](https://apify.com/flash_scraper/creator-leads-scraper) on a schedule and keeps the results in a Google Sheet.

**Import:** in n8n, open *Workflows → Import from File* and pick [`creator_leads_to_google_sheets.json`](creator_leads_to_google_sheets.json), or copy the file's contents and paste them onto the canvas.

## Quick overview
Every Monday, this workflow runs the Creator Leads Scraper Actor on Apify to find YouTube creators in your niche who publish an email. It adds the creators it has not delivered before to a Google Sheet, with one row per channel.

## How it works
1. A Schedule Trigger starts the workflow every Monday at 08:00. The Set search settings node supplies your keywords, lead cap and subscriber range.
2. An HTTP Request node runs the Creator Leads Scraper Actor through Apify's run-sync-get-dataset-items endpoint and waits for its rows. The Actor searches YouTube for your keywords. It then looks for a published email in each channel's About text and on its linked website. Creators with no email, or with an address graded undeliverable by its DNS check, are dropped before billing. With onlyNewCreators on, the Actor skips creators this search has already delivered.
3. A Set node maps each creator to 11 columns: name, channel, subscribers, email, email_status, website, country, lead_score (0-100), lead_grade, found_by (the keyword that found the channel) and delivered_on.
4. The Google Sheets node appends new channels to the Leads tab and updates rows whose channel is already there. Columns you added yourself are left untouched.
5. A quiet week returns no rows, so nothing is written. If the Apify call fails, the workflow stops with Apify's error message and the steps to recover.

## Setup
1. Create a free Apify account. Under Settings > API & Integrations, create a personal API token and copy it. Apify shows it only once.
2. In n8n, create a Header Auth credential with Name `Authorization` and Value `Bearer <your token>`. Select it in the "Find new creators on Apify" node.
3. In your spreadsheet, add a tab named Leads and type the 11 column names listed above into row 1. Then open the "Add or update leads in Google Sheets" node, connect your Google account and pick the spreadsheet. Picking a spreadsheet clears the node's tab and column settings, so set Sheet to Leads again, Mapping Column Mode to Map Automatically, and Column to match on to channel.
4. In "Set search settings", fill in searchKeywords (comma-separated), maxCreators (1-300, the most creators billed per run), and minFollowers and maxFollowers (the subscriber range; 0 means no limit).
5. Click Execute workflow once. This is a real Apify run: it is billed, and the search remembers the creators it delivers. Check the rows in the sheet, then publish the workflow so the schedule runs.

## Requirements
- An Apify account (the free plan works) and a personal API token.
- A Google account with a Google Sheets spreadsheet.
- Creator Leads Scraper uses pay-per-event pricing: $0.003 per creator delivered on the Apify free plan, less on paid plans. This is the pricing read on 2026-11-29; the Actor's Store page is authoritative. With maxCreators 20, a run bills at most 20 creators. A run that delivers nothing bills no leads.

## Customization
- Change the day or time in the Schedule Trigger.
- Add keywords for more creators. Each keyword finds about 30 channels, and later runs bring only channels this search has not delivered yet.
- Narrow the audience with minFollowers and maxFollowers. On YouTube these filter on the subscriber count, which YouTube rounds.
- To enrich channels you already have, add `"channels": ["@handle", ...]` to the JSON body of the Apify node. Set maxCreators to at least the number of channels; found_by stays empty for them.

## Additional info
- Limits:
  - Emails come only from what creators publish. YouTube's "View email address" button is not read.
  - The Actor can also find emails in recent video descriptions, but that step needs a longer run than this 4-minute sync call, so it does not run here.
  - email_status comes from DNS checks (mail server, syntax, role address and disposable domain). No mailbox is probed.
  - Changing the keywords or subscriber limits starts a new search memory. That memory can bill creators already in your sheet again, but the sheet still keeps one row per channel.
  - A creator the search has not delivered or found again for 90 days is forgotten.
  - If a run delivers creators but the sheet write fails, they stay billed and remembered. Export them from that run's dataset in Apify Console.
- The run is capped at 4 minutes (timeout=240) to stay inside the 5-minute limit of Apify's sync endpoint.
- Built and import-tested on n8n 2.4.8 (self-hosted).
- YouTube and Google Sheets are trademarks of Google LLC. This template and the Actor are not affiliated with, endorsed by, or sponsored by Google LLC.
- The Creator Leads Scraper Actor is built and maintained by the author of this template.
