# Third-party software and data

NEWSINTEL uses only free, open-source software and free public data. This page lists them
with their licences. The Windows build bundles the libraries below; their licence files are
included in the build folder by PyInstaller where the packages ship them.

## Software bundled in the Windows build

| Package | Licence | Use |
| --- | --- | --- |
| Python | PSF License | Runtime |
| PySide6 / Shiboken6 (Qt for Python) | LGPL-3.0 (also GPL) | Desktop interface |
| Qt (shipped inside PySide6) | LGPL-3.0 | Desktop interface |
| pyqtgraph | MIT | Charts |
| NumPy | BSD-3-Clause (and compatible permissive licences) | Numerics |
| pandas | BSD-3-Clause | Data handling |
| scikit-learn | BSD-3-Clause | Machine-learning model |
| SciPy | BSD-3-Clause | Dependency of scikit-learn |
| joblib, threadpoolctl | BSD-3-Clause | Dependencies of scikit-learn |
| httpx, httpcore, idna, python-dateutil | BSD-3-Clause | HTTPS downloads, dates |
| h11, anyio, platformdirs | MIT | HTTP, async I/O, user folders |
| certifi | MPL-2.0 | Root certificates for HTTPS |
| tzdata | Apache-2.0 | Time zones on Windows |

**Qt / PySide6 (LGPL-3.0).** The Windows build is a one-folder build: the Qt and PySide6
libraries are separate DLL and .pyd files that you may replace with your own compatible
build. Their source code is available from the Qt Project
(<https://download.qt.io/official_releases/QtForPython/>).

## Build tools (not distributed as part of the application)

| Tool | Licence |
| --- | --- |
| PyInstaller | GPL-2.0 with a bootloader exception that allows distributing the built application under any licence |
| pytest | MIT |
| Ruff | MIT |

## Data

Data is downloaded by your copy of NEWSINTEL from each provider and stored only on your
computer. The repository and releases contain no market or economic data. Terms by source
are summarised in [DATA_SOURCES.md](DATA_SOURCES.md):

- US government sources (BLS, BEA, US Treasury, Federal Reserve) publish public-domain data.
- FRED/ALFRED: free with an API key; some series are copyrighted by their original owners
  and are for personal use.
- Dukascopy historical prices and the Forex Factory weekly export: used for personal, local
  use only and never redistributed.
