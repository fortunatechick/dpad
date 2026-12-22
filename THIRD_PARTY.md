# Third-party software

DPAD is MIT licensed. It does not contain these packages: setup downloads them from [PyPI](https://pypi.org) into the
`.venv` folder, unmodified, and each keeps its own licence (the full text is inside its folder there). Exact versions
and checksums are in `requirements.lock.txt`. Python itself is installed separately (PSF licence).

## Used when DPAD runs
| Package | Licence |
| --- | --- |
| annotated-doc, annotated-types, anyio, fastapi, pydantic, pydantic_core, typing-inspection | MIT |
| click, httpcore, httpx, idna, qrcode, starlette, uvicorn, websockets, colorama, psutil | BSD (2 or 3 clause) |
| h11, comtypes, pycaw, screen_brightness_control, six, ifaddr, WMI | MIT |
| winrt-runtime and the winrt-Windows.* packages | MIT |
| opentelemetry-api (required by FastAPI; DPAD sends no telemetry) | Apache-2.0 |
| pillow | MIT-CMU |
| pywin32 | PSF |
| pypiwin32 (an empty package that only pulls in pywin32) | none stated |
| typing_extensions | PSF-2.0 |
| certifi | MPL-2.0 |
| pystray | LGPL-3.0 |
| zeroconf | LGPL-2.1-or-later |

pystray and zeroconf are LGPL: DPAD only imports them, and you can replace them with your own version in `.venv`.
certifi's MPL covers its own files only. None of this changes DPAD's MIT licence.

## Used only by developers
| Package | Licence |
| --- | --- |
| iniconfig, pluggy, pytest | MIT |
| pytest-asyncio | Apache-2.0 |
| packaging | Apache-2.0 or BSD-2-Clause |
| Pygments | BSD-2-Clause |

The Node packages in `tools/package.json` only build `web/legacy`; people who use DPAD never download them. The built
files there include small helper functions from [Babel](https://babeljs.io) (MIT); see `web/legacy/LICENSES.txt`.
