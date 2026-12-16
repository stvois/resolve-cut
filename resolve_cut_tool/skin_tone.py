"""Face-guided vectorscope measurements; standard library and Windows FaceDetector.

No identity recognition, external service, downloaded model, or GUI automation.
Angles use Rec.709 Cb horizontally and Cr vertically, with the traditional
in-phase skin reference at 123 degrees. Hue fitting uses actual Resolve renders.
"""
import base64
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile

TARGET_DEGREES = 123.0
TOLERANCE_DEGREES = 1.0
MAX_UI_SHIFT = 10.0

FACE_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
trap { [Console]::Error.WriteLine($_.Exception.ToString()); exit 1 }
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$faceType = [Windows.Media.FaceAnalysis.FaceDetector,Windows.Media.FaceAnalysis,ContentType=WindowsRuntime]
$fileType = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$streamType = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$detectedType = [Windows.Media.FaceAnalysis.DetectedFace,Windows.Media.FaceAnalysis,ContentType=WindowsRuntime]
$listType = [System.Collections.Generic.IList``1].MakeGenericType($detectedType)
$async = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await($operation, $resultType) {
    $task = $async.MakeGenericMethod($resultType).Invoke($null, @($operation))
    if (-not $task.Wait(20000)) { throw 'FaceDetector operation timed out' }
    return ,$task.Result
}
if (-not $faceType::IsSupported) { throw 'Windows FaceDetector unavailable' }
$detector = Await ($faceType::CreateAsync()) $faceType
$results = @()
$paths = Get-Content -LiteralPath __MANIFEST__ -Raw | ConvertFrom-Json
foreach ($path in $paths) {
    $stream = $null; $bitmap = $null
    try {
        $file = Await ($fileType::GetFileFromPathAsync($path)) $fileType
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) $streamType
        $decoder = Await ($decoderType::CreateAsync($stream)) $decoderType
        $decoded = Await ($decoder.GetSoftwareBitmapAsync()) $bitmapType
        try { $bitmap = $bitmapType::Convert($decoded, [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8) }
        finally { $decoded.Dispose() }
        $faces = Await ($detector.DetectFacesAsync($bitmap)) $listType
        $boxes = @()
        foreach ($face in $faces) {
            $b = $face.FaceBox
            $boxes += ,@(([double]$b.X/$bitmap.PixelWidth), ([double]$b.Y/$bitmap.PixelHeight),
                         ([double]$b.Width/$bitmap.PixelWidth), ([double]$b.Height/$bitmap.PixelHeight))
        }
        $results += ,$boxes
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
}
ConvertTo-Json -InputObject $results -Depth 6 -Compress
'''


def detect_faces(pngs):
    with tempfile.TemporaryDirectory(prefix='resolve-cut-faces-') as temp:
        folder=Path(temp);paths=[]
        for index,png in enumerate(pngs):
            path=folder/f'{index}.png';path.write_bytes(png);paths.append(str(path))
        manifest=folder/'frames.json';manifest.write_text(json.dumps(paths),encoding='utf-8')
        quoted="'"+str(manifest).replace("'","''")+"'"
        code=FACE_SCRIPT.replace('__MANIFEST__',quoted)
        encoded=base64.b64encode(code.encode('utf-16-le')).decode('ascii')
        system_root=os.environ.get('SystemRoot')
        if not system_root:raise RuntimeError('Windows 시스템 경로를 확인할 수 없습니다.')
        powershell=Path(system_root)/'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            process=subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                capture_output=True,timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Windows 얼굴 검출 시간 초과') from exc
        if process.returncode:
            raise RuntimeError('Windows 얼굴 검출을 사용할 수 없습니다. '+process.stderr.decode('utf-8','replace')[-1800:])
        boxes=json.loads(process.stdout.decode('utf-8-sig'))
        if len(boxes)!=len(pngs):raise RuntimeError('얼굴 표본 개수 불일치')
        return boxes


def dimensions(png):
    return struct.unpack('>II',png[16:24])


def angle_delta(target, value):
    return (target-value+180)%360-180


def chroma(rgb):
    r,g,b=rgb
    return (-.114572*r-.385428*g+.5*b, .5*r-.454153*g-.045847*b)


def skin_indices(rgb, width, height, boxes):
    """Restrict color candidates to inner face ellipses; exclude dark/white/gray."""
    indices=set()
    for x,y,w,h in boxes:
        if min(w*width,h*height)<12:continue
        cx,cy=(x+w*.5)*width,(y+h*.55)*height
        rx,ry=w*width*.32,h*height*.36
        for py in range(max(0,int(cy-ry)),min(height,int(cy+ry)+1)):
            for px in range(max(0,int(cx-rx)),min(width,int(cx+rx)+1)):
                if ((px-cx)/rx)**2+((py-cy)/ry)**2>1:continue
                offset=(py*width+px)*3
                color=rgb[offset:offset+3]
                if len(color)!=3:raise ValueError('피부 표본 크기 불일치')
                low,high=min(color),max(color)
                cb,cr=chroma(color);radius=math.hypot(cb,cr)
                angle=math.degrees(math.atan2(cr,cb))
                if (low>8 and high<247 and 8<=radius<=90 and
                        .07<=(high-low)/max(high,1)<=.85 and
                        abs(angle_delta(TARGET_DEGREES,angle))<=35):
                    indices.add(offset)
    return sorted(indices)


def measure(images, masks):
    angles=[];counts=[]
    for image,mask in zip(images,masks):
        if len(mask)<40:continue
        vectors=[chroma(image[index:index+3]) for index in mask]
        # Unit vectors give skin pixels equal influence regardless of saturation.
        vectors=[(x/math.hypot(x,y),y/math.hypot(x,y)) for x,y in vectors if math.hypot(x,y)>=5]
        if len(vectors)<40:continue
        x=sum(v[0] for v in vectors)/len(vectors);y=sum(v[1] for v in vectors)/len(vectors)
        if math.hypot(x,y)<.96:return None
        angles.append(math.degrees(math.atan2(y,x)));counts.append(len(vectors))
    if len(angles)<2:return None
    x=sum(math.cos(math.radians(a)) for a in angles);y=sum(math.sin(math.radians(a)) for a in angles)
    angle=math.degrees(math.atan2(y,x))
    if any(abs(angle_delta(angle,a))>10 for a in angles):return None
    return dict(angle_degrees=angle,error_degrees=angle_delta(TARGET_DEGREES,angle),
                sample_angles_degrees=angles,skin_pixels=counts)


def body_skin_candidates(rgb, width, height, profile=False):
    """Color/region evidence, NOT anatomical recognition of a hand or person.

    Sample a 2-pixel grid and reject tiny, frame-filling, flat and conflicting
    warm regions. Keep original pixel offsets fixed during the Hue fit.
    """
    if len(rgb) != width*height*3:
        raise ValueError('몸 피부 표본 크기 불일치')
    points={}
    for y in range(0,height,2):
        for x in range(0,width,2):
            offset=(y*width+x)*3;r,g,b=rgb[offset:offset+3]
            lo,hi=min(r,g,b),max(r,g,b)
            cb,cr=chroma((r,g,b));radius=math.hypot(cb,cr)
            angle=math.degrees(math.atan2(cr,cb))
            luma=.2126*r+.7152*g+.0722*b
            if (lo>12 and hi<244 and (70 if profile else 40)<luma<225 and (5 if profile else 8)<radius<70 and
                    (.06 if profile else .1)<(hi-lo)/max(hi,1)<.65 and
                    r>=g*(.9 if profile else .95) and b<r*(1.03 if profile else .98) and
                    abs(angle_delta(TARGET_DEGREES,angle))<=(45 if profile else 32)):
                points[(x,y)]=(offset,angle,luma)
    regions=[]
    while points:
        start=next(iter(points));stack=[start];region=[];xs=[];ys=[]
        while stack:
            xy=stack.pop();item=points.pop(xy,None)
            if item is None:continue
            region.append(item);x,y=xy;xs.append(x);ys.append(y)
            stack.extend(((x-2,y),(x+2,y),(x,y-2),(x,y+2)))
        if not 16<=len(region)<=width*height*.045:continue
        if min(max(xs)-min(xs),max(ys)-min(ys))<4:continue
        values=sorted(v[2] for v in region)
        flat=values[int(len(values)*.9)]-values[int(len(values)*.1)]<6
        if flat:
            if not profile:continue
            # Animation often uses flat skin fills. Require a bounded contour,
            # rather than treating a flat warm frame/rectangle as a face.
            fill=len(region)*4/((max(xs)-min(xs)+2)*(max(ys)-min(ys)+2))
            if not .15<=fill<=.9:continue
            if min(xs)==0 or min(ys)==0 or max(xs)>=width-2 or max(ys)>=height-2:continue
        if profile:
            # Antialiased edges and mixed lighting must not reject an otherwise
            # coherent interior. Keep a dominant chroma cluster, not edge colors.
            centers=range(80,171,4)
            center=max(centers,key=lambda c:sum(abs(angle_delta(c,v[1]))<=10 for v in region))
            interior=[v for v in region if abs(angle_delta(center,v[1]))<=10]
            if len(interior)<max(16,len(region)*.6):continue
            region=interior
        angles=[v[1] for v in region];angle=sum(angles)/len(angles)
        if max(angles)-min(angles)>22:continue
        regions.append(dict(indices=[v[0] for v in region],angle=angle,pixels=len(region),flat=flat,
                            box=[min(xs)/width,min(ys)/height,(max(xs)-min(xs)+2)/width,(max(ys)-min(ys)+2)/height]))
    if not regions:return [],dict(regions=0,reason='no_coherent_skin_color_region')
    dominant=max(regions,key=lambda r:r['pixels'])['angle']
    selected=[r for r in regions if abs(angle_delta(dominant,r['angle']))<=8]
    rejected=sum(r['pixels'] for r in regions if r not in selected)
    accepted=sum(r['pixels'] for r in selected)
    if rejected>accepted*.3:
        return [],dict(regions=len(regions),reason='competing_skin_color_regions')
    indices=set()
    for region in selected:
        for i in region['indices']:
            x=(i//3)%width;y=i//3//width
            for py in range(y,min(y+2,height)):
                for px in range(x,min(x+2,width)):
                    j=(py*width+px)*3
                    if max(abs(rgb[j+k]-rgb[i+k]) for k in range(3))<=12:indices.add(j)
    return sorted(indices),dict(
        regions=len(selected),sampled_pixels=accepted,reason='color_region_candidate',
        boxes=[r['box'] for r in selected],flat_regions=sum(r['flat'] for r in selected))


def body_skin_masks(images, sizes, profile=False):
    """Require independent consistent evidence in >=3 and >=60% of samples."""
    candidates=[body_skin_candidates(rgb,*size,profile=profile) for rgb,size in zip(images,sizes)]
    masks=[v[0] for v in candidates]
    valid=sum(len(mask)>=40 for mask in masks)
    evidence=dict(method='profile_skin_color_fallback' if profile else 'body_skin_color_fallback',anatomical_detection=False,
                  valid_frames=valid,required_frames=max(3,math.ceil(len(images)*.6)),
                  frames=[v[1] for v in candidates])
    measured=measure(images,masks) if valid>=evidence['required_frames'] else None
    if measured and any(abs(angle_delta(measured['angle_degrees'],a))>6
                        for a in measured['sample_angles_degrees']):measured=None
    evidence['accepted']=measured is not None
    return masks,measured,evidence


def introduced_clipping(before, after):
    return sum(8<=a<=247 and (b<=1 or b>=254) for first,last in zip(before,after) for a,b in zip(first,last))


def profile_skin_masks(images, sizes):
    """Last-resort interior-color evidence for small/profile/painted skin.

    This does not locate anatomical faces. Existing successful measurements
    always take priority, and the caller retains a candidate review warning.
    """
    return body_skin_masks(images,sizes,profile=True)


def fit_hue(evaluate, baseline, max_shift=MAX_UI_SHIFT,max_iterations=12):
    """Bounded secant fitting of the native Hue control using rendered feedback.

    evaluate(UI) returns a skin measurement or None. Invalid and worse outcomes
    are never accepted; the caller restores the best (or original) full grade.
    """
    best_ui=50.;best=baseline;attempts=[]
    if abs(best['error_degrees'])<=TOLERANCE_DEGREES:
        return best_ui,best,attempts
    previous_ui=50.;previous=baseline;candidate=51.;invalid=[];visited=set()
    for _ in range(max_iterations):
        key=round(candidate,5)
        if key in visited:break
        visited.add(key)
        observed=evaluate(candidate);attempts.append(dict(hue_ui=candidate,measurement=observed))
        if observed is None:
            invalid.append(candidate)
            # An invalid positive probe says nothing about the other direction.
            # Probe it once before narrowing the invalid/safe interval.
            if len(attempts)==1:
                candidate=50-min(1.,max_shift)
            else:
                candidate=(candidate+best_ui)/2
            if abs(candidate-best_ui)<.02:break
            continue
        if abs(observed['error_degrees'])<abs(best['error_degrees']):best_ui,best=candidate,observed
        if abs(best['error_degrees'])<=TOLERANCE_DEGREES:break
        distance=candidate-previous_ui
        if abs(distance)<1e-6:break
        derivative=angle_delta(observed['angle_degrees'],previous['angle_degrees'])/distance
        if abs(derivative)<.1:break
        next_ui=max(50-max_shift,min(50+max_shift,candidate+observed['error_degrees']/derivative))
        blocking=[value for value in invalid if min(best_ui,next_ui)<=value<=max(best_ui,next_ui)]
        if blocking:next_ui=(best_ui+min(blocking,key=lambda v:abs(v-best_ui)))/2
        if abs(next_ui-candidate)<.02:break
        previous_ui,previous=candidate,observed;candidate=next_ui
    return best_ui,best,attempts
