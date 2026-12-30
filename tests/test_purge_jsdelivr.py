import json
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError

from scripts import purge_jsdelivr as cdn


PATH = "/gh/example/repo@main/dat/geoip.dat"
GET = call(cdn.CDN_ORIGIN + PATH)
PURGE = call(cdn.PURGE_ORIGIN + PATH)
THROTTLED = json.dumps({"paths": {PATH: {"throttled": True}}}).encode()
OK = json.dumps({"status": "finished", "paths": {PATH: {"providers": {"a": True}}}}).encode()


@patch.object(cdn.time, "sleep")
@patch.object(cdn, "download")
class RefreshTests(unittest.TestCase):
    def test_missing_file_can_appear_after_purge(self, download, sleep):
        missing = HTTPError("url", 404, "missing", {}, None)
        download.side_effect = [missing, OK, missing, b"current"]
        cdn.refresh(PATH, b"current")
        self.assertEqual(download.call_args_list, [GET, PURGE, GET, GET])

    def test_other_purge_errors_are_not_rate_limits(self, download, sleep):
        download.side_effect = [b"old", HTTPError("url", 403, "denied", {}, None)]
        with self.assertRaises(HTTPError):
            cdn.refresh(PATH, b"current")
        sleep.assert_not_called()

    def test_current_file_needs_no_purge(self, download, sleep):
        download.return_value = b"current"
        cdn.refresh(PATH, b"current")
        self.assertEqual(download.call_args_list, [GET])
        sleep.assert_not_called()

    def test_delayed_update_needs_only_one_purge(self, download, sleep):
        download.side_effect = [b"old", OK, b"old", b"current"]
        cdn.refresh(PATH, b"current")
        self.assertEqual(download.call_args_list, [GET, PURGE, GET, GET])
        sleep.assert_called()

    def test_limit_still_allows_verification(self, download, sleep):
        for limit in (THROTTLED, HTTPError("url", 429, "limited", {}, None)):
            with self.subTest(limit=limit):
                download.reset_mock()
                download.side_effect = [b"old", limit, b"old", b"current"]
                cdn.refresh(PATH, b"current")
                self.assertEqual(download.call_args_list, [GET, PURGE, GET, GET])

    def test_stale_file_after_limit_fails(self, download, sleep):
        download.side_effect = lambda url: THROTTLED if url.startswith(cdn.PURGE_ORIGIN) else b"old"
        with self.assertRaisesRegex(RuntimeError, "still differs"):
            cdn.refresh(PATH, b"current")
        self.assertEqual(download.call_args_list.count(PURGE), 1)
        sleep.assert_called()
