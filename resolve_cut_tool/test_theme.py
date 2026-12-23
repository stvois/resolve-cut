import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from . import gui_theme,session


class ThemeTests(unittest.TestCase):
    def test_default_dark_and_native_preference_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,RESOLVE_CUT_CONFIG=str(Path(folder)/'settings.json')):
            self.assertEqual(gui_theme.preference(),'dark')
            config={'schema':1,'libraries':[{'root':'fixture'}],'other':{'keep':True}}
            session.save(config);gui_theme.remember('light')
            self.assertEqual(gui_theme.preference(),'light');self.assertEqual(session.load(),{**config,'gui_theme':'light'})
            gui_theme.remember('dark');self.assertEqual(gui_theme.preference(),'dark')
            with self.assertRaises(ValueError):gui_theme.remember('automatic')

    def test_native_palette_styles_without_creating_tk_or_changing_widgets(self):
        root=Mock();style=Mock();log=Mock()
        for mode in ('dark','light'):
            gui_theme.apply(root,style,mode,log)
            root.configure.assert_called_with(background=gui_theme.PALETTES[mode]['bg'])
            style.theme_use.assert_called_with('clam')
            self.assertEqual(log.configure.call_args.kwargs['foreground'],gui_theme.PALETTES[mode]['text'])

    def test_both_web_surfaces_load_early_theme_and_accessible_switch(self):
        assets=Path(__file__).with_name('web_assets')
        for file in ('index.html','share.html'):
            text=(assets/file).read_text(encoding='utf-8')
            self.assertLess(text.index('/theme.js'),text.index('/app.css'))
            self.assertIn('id="theme-toggle"',text);self.assertIn('role="switch"',text)
            self.assertIn('aria-checked="false"',text)

