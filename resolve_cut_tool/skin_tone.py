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


def introduced_clipping(before, after):
    return sum(8<=a<=247 and (b<=1 or b>=254) for first,last in zip(before,after) for a,b in zip(first,last))


def fit_hue(evaluate, baseline, max_shift=MAX_UI_SHIFT):
    """Bounded secant fitting of the native Hue control using rendered feedback.

    evaluate(UI) returns a skin measurement or None. Invalid and worse outcomes
    are never accepted; the caller restores the best (or original) full grade.
    """
    best_ui=50.;best=baseline;attempts=[]
    if abs(best['error_degrees'])<=TOLERANCE_DEGREES:
        return best_ui,best,attempts
    previous_ui=50.;previous=baseline;candidate=51.;invalid=[];visited=set()
    for _ in range(12):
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
