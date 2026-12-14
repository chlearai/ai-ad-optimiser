import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from backend.services import oauth


class DsuMetaOAuthTests(TestCase):
    def test_dsu_requests_only_reporting_access(self):
        config = {"meta_app_id": "fake", "redirect_base_url": "https://reports.example"}
        with (
            patch.object(oauth, "_get_account", return_value=SimpleNamespace(name="DSU")),
            patch.object(oauth, "_account_oauth", return_value=config),
            patch.object(oauth, "build_state", return_value="signed"),
        ):
            query = parse_qs(urlsplit(oauth.get_meta_auth_url(1)).query)
        self.assertEqual(query["scope"], ["ads_read"])

    def test_dsu_oauth_can_store_a_token_when_shared_token_is_configured(self):
        with (
            patch.dict(os.environ, {"META_SYSTEM_USER_TOKEN": "shared"}),
            patch.object(oauth, "_get_account", return_value=SimpleNamespace(name="DSU")),
            patch.object(oauth, "extend_meta_token", return_value="extended"),
            patch.object(oauth, "encrypt", return_value="encrypted"),
        ):
            credentials = oauth.build_meta_credentials({"access_token": "short"}, 1, from_oauth=True)
            self.assertEqual(credentials, "encrypted")
            self.assertIsNone(oauth.build_meta_credentials({"access_token": "short"}, 1))
