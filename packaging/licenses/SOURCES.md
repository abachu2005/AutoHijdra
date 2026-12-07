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
  retrieved 2026-12-06. Historical reference only: installer collection downloads
  the exact selected OpenSSL release's licence instead of using this snapshot.
  SHA-256: `7d5450cb2d142651b8afa315b5f238efc805dad827d91ba367d8516bc9d49e7a`.
  OpenSSL 1.x uses different terms and must not use this file.
- `Python-3.11.15-ACKNOWLEDGEMENTS.rst`: CPython 3.11.15 upstream
  https://raw.githubusercontent.com/python/cpython/v3.11.15/Doc/license.rst,
  retrieved 2026-12-06. Preserved verbatim, including incorporated-software
  copyright notices, licence conditions and disclaimers. This supplements,
  rather than replaces, the actual interpreter's own `LICENSE.txt`. Historical
  reference only; installers do not collect this fixed-version snapshot.
  SHA-256: `2b734ec5975b21b29ae8b9756a00fc3dfe701abe51687cec4c98a21c51005bca`.

Build-specific sources:

- `Python/LICENSE.txt` is copied from the build interpreter's standard library
  or installation root. It includes the complete PSF, BeOpen, CNRI and CWI
  licence history; it is not borrowed from typing-extensions. The corresponding
  CPython source tag is recorded in the inventory. If absent locally, it is
  downloaded from that exact tag's `LICENSE`. `Python/ACKNOWLEDGEMENTS.rst` is
  downloaded verbatim from the same tag's `Doc/license.rst` (for example
  `v3.12.16`), never substituted with 3.11 acknowledgements.
- `OpenSSL/LICENSE.txt` comes from the interpreter's exact OpenSSL source tag,
  queried through `ssl.OPENSSL_VERSION`. OpenSSL 1.x uses its historical
  `OpenSSL_X_Y_Z` tag and `LICENSE`, not the Apache-2.0 text.
- `pyinstaller/COPYING.txt` is copied from the installed PyInstaller distribution.
  Its bootloader/loader exception permits distribution of the combined program
  without restrictions arising from those files. Runtime hooks have separate
  Apache-2.0 terms; the application Apache-2.0 text is also included for them.
  Reference inspected: https://github.com/pyinstaller/pyinstaller/blob/v6.19.0/COPYING.txt.
  Installed version, selected hooks and versioned source are recorded at build time.
- `Qt-PySide6/NOTICE.txt` records independently queried Qt and PySide6 versions,
  versioned Qt module archives and the matching PySide source tag. This does not
  claim that PySide6 `.dist-info` metadata is present in the executable.
- `Qt-PySide6/third-party/` preserves the matching Qt source repositories'
  `src/**/qt_attribution.json` and every referenced `LicenseFile` (or repository
  REUSE `LICENSES` text). Repository trees and texts come from exact Qt tags
  such as `v6.12.1`, not a moving branch. The selected native Qt library names
  determine source repositories; unknown modules fail collection. All source
  attribution entries in these repositories are conservatively included,
  including optional implementations: these supplemental records do not claim
  that disabled optional code is actually bundled. Build-only CMake and test
  trees are not used as runtime inventory. Embedded versions, copyright notices,
  original metadata, download/source links and licence digests are preserved.
  This does not change Qt's dynamically replaceable LGPL distribution or imply
  that third-party embedded code is covered by Qt's LGPL umbrella.

Wheel licence files often cover vendored native libraries too (for example
NumPy/SciPy's BLAS and Fortran runtimes). Those full files are preserved, not
replaced with a generic package licence. Native binaries without wheel ownership
must be identified: standard-library extension paths belong to the actual
interpreter; queryable native libraries report their own versions; Debian/Ubuntu
libraries use installed package copyright files (including referenced
`/usr/share/common-licenses` texts) and source-package versions; supported Homebrew
libraries use their Cellar version and upstream licence. CPython Windows libffi
uses that exact CPython tag's dependency pin. Windows `_bz2`, `_lzma` and
`_ctypes` extensions also get the exact pinned bzip2, XZ and libffi notices even
when these dependencies are statically linked and absent from the native TOC.
Microsoft runtime DLLs inside the
CPython installation carry its exact `PC/crtlicense.txt` redistribution conditions,
not an OS exception. Arbitrary DLLs with the same basename do not qualify.

The only OS-component exception currently recognized is an actual macOS
`/System/Library/` or `/usr/lib/` source path. The generated exception notice
identifies the OS and legal source, and does not waive LGPL replacement rights.
An unknown native file, inaccessible notice, incomplete Qt tree, or conflicting
licence destination fails collection; the diagnostic inventory remains available.
The verifier also rejects unresolved review gaps, unowned native files, missing
or altered attribution, mismatched Python notice sources, and native payloads
added after Analysis. An inventory entry alone is not sufficient attribution.

Build-time text downloads use HTTPS and an explicit host allowlist, 15-second
request timeouts, 2 MiB text / 8 MiB repository-tree response limits, 512 unique
responses, 32 MiB total and a 10-minute acquisition budget. No source archives
are downloaded or extracted. Downloaded notices record their public source URL
and SHA-256 in the installer inventory. Network failure blocks the build rather
than publishing an installer with unresolved required notices. Runtime use
requires no attribution network access.
