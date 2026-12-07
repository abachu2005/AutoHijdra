# Licence-text provenance

The collector copies installed distribution licence and notice files without
modifying them. `BUNDLED_COMPONENTS.json` records their SHA-256 digests, versions,
public project URLs, and the bundle-relative files selected by PyInstaller.
It intentionally contains no build-machine paths or editable-install URLs.

- `LGPL-3.0.txt`: Free Software Foundation, GNU LGPL version 3,
  https://www.gnu.org/licenses/lgpl-3.0.txt.
- `GPL-3.0.txt`: Free Software Foundation, GNU GPL version 3,
  https://www.gnu.org/licenses/gpl-3.0.txt.
- `OpenSSL-3-LICENSE.txt`: OpenSSL 3.5.5 upstream `LICENSE.txt`,
  https://raw.githubusercontent.com/openssl/openssl/openssl-3.5.5/LICENSE.txt,
  retrieved 2026-12-06. Apache License 2.0; used for OpenSSL 3.x only.
  SHA-256: `7d5450cb2d142651b8afa315b5f238efc805dad827d91ba367d8516bc9d49e7a`.
  OpenSSL 1.x uses different terms and must not use this file.
- `Python-3.11.15-ACKNOWLEDGEMENTS.rst`: CPython 3.11.15 upstream
  https://raw.githubusercontent.com/python/cpython/v3.11.15/Doc/license.rst,
  retrieved 2026-12-06. Preserved verbatim, including incorporated-software
  copyright notices, licence conditions and disclaimers. This supplements,
  rather than replaces, the actual interpreter's own `LICENSE.txt`. Builds with
  a different Python version explicitly report the comparison as a review gap.
  SHA-256: `2b734ec5975b21b29ae8b9756a00fc3dfe701abe51687cec4c98a21c51005bca`.

Build-specific sources:

- `Python/LICENSE.txt` is copied from the build interpreter's standard library
  or installation root. It includes the complete PSF, BeOpen, CNRI and CWI
  licence history; it is not borrowed from typing-extensions. The corresponding
  CPython source tag is recorded in the inventory.
- `pyinstaller/COPYING.txt` is copied from the installed PyInstaller distribution.
  Its bootloader/loader exception permits distribution of the combined program
  without restrictions arising from those files. Runtime hooks have separate
  Apache-2.0 terms; the application Apache-2.0 text is also included for them.
  Reference inspected: https://github.com/pyinstaller/pyinstaller/blob/v6.19.0/COPYING.txt.
  Installed version, selected hooks and versioned source are recorded at build time.
- `Qt-PySide6/NOTICE.txt` records independently queried Qt and PySide6 versions,
  versioned Qt module archives and the matching PySide source tag. This does not
  claim that PySide6 `.dist-info` metadata is present in the executable.

Wheel licence files often cover vendored native libraries too (for example
NumPy/SciPy's BLAS and Fortran runtimes). Those full files are preserved, not
replaced with a generic package licence. Native binaries without wheel ownership
are reported as review gaps; a Python, Qt or OpenSSL umbrella label is not
evidence that arbitrary system libraries have been attributed.
