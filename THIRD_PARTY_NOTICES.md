# Third-party components in Windows portable builds

Resolve Cut invokes FFmpeg and ffprobe as separate command-line processes.
The Windows portable builds contain these unmodified third-party components:

| Component | License / notices | Upstream |
|---|---|---|
| FFmpeg / ffprobe 9.0.2, Gyan essentials build | GPLv3; `third_party/FFmpeg-GPL-3.0.txt`; full build configuration in `FFmpeg-build.txt` and `*.build.txt` | https://www.gyan.dev/ffmpeg/builds/ |
| Python | PSF and bundled notices in `Python-LICENSE.txt` | https://www.python.org/ |
| Pillow 12.3.0 and bundled imaging libraries | HPND and bundled notices; `Pillow-LICENSE.txt` | https://python-pillow.github.io/ |
| NumPy and its bundled libraries | `NumPy-LICENSE.txt` | https://numpy.org/ |
| cryptography 51.0.1 | Dual Apache-2.0 / BSD; `cryptography-LICENSES.txt` | https://cryptography.io/ |
| OpenSSL 4.1.1 bundled in the cryptography wheel | Apache-2.0; `OpenSSL-crypto-LICENSE.txt` | https://github.com/openssl/openssl/tree/openssl-4.1.1 |
| CFFI 2.1.1 | MIT and bundled notices; `cffi-LICENSES.txt` | https://cffi.readthedocs.io/ |
| pycparser 3.12 | BSD; `pycparser-LICENSES.txt` | https://github.com/eliben/pycparser |
| Tcl / Tk | `Tcl-license.terms`, `Tk-license.terms` | https://www.tcl.tk/ |
| zstd | BSD; `zstd-LICENSE.txt` | https://github.com/facebook/zstd |
| PyInstaller bootloader | GPL with the bootloader distribution exception; `PyInstaller-COPYING.txt` | https://pyinstaller.org/ |

FFmpeg binary archive (unmodified upstream):
https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.0.2-essentials_build.zip

The upstream build identifies FFmpeg source commit `946fcce07b`:
https://github.com/FFmpeg/FFmpeg/commit/946fcce07b

The same Resolve Cut GitHub Release provides `FFmpeg-946fcce07b-source.tar.gz`.
The configuration and external library list are included in `third_party/FFmpeg-build.txt`.
Upstream library links and build information are available at https://www.gyan.dev/ffmpeg/builds/#libraries .

The CLI ZIP includes this notice and the full license texts. The single GUI EXE
embeds them under `THIRD_PARTY_NOTICES.md` and `third_party` in its PyInstaller
archive (unpacked to a temporary directory when run). The same texts are also
available in the tagged source repository. These third-party licenses remain
applicable independently of Resolve Cut.

Blackmagic DaVinci Resolve, its license, SDK binaries, projects, and user media
are not included. Resolve must be installed separately by the user.

The optional native comparison player (mpv) is NOT included in Resolve Cut's source or EXE/ZIP assets.
On the first explicit comparison/installation request, `comparison-player install` downloads the pinned
Windows build directly from the upstream distributor listed at https://mpv.io/installation/ .
Pinned build: https://github.com/shinchiro/mpv-winbuild-cmake/releases/tag/20261111 .
Upstream source/build recipes and mpv's license are recorded in the local cache's UPSTREAM.json.
The comparison-specific GLSL/Lua scripts shipped with Resolve Cut do not contain the player or upscaler engines.

The first-use player installer also downloads the official standalone 7zr.exe 26.06 directly from
https://github.com/ip7z/7zip/releases/tag/26.06 . The executable is size/SHA-256 verified before use,
runs only to extract the pinned player files, and is removed with the temporary installation directory.
It is not redistributed in Resolve Cut assets. Source: https://github.com/ip7z/7zip/tree/26.06 ;
license: https://www.7-zip.org/license.txt (7-Zip license, including applicable LGPL/BSD notices).


## User-supplied default timeline look

The default timeline graph was extracted from the supplied `Teal_Orange_1.39.1.T.drx`; clip grades and personal previews/gallery paths are excluded. The supplied `5_Teal and Orange LUTs_Orange Tint.cube` is bundled at the user's explicit request. These look assets are separate from the tool's source code. Blackmagic's built-in Film-to-Video LUT is referenced by relative path and is not redistributed.
