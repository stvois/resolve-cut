"""Process-local Python selection for Blackmagic's native scripting loader."""
import contextlib
import os
from pathlib import Path
import sys
import threading

_lock=threading.RLock()


@contextlib.contextmanager
def python_home():
    """Prevent registry-selected Python conflicts; restore before any child launch."""
    if sys.platform!='win32':
        yield
        return
    home=str(Path(getattr(sys,'_MEIPASS',sys.base_prefix)).resolve())
    with _lock:
        previous={key:os.environ.get(key) for key in ('PYTHONHOME','PYTHON3HOME')}
        try:
            for key in previous:os.environ[key]=home
            yield
        finally:
            for key,value in previous.items():
                if value is None:os.environ.pop(key,None)
                else:os.environ[key]=value


def connect():
    with python_home():
        import DaVinciResolveScript
        return DaVinciResolveScript.scriptapp('Resolve')
