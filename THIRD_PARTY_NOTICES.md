# Third-party notices

AutoHijdra's own source code and documentation are licensed under the Apache
License, Version 2.0 (see `LICENSE` and `NOTICE`). AutoHijdra is research
software, not a medical device.

This file lists the third-party software that AutoHijdra uses, and the
third-party model, atlas and datasets that it can work with but never
distributes. It is a summary for convenience, not legal advice. The full
audit, with dates and sources, is `docs/THIRD_PARTY_ASSETS.md` in the source
repository (https://github.com/abachu2005/AutoHijdra).

## 1. Software redistributed in the desktop installers

A source checkout or a wheel contains none of the software below; `pip`
downloads it from the Python package index. The desktop installers (macOS,
Windows, Linux) are PyInstaller one-directory bundles that do contain it. In
an installer, the licence text of each component is in the `licenses` folder
inside the application directory, one sub-folder per component, copied from
the component's own distribution at build time.

| Component | Licence | Project |
| --- | --- | --- |
| Qt for Python: PySide6-Essentials, shiboken6, and the Qt libraries inside them | LGPL-3.0-only (also offered under GPL-2.0-only, GPL-3.0-only and commercial terms) | https://doc.qt.io/qtforpython-6/ |
| pyqtgraph | MIT | https://www.pyqtgraph.org |
| NumPy | BSD-3-Clause, with 0BSD, MIT, Zlib and CC0-1.0 components | https://numpy.org |
| SciPy | BSD-3-Clause, with bundled components under their own permissive terms | https://scipy.org |
| SimpleITK (includes ITK) | Apache-2.0 | https://simpleitk.org |
| nibabel | MIT | https://nipy.org/nibabel/ |
| pydicom | MIT | https://pydicom.github.io |
| pydantic, pydantic-core, annotated-types, typing-inspection | MIT | https://docs.pydantic.dev |
| typing-extensions | PSF-2.0 | https://github.com/python/typing_extensions |
| Typer, annotated-doc | MIT | https://typer.tiangolo.com |
| Rich, markdown-it-py, mdurl | MIT | https://github.com/Textualize/rich |
| Pygments | BSD-2-Clause | https://pygments.org |
| shellingham | ISC | https://github.com/sarugaku/shellingham |
| colorama (Windows only) | BSD-3-Clause | https://github.com/tartley/colorama |
| packaging | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| Python runtime and standard library | PSF-2.0 | https://www.python.org |
| PyInstaller bootloader | GPL-2.0-or-later with an exception that permits distributing the bundled application under any licence | https://pyinstaller.org |
| PyInstaller and contributed runtime hooks | Apache-2.0 (separate from build-time hook licensing) | https://github.com/pyinstaller/pyinstaller, https://github.com/pyinstaller/pyinstaller-hooks-contrib |
| OpenSSL, when native libssl/libcrypto libraries are bundled | Apache-2.0 for 3.x; older versions have different terms | https://openssl-library.org |

The exact selected components, versions, native-library filenames and runtime
hooks are recorded in `licenses/BUNDLED_COMPONENTS.json`, generated after
PyInstaller's analysis on each OS. It records public source URLs, bundle-relative
paths and SHA-256 digests of the included licence texts, not build-machine paths.
Missing optional packages do not require attribution. Native libraries without
an identified wheel owner remain explicit review gaps rather than guessed
licence assignments. Wheel licence texts retain their vendored-library notices.
`licenses/SOURCES.md` documents licence-text provenance.

Python has a dedicated `licenses/Python/LICENSE.txt` copied from the build
interpreter, including its historical licence agreements. The complete Python
text in typing-extensions is not used as a substitute for runtime attribution.
OpenSSL 3.x, when selected, has a dedicated licence and version/source notice.
PyInstaller's installed `COPYING.txt` preserves the bootloader exception; it
does not impose a distribution restriction on AutoHijdra. Selected runtime
hooks have their separate Apache-2.0 text and attribution.

### Qt for Python (LGPL-3.0)

The desktop application uses Qt for Python (PySide6) and the Qt libraries
under the GNU Lesser General Public License, version 3.

- The texts of the LGPL-3.0 and of the GPL-3.0, which the LGPL-3.0
  supplements, are shipped with the installers as
  `licenses/Qt-PySide6/LGPL-3.0.txt` and `licenses/Qt-PySide6/GPL-3.0.txt`,
  and are in the source repository under `packaging/licenses/`.
- Qt and PySide6 are included unmodified, as separate shared libraries in the
  `PySide6` and `shiboken6` folders of the application directory. You may
  replace them with your own compatible builds of the same libraries.
- Source code for Qt and for Qt for Python is available from the Qt Project:
  https://download.qt.io/archive/qt/ and
  https://code.qt.io/cgit/pyside/pyside-setup.git/. The generated
  `licenses/Qt-PySide6/NOTICE.txt` and component inventory identify the actual
  Qt runtime version independently of the PySide6 distribution version and
  provide matching versioned source archives/tags. PySide6 `.dist-info`
  metadata need not exist in the frozen application.
- AutoHijdra's own code remains under the Apache License 2.0.

The command line, pipeline, review and export code do not use Qt.

## 2. Third-party assets that are never distributed with AutoHijdra

These are not Apache-2.0 and are not in the repository, the wheel, the
release archives or the installers. A researcher obtains them from the
original source and accepts that source's terms. The commands that download
them refuse to run without an explicit licence acknowledgement.

| Asset | Licence | Source |
| --- | --- | --- |
| Segmentation model weights (Charité CLAIM aneurysmal SAH multiclass nnU-Net models) | CC BY-NC 4.0: noncommercial use only | https://zenodo.org/records/12579491 |
| Model plans and dataset description files | repository of the model authors; used only together with the weights above | https://github.com/claim-berlin/aSAH-multiclass-segmentation |
| High-resolution CT template, and the anatomy atlas AutoHijdra derives from it on the researcher's machine | CC BY-NC-SA 4.0: noncommercial use only, share-alike | https://github.com/muschellij2/high_res_ct_template |
| nnU-Net v2 and PyTorch (needed only for CT-only segmentation; installed separately or through the `nnunet` extra) | Apache-2.0; BSD-3-Clause with bundled components | https://github.com/MIC-DKFZ/nnUNet, https://pytorch.org |
| Public evaluation datasets (BHSD, Seg-CQ500 annotations, CQ500 images, Río Hortega) | each under its own terms, several of them noncommercial; see `docs/THIRD_PARTY_ASSETS.md` | listed there |

Because the model weights and the atlas are licensed for noncommercial use
only, any result produced with them is subject to those terms even though
AutoHijdra's code is Apache-2.0.
