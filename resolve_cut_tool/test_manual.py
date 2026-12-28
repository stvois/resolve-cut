import unittest
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from . import test_webapp as web_tests
from . import manual_document


ASSETS=Path(__file__).with_name('web_assets')


class Parser(HTMLParser):
    def __init__(self):super().__init__();self.ids=[];self.links=[];self.assets=[]
    def handle_starttag(self,tag,values):
        a=dict(values)
        if a.get('id'):self.ids.append(a['id'])
        if tag=='a':self.links.append(a.get('href',''))
        if tag in ('script','link'):self.assets.append(a.get('src',a.get('href','')))


class ManualTests(unittest.TestCase):
    def test_contents_anchors_and_offline_assets_are_complete(self):
        html=(ASSETS/'manual.html').read_text(encoding='utf-8');p=Parser();p.feed(html)
        self.assertEqual(len(p.ids),len(set(p.ids)))
        for link in p.links:self.assertTrue(link.startswith('#'));self.assertIn(link[1:],p.ids)
        self.assertEqual(set(p.assets),{'manual.css','manual.js'})
        for name in p.assets:self.assertTrue((ASSETS/name).is_file())
        self.assertIn('폴더 구조',html);self.assertIn('S96_1_2D_2K.mov',html);self.assertIn('.resolve-cut-team',html)

    def test_gui_manual_launch_is_user_handler_only_and_uses_local_file(self):
        from .gui import App
        with patch('resolve_cut_tool.manual_document.local_copy',return_value=ASSETS/'manual.html'),patch('resolve_cut_tool.gui.webbrowser.open',return_value=True) as opened:
            App.open_manual(object())
        self.assertEqual(opened.call_args.args[0],(ASSETS/'manual.html').resolve().as_uri())

    def test_standalone_contains_style_search_and_no_external_assets(self):
        data=manual_document.render();html=data.decode('utf-8');p=Parser();p.feed(html)
        self.assertEqual(p.assets,['']);self.assertIn('data-standalone="true"',html)
        self.assertIn('<style>',html);self.assertIn('function filterManual',html)
        self.assertIn('function saveManualFile',html);self.assertNotIn('src="manual.js"',html)
        self.assertIn('폴더 구조',html);self.assertEqual(manual_document.render(),data)

    def test_gui_cache_is_a_complete_standalone_file_and_reuses_verified_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path=manual_document.local_copy(directory);self.assertEqual(path.read_bytes(),manual_document.render())
            before=path.stat().st_mtime_ns;self.assertEqual(manual_document.local_copy(directory),path);self.assertEqual(path.stat().st_mtime_ns,before)
            path.write_bytes(b'incomplete');self.assertEqual(manual_document.local_copy(directory).read_bytes(),manual_document.render())


class ManualHTTP(unittest.TestCase):
    def setUp(self):
        self.f=web_tests.HttpTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def test_manual_routes_are_static_local_and_do_not_require_owner_token(self):
        for route,name in [('/manual','manual.html'),('/manual.html','manual.html'),('/manual.css','manual.css'),('/manual.js','manual.js')]:
            status,body,headers=self.f.request(route,auth=False)
            self.assertEqual(status,200);self.assertEqual(body,(ASSETS/name).read_bytes())
            self.assertIn("script-src 'self'",headers['Content-Security-Policy'])
            self.assertNotIn(self.f.app.token.encode(),body)
            self.assertEqual(self.f.request(route,auth=False,headers={'Host':'foreign.invalid'})[0],403)
        self.assertEqual(self.f.request('/api/projects',auth=False)[0],403)

    def test_manual_entry_is_visible_without_registering_a_project(self):
        status,body,_=self.f.request('/',auth=False)
        self.assertEqual(status,200);self.assertIn(b'href="/manual"',body)
        self.assertEqual(self.f.app.store.projects(),[])

    def test_download_is_an_attachment_without_user_data_and_preserves_api_protection(self):
        status,body,headers=self.f.request('/manual-download',auth=False)
        self.assertEqual(status,200);self.assertEqual(body,manual_document.render())
        self.assertTrue(headers['Content-Disposition'].startswith('attachment;'))
        from urllib.parse import quote
        self.assertIn("filename*=UTF-8''"+quote(manual_document.DOWNLOAD_NAME),headers['Content-Disposition'])
        self.assertEqual(int(headers['Content-Length']),len(body));self.assertIn('text/html',headers['Content-Type'])
        self.assertNotIn(self.f.app.token.encode(),body);self.assertEqual(self.f.app.store.projects(),[])
        self.assertEqual(self.f.request('/manual-download',auth=False,headers={'Host':'foreign.invalid'})[0],403)
        self.assertEqual(self.f.request('/api/projects',auth=False)[0],403)
