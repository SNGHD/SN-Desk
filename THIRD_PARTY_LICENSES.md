# Third-party software

SN Desk does not bundle any third-party code. `pip install -r requirements.txt` downloads the packages below
from PyPI, each under its own licence. Licences were read from the installed package metadata when this file was
written. Check the package pages for the current terms.

| Package | Licence |
|---|---|
| fastapi | MIT |
| uvicorn | BSD-3-Clause |
| pandas | BSD-3-Clause |
| numpy | BSD-3-Clause (plus permissive licences for bundled parts) |
| scipy | BSD-3-Clause |
| requests | Apache-2.0 |
| yfinance | Apache-2.0 |
| APScheduler | MIT |
| Jinja2 | BSD-3-Clause |
| matplotlib | Matplotlib licence (PSF-based, permissive) |
| xhtml2pdf | Apache-2.0 |
| anthropic | Apache-2.0 |
| websockets | BSD-3-Clause |
| lxml | BSD-3-Clause |
| pypdf | BSD-3-Clause |
| tzdata | Apache-2.0 |
| ipykernel (notebooks) | BSD-3-Clause |
| pytest (tests) | MIT |

Transitive dependencies include `svglib` (LGPL-3.0-or-later, pulled in by xhtml2pdf) and `certifi` (MPL-2.0). Both
are installed as separate packages and not modified or redistributed here.

The web UI uses system fonts. If IBM Plex Mono / IBM Plex Sans Condensed (SIL Open Font License) are installed on
your computer they are used, but they are not included in this repository.
