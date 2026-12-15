"""Internal native drop regression check for the app's own test window."""
import ctypes
from ctypes import wintypes as W
import shutil
import struct
import tempfile
import time
from pathlib import Path


def check_drop(app, source):
    bridge = app.file_drop
    assert bridge.enabled, bridge.error
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]; kernel.GlobalAlloc.restype = W.HGLOBAL
    kernel.GlobalLock.argtypes = [W.HGLOBAL]; kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [W.HGLOBAL]
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    user.SendMessageW.restype = ctypes.c_ssize_t
    def send(paths):
        payload = struct.pack('<IiiII', 20, 3, 4, 0, 1) + ('\0'.join(map(str, paths))+'\0\0').encode('utf-16-le')
        handle = kernel.GlobalAlloc(0x42, len(payload)); assert handle
        memory = kernel.GlobalLock(handle); assert memory
        ctypes.memmove(memory, payload, len(payload)); kernel.GlobalUnlock(handle)
        # Ownership transfers to the actual registered window and its DragFinish handler.
        user.SendMessageW(next(iter(bridge.handles)), 0x233, handle, 0)
        end = time.monotonic() + 3
        while not bridge.queue.empty() and time.monotonic() < end:
            app.update(); time.sleep(.01)
        assert bridge.queue.empty(), 'Native drop callback was not delivered'
    with tempfile.TemporaryDirectory(prefix='resolve-drop-') as tmp:
        folder = Path(tmp)
        video = folder / '한글 영상 [01] & test.MOV'
        shutil.copy2(source, video)
        app.bundle = folder / 'old_result'
        app.copy.config(state='normal'); app.apply_button.config(state='normal')
        send([video])
        assert app.source.get() == str(video.resolve())
        assert app.bundle is None and str(app.copy['state']) == 'disabled' and str(app.apply_button['state']) == 'disabled'
        selected = app.source.get()
        send([folder]); assert app.source.get() == selected
        invalid = folder / 'test.txt'; invalid.write_text('not a video')
        send([invalid]); assert app.source.get() == selected
        send([video, video]); assert app.source.get() == selected
        app.busy = True
        send([source]); assert app.source.get() == selected
        app.busy = False
        send([source]); assert app.source.get() == str(Path(source).resolve())
    return dict(native_drop=True, unicode_path=True, invalid_inputs_rejected=True,
                busy_guard=True, old_result_invalidated=True)
