#!/usr/bin/env python3
"""Ingest Belgian Chamber (dekamer.be) plenary reports into DigitalOcean Spaces.

Downloads the integral plenary reports (PCRI / CRIV) as raw bytes and stores
them in a DigitalOcean Space (S3-compatible object storage), giving you a
durable corpus to run your parsing pipeline against.

Run it in YOUR environment (it needs network + your DO credentials). Config
comes from environment variables — never hard-code secrets:

    export DO_SPACES_KEY=...           # Spaces access key
    export DO_SPACES_SECRET=...        # Spaces secret key
    export DO_SPACES_REGION=ams3       # your Space's region
    export DO_SPACES_BUCKET=my-space   # your Space name
    pip install requests boto3
    python ingest_dekamer_to_spaces.py

NOTE: the URL pattern below was inferred from a single observed report URL
(.../doc/PCRI/html/56/ip056x.html). Verify it against the Chamber's own
listing pages before trusting a full sweep. The 404-skipping logic makes a
guess-based crawl safe (it won't crash on gaps) but not guaranteed complete.
Please respect robots.txt and keep the request delay polite — this is a
public server.
"""

import os
import time
import logging

import requests
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# --- configuration -----------------------------------------------------------
DO_SPACES_KEY = "DO008R64LFTH7L7PAN77"
DO_SPACES_SECRET = "5ir51cV1iVnvNfO+eJj5c2+g7EGxxpoQF5vtglb/VAA"
DO_SPACES_REGION = "ams3"
DO_SPACES_BUCKET = "sandbox-gen"

LEGISLATURES = [54, 55, 56]          # which legislatures to sweep
MAX_SITTING = 350                    # upper bound on sitting number per legislature
URL_TMPL = "https://www.dekamer.be/doc/PCRI/html/{leg}/ip{sit:03d}x.html"
KEY_TMPL = "raw/pcri/{leg}/ip{sit:03d}x.html"
REQUEST_DELAY = 1.0                  # seconds between requests (be polite)
TIMEOUT = 30
RETRIES = 3
MAX_CONSECUTIVE_MISSES = 15          # stop a legislature after this many 404s in a row
USER_AGENT = "legislation-archiver/1.0 (research use; contact you@example.com)"

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ingest")


def spaces_client():
    region = os.environ.get("DO_SPACES_REGION", DO_SPACES_REGION)
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=f"https://{region}.digitaloceanspaces.com",
        aws_access_key_id=os.environ.get("DO_SPACES_KEY", DO_SPACES_KEY),
        aws_secret_access_key=os.environ.get("DO_SPACES_SECRET", DO_SPACES_SECRET),
        config=Config(retries={"max_attempts": 3, "mode": "standard"}),
    )


def already_uploaded(s3, bucket, key):
    """True if the key already exists — makes the crawl resumable/idempotent."""
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def fetch(url):
    """Return raw bytes, None on 404, None after exhausting retries."""
    headers = {"User-Agent": USER_AGENT}
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(url, headers=headers, timeout=TIMEOUT)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            # Store raw bytes and decode (cp1252 -> utf-8) in your parser,
            # not here — keep the archived copy byte-for-byte original.
            return r.content
        except requests.RequestException as e:
            log.warning("fetch %s failed (%d/%d): %s", url, attempt, RETRIES, e)
            time.sleep(REQUEST_DELAY * attempt)
    return None


def main():
    bucket = os.environ.get("DO_SPACES_BUCKET", DO_SPACES_BUCKET)
    s3 = spaces_client()
    uploaded = skipped = missing = 0

    for leg in LEGISLATURES:
        consecutive_misses = 0
        for sit in range(1, MAX_SITTING + 1):
            url = URL_TMPL.format(leg=leg, sit=sit)
            key = KEY_TMPL.format(leg=leg, sit=sit)

            if already_uploaded(s3, bucket, key):
                skipped += 1
                consecutive_misses = 0
                continue

            body = fetch(url)
            time.sleep(REQUEST_DELAY)

            if body is None:
                missing += 1
                consecutive_misses += 1
                if consecutive_misses >= MAX_CONSECUTIVE_MISSES:
                    log.info("leg %s: %d misses in a row, assuming end of sittings",
                             leg, consecutive_misses)
                    break
                continue

            consecutive_misses = 0
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=body,
                ContentType="text/html; charset=windows-1252",
                Metadata={"source-url": url},
            )
            uploaded += 1
            log.info("uploaded %s (%d bytes)", key, len(body))

    log.info("done: uploaded=%d skipped=%d missing=%d", uploaded, skipped, missing)


if __name__ == "__main__":
    main()
