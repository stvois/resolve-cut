import unittest
from pathlib import Path
from . import drx_native as d


class NativeLayoutTests(unittest.TestCase):
    def test_hue_write_only_changes_node_two_and_preserves_native_auto_and_layout(self):
        xml=Path(__file__).with_name('fixtures').joinpath('native_cleanup_nine.drx').read_text(encoding='utf-8')
        changed=d.with_node_hue(xml,2,52.5)
        original=d.nodes(d.load(xml));actual=d.nodes(d.load(changed))
        for index,(before,after) in enumerate(zip(original,actual)):
            if index!=1:self.assertEqual(before,after)
        self.assertAlmostEqual(d.hue_ui(actual[1]),52.5,places=5)
        self.assertEqual(d.layout_info(xml),d.layout_info(changed))
        self.assertEqual(d.serial_connections(xml),d.serial_connections(changed))
        self.assertEqual(d.auto_data(original[0]),d.auto_data(actual[0]))
        self.assertAlmostEqual(d.hue_ui(d.nodes(d.load(d.with_node_hue(changed,2,50)))[1]),50.)

    def test_native_capture_uses_signed_coordinates(self):
        xml=Path(__file__).with_name('fixtures').joinpath('native_cleanup_nine.drx').read_text(encoding='utf-8')
        layout=d.layout_info(xml)
        self.assertEqual(layout['positions'],[(1,-456,52),(2,-285,52),(3,-116,52),
            (4,55,52),(5,225,52),(6,396,52),(7,-392,352),(8,-31,352),(9,332,352)])
        self.assertEqual(layout['positions'],d.cleanup_positions())
        self.assertEqual((layout['input_node'],layout['output_node']),(1,9))
        self.assertEqual(sorted(d.serial_connections(xml)),[(i,i+1) for i in range(1,9)])

    def test_relayout_preserves_native_correctors(self):
        xml=Path(__file__).with_name('fixtures').joinpath('native_cleanup_nine.drx').read_text(encoding='utf-8')
        root=d.load(xml)
        original=d.nodes(root)
        graph=[f for f in d.fields(d.get(root,1)) if f[0]!=7]
        graph += [(7,2,d.pack(d.put(d.put(n,4,0,290+495*i),5,0,428))) for i,n in enumerate(original)]
        scattered=d.save(xml,d.put(root,1,2,d.pack(graph)))
        self.assertNotEqual(d.layout_info(scattered)['positions'],d.cleanup_positions())
        fixed=d.relayout_workflow(scattered)
        self.assertEqual(d.layout_info(fixed)['positions'],d.cleanup_positions())
        self.assertEqual([d.get(n,9) for n in d.nodes(d.load(fixed))],[d.get(n,9) for n in original])


if __name__=='__main__':
    unittest.main()
