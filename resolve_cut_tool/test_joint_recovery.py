import base64
import math
import re
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from . import recovery_joint as j,native_grade as n


def seed():
    d=n.drx;xml=Path(__file__).with_name('templates').joinpath('neutral_two_serial.drx').read_text(encoding='utf-8')
    root=d.load(xml);graph=d.fields(d.get(root,1));out=[];done=False
    for f,w,v in graph:
        if f==7 and not done:
            node=d.fields(v);primary=d.primary(node);outer=d.fields(d.get(primary,6));inner=d.fields(d.get(outer,2))
            inner.append((3,2,d.pack([(1,0,d.AUTO_COLOR),(2,2,b'synthetic-test-payload')])))
            primary=d.put(primary,6,2,d.pack(d.put(outer,2,2,d.pack(inner))))
            correctors=d.fields(d.get(node,9));correctors=[row for row in correctors if not(row[0]==1 and d.get(d.fields(row[2]),1)==1)]
            correctors.append((1,2,d.pack(primary)));node=d.put(node,9,2,d.pack(correctors));v=d.pack(node);done=True
        out.append((f,w,v))
    return d.save(xml,d.put(root,1,2,d.pack(out)))


def png(width,height,rgb):
    def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    raw=b''.join(b'\0'+rgb[y*width*3:(y+1)*width*3] for y in range(height))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')


class FakeClip:
    def __init__(self):
        self.enabled={i:True for i in range(1,11)};self.strength=1.;self.curve=0.;self.exports=0
        self.values=dict(Slope='1 1 1',Offset='0 0 0',Power='1 1 1',Saturation='1')
    def GetDuration(self):return 100
    def GetNodeGraph(self):return self
    def ApplyGradeFromDRX(self,path,*_):
        self.strength=j.auto_strength(Path(path).read_text(encoding='utf-8'));self.curve=0.
        self.values.update(Slope='1 1 1',Offset='0 0 0');self.enabled={i:True for i in range(1,11)};return True
    def SetNodeEnabled(self,index,value):self.enabled[index]=value;return True
    def SetCDL(self,values):self.values=values.copy();return True
    def GetCDL(self,index):return self.values.copy()
    def SetLUT(self,index,path):self.curve=int(re.search(r'S(\d+)_',Path(path).name)[1])/100;return True
    def ExportFrame(self,frame,options):
        self.exports+=1;slope=list(map(float,self.values['Slope'].split()));offset=list(map(float,self.values['Offset'].split()));rgb=[]
        for y in range(32):
            for x in range(64):
                v=12+x*3.6;source=(v,v,v)
                auto=tuple(a*1.45-18 for a in source);strength=self.strength if self.enabled[1] else 0.
                color=[a+(b-a)*strength for a,b in zip(source,auto)]
                if self.enabled[2]:color=[a*slope[c]+255*offset[c] for c,a in enumerate(color)]
                if self.enabled[3] and self.curve:color=[255*j.tone(a/255,self.curve) for a in color]
                rgb.extend(max(0,min(255,round(a))) for a in color)
        return dict(success=True,data=base64.b64encode(png(64,32,bytes(rgb))).decode())


class JointTests(unittest.TestCase):
    def test_curve_shortlist_can_repair_contrast_but_never_bypass_colour_guards(self):
        rows=[dict(name='safe'+str(i),accepted=True,rejection_reasons=[],score=.9-i*.05,magnitude=0) for i in range(3)]
        rows.extend([dict(name='flat',accepted=False,rejection_reasons=['midtone_contrast'],score=.4,magnitude=0),
                     dict(name='cast',accepted=False,rejection_reasons=['midtone_contrast','neutral_midtones'],score=1.,magnitude=0)])
        selected=j.curve_seeds(rows)
        self.assertEqual(len(selected),3)
        self.assertIn('flat',[row['name'] for row in selected])
        self.assertNotIn('cast',[row['name'] for row in selected])

    def test_ten_nodes_preserve_auto_payload_and_native_key_strength(self):
        xml=j.compose(seed());d=n.drx;nodes=d.nodes(d.load(xml))
        self.assertEqual(len(nodes),10)
        self.assertEqual([d.get(node,6).decode() for node in nodes],list(j.LABELS))
        self.assertEqual(sorted(d.serial_connections(xml)),[(i,i+1) for i in range(1,10)])
        for amount in (0.,.5,.75,1.):
            changed=j.with_auto_strength(xml,amount);self.assertAlmostEqual(j.auto_strength(changed),amount)
            self.assertEqual(d.auto_data(d.nodes(d.load(changed))[0]),b'synthetic-test-payload')
    def test_curve_is_monotone_symmetric_soft_at_both_ends(self):
        for amount in (.35,.65):
            values=[j.tone(-.5+i/1000*2,amount) for i in range(1001)]
            self.assertTrue(all(0<=v<=1 for v in values));self.assertEqual(values,sorted(values))
            for x in (0,.1,.3,.5,.8,1):self.assertAlmostEqual(j.tone(x,amount)+j.tone(1-x,amount),1)
            self.assertGreater((j.tone(.501,amount)-j.tone(.499,amount))/.002,1)
            self.assertLess((j.tone(.001,amount)-j.tone(0,amount))/.001,1)
    def test_lut_files_are_idempotent_and_existing_content_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            paths=j.install_curves(temp);self.assertEqual(paths,j.install_curves(temp))
            self.assertTrue(all('LUT_1D_INPUT_RANGE -0.5 1.5' in p.read_text() for p in paths.values()))
            path=next(iter(paths.values()));path.write_text('keep')
            with self.assertRaises(ValueError):j.install_curves(temp)
            self.assertEqual(path.read_text(),'keep')
    def test_joint_optimizer_cache_bounds_and_final_five_samples(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);paths=j.install_curves(root/'lut');clip=FakeClip()
            with patch.object(j,'install_curves',return_value=paths),patch.object(n.skin,'detect_faces',side_effect=lambda pngs:[[] for _ in pngs]) as detector:
                result,skin,audit=j.optimize(clip,j.compose(seed()),root/'work',n,1)
            self.assertIn(result['auto_strength'],j.STRENGTHS);self.assertLessEqual(clip.exports,85)
            self.assertEqual(clip.exports,result['performance']['frame_exports'])
            self.assertGreater(result['performance']['cache_hits'],0);self.assertEqual(len(audit['sample_frames']),5)
            self.assertFalse(audit['quality_limited_channels']);self.assertFalse(result['final_color_balance']['failures'])
            self.assertEqual(detector.call_count,1);self.assertEqual(len(detector.call_args.args[0]),3)
