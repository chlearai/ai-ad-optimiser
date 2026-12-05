import ast
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs


class WebcityOAuthTests(unittest.TestCase):
    def setUp(self):
        tree=ast.parse(Path('backend/services/oauth.py').read_text())
        funcs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('get_meta_auth_url','build_meta_credentials')]
        self.account=SimpleNamespace(name='Mantri Webcity')
        self.ns={'os':os,'json':json,'Dict':dict,'Any':object,'Optional':__import__('typing').Optional,
                 'urllib':__import__('urllib.parse'),'_get_account':lambda _:self.account,
                 '_account_oauth':lambda _: {'meta_app_id':'app','redirect_base_url':'https://example.test'},
                 '_require':lambda cfg,key:cfg[key], '_redirect_base':lambda cfg:cfg['redirect_base_url'],
                 'build_state':lambda *args,**kw:'signed-state',
                 'extend_meta_token':lambda token,account_id:'extended-'+token,
                 'encrypt':lambda value:'encrypted:'+value}
        exec(compile(ast.Module(body=funcs,type_ignores=[]),'oauth-test','exec'),self.ns)

    def test_webcity_oauth_token_is_saved_when_global_token_exists(self):
        with patch.dict(os.environ,{'META_SYSTEM_USER_TOKEN':'unchanged-global'}):
            result=self.ns['build_meta_credentials']({'access_token':'fresh-account-token'},20)
            self.assertIsNotNone(result)
            self.assertEqual(json.loads(result.removeprefix('encrypted:'))['access_token'],'extended-fresh-account-token')
            self.assertEqual(os.environ['META_SYSTEM_USER_TOKEN'],'unchanged-global')

    def test_other_clients_keep_existing_system_token_behavior(self):
        self.account.name='Other client'
        with patch.dict(os.environ,{'META_SYSTEM_USER_TOKEN':'global'}):
            self.assertIsNone(self.ns['build_meta_credentials']({'access_token':'fresh'},4))
        self.assertIsNone(self.ns['build_meta_credentials']({},20))

    def test_webcity_requests_reporting_only(self):
        url=self.ns['get_meta_auth_url'](20)
        params=parse_qs(urlsplit(url).query)
        self.assertEqual(params['scope'],['ads_read'])
        self.assertEqual(params['redirect_uri'],['https://example.test/api/oauth/meta/callback'])
        self.account.name='Other client'
        self.assertEqual(parse_qs(urlsplit(self.ns['get_meta_auth_url'](4)).query)['scope'],['ads_read,ads_management'])
