import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen


PURGE_ORIGIN = "https://purge.jsdelivr.net"
CDN_ORIGIN = "https://cdn.jsdelivr.net"
DAT_FILES = ("dat/geoip.dat", "dat/geosite.dat")


class PurgeRateLimited(RuntimeError):
    pass


def download(url):
    with urlopen(url, timeout=15) as response:
        return response.read()


def purge(path):
    result = json.loads(download(PURGE_ORIGIN + path))
    if result.get("id") and result.get("status") not in {"finished", "failed"}:
        status_url = f"{PURGE_ORIGIN}/status/{quote(result['id'], safe='')}"
        for _ in range(5):
            time.sleep(2)
            result = json.loads(download(status_url))
            if result.get("status") in {"finished", "failed"}:
                break

    details = result.get("paths", {}).get(path, {})
    providers = details.get("providers", {})
    if details.get("throttled"):
        raise PurgeRateLimited("jsDelivr rate limit reached")
    if result.get("status") != "finished" or not providers or any(
        status is not True for status in providers.values()
    ):
        raise RuntimeError(f"jsDelivr did not confirm purge: {result}")


def matches_cdn(url, expected):
    try:
        return download(url) == expected
    except HTTPError as error:
        if error.code != 404:
            raise
        return False


def refresh(path, expected):
    url = CDN_ORIGIN + path
    if matches_cdn(url, expected):
        return

    try:
        purge(path)
    except (PurgeRateLimited, HTTPError) as error:
        if isinstance(error, HTTPError) and error.code != 429:
            raise
        print(f"::warning::{path}: purge rate limited, verifying CDN contents", flush=True)

    # A previous purge may still be propagating. Retry reads only.
    for delay in (0, 30, 60, 60):
        if delay:
            print(f"{path}: CDN differs, checking again in {delay} seconds", flush=True)
            time.sleep(delay)
        if matches_cdn(url, expected):
            return
    raise RuntimeError("CDN file still differs from GitHub main")


def main():
    repository = os.environ["GITHUB_REPOSITORY"]
    root = Path(__file__).resolve().parents[1]
    failed = False
    for name in DAT_FILES:
        path = f"/gh/{repository}@main/{name}"
        try:
            refresh(path, (root / name).read_bytes())
        except (OSError, RuntimeError, ValueError) as error:
            print(f"{name}: {error}", file=sys.stderr)
            failed = True
        else:
            print(f"{name}: CDN file matches GitHub main")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
