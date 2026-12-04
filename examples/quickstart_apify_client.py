import os
from datetime import timedelta
from apify_client import ApifyClient  # pip install apify-client

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/creator-leads-scraper").call(
    run_input={"platforms": ["youtube"], "channels": ["@LinusTechTips"], "maxCreators": 1},
    run_timeout=timedelta(seconds=300))
for row in client.dataset(run.default_dataset_id).list_items().items:
    print(row["handle"], row["email"], row["email_status"], row["followers"])
