# Licences

MyLaTeX itself is released under the MIT licence (see `LICENSE`, Copyright (c) 2026 Fazley Alahi).
The rest of this file lists the licences of the packages it depends on.

## Direct dependencies

Versions and licences were read from `importlib.metadata` in the project virtual environment
(`License-Expression`, or `License` where no expression is given). Each package's bundled
licence file agreed with its metadata.

| Package | Version | Licence | How it's used |
|---|---|---|---|
| fastapi | 0.162.0 | MIT | HTTP API framework for the local backend |
| uvicorn | 0.54.0 | BSD-3-Clause | ASGI server, bound to 127.0.0.1 only |
| websockets | 17.4 | BSD-3-Clause | WebSocket support for the event socket |
| watchfiles | 1.3.0 | MIT | Detects external changes to project files |
| Send2Trash | 2.1.0 | BSD-3-Clause | Moves deleted project files to the Recycle Bin |
| mcp | 2.3.0 | MIT | MCP SDK for the `mylatex mcp` agent bridge (stdio server) |
| anyio | 4.16.0 | MIT | Async runtime the bridge runs the MCP server on (already installed with starlette) |
| pytest | 9.2.0 | MIT | Test runner (dev only) |
| httpx | 0.28.1 | BSD-3-Clause | HTTP client for tests (dev only) |
| setuptools | >=75 | MIT | Build backend for the wheel (build time only) |
| react | 19.3.1 | MIT | UI library for the interface |
| react-dom | 19.3.1 | MIT | React renderer for the browser |
| zustand | 5.1.0 | MIT | Interface state store |
| lucide-react | 1.70.0 | ISC | Icons |
| @codemirror/state | 6.7.6 | MIT | Editor core |
| @codemirror/view | 6.43.15 | MIT | Editor view |
| @codemirror/commands | 6.11.1 | MIT | Editor commands |
| @codemirror/search | 6.7.2 | MIT | Editor search |
| @codemirror/language | 6.13.1 | MIT | Editor language support |
| @codemirror/legacy-modes | 6.5.5 | MIT | LaTeX syntax mode |
| @codemirror/merge | 6.12.3 | MIT | Diff view |
| @lezer/highlight | 1.2.5 | MIT | Syntax highlighting tags |
| pdfjs-dist | 6.5.438 | Apache-2.0 | PDF preview (worker bundled; includes the text-layer rules of `web/pdf_viewer.css`) |
| @fontsource/ibm-plex-sans | 5.3.0 | OFL-1.1 | Bundled font |
| @fontsource/ibm-plex-mono | 5.3.0 | OFL-1.1 | Bundled font |
| @fontsource/source-sans-3 | 5.3.1 | OFL-1.1 | Bundled font |
| @fontsource/atkinson-hyperlegible-next | 5.3.0 | OFL-1.1 | Bundled font |
| @fontsource/inter | 5.3.0 | OFL-1.1 | Bundled font |
| @fontsource/jetbrains-mono | 5.3.0 | OFL-1.1 | Bundled font |
| @fontsource/source-code-pro | 5.3.1 | OFL-1.1 | Bundled font |
| vite | 8.3.6 | MIT | Frontend build tool (dev only) |
| @vitejs/plugin-react | 6.2.1 | MIT | Vite React plugin (dev only) |
| typescript | 7.0.2 | Apache-2.0 | Type checker (dev only) |
| vitest | 5.1.0 | MIT | Frontend test runner (dev only) |
| jsdom | 29.1.1 | MIT | DOM for frontend tests (dev only) |
| @testing-library/react | 16.3.3 | MIT | Component tests (dev only) |
| @testing-library/jest-dom | 7.0.1 | MIT | Test matchers (dev only) |
| @testing-library/user-event | 14.6.8 | MIT | Simulated user input in tests (dev only) |
| @types/react | 19.3.0 | MIT | Type definitions (dev only) |
| @types/react-dom | 19.3.0 | MIT | Type definitions (dev only) |

## Installed with mcp (transitive, Python)

`mcp==2.3.0` brings these in. The versions are the ones pip resolved on 2026-11-29; only `mcp` is pinned. The user
accepted PSF-2.0 (pywin32) and MIT-0 (cffi) on 2026-11-29.

| Package | Version | Licence | How it's used |
|---|---|---|---|
| mcp-types | 2.3.0 | MIT | MCP message types |
| pywin32 | 312 | PSF-2.0 | Windows process handling in the SDK |
| cffi | 2.1.1 | MIT-0 | C bindings, for cryptography |
| attrs | 26.1.0 | MIT | Used by jsonschema and referencing |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | SDK auth support (not used by the bridge) |
| httpcore2 | 2.16.2 | BSD-3-Clause | SDK HTTP transport (not used by the bridge) |
| httpx2 | 2.16.2 | BSD-3-Clause | SDK HTTP transport (not used by the bridge) |
| jsonschema | 4.26.0 | MIT | Tool argument validation in the SDK |
| jsonschema-specifications | 2025.9.1 | MIT | JSON Schema meta-schemas |
| pycparser | 3.12 | BSD-3-Clause | Used by cffi |
| PyJWT | 2.15.1 | MIT | SDK auth support (not used by the bridge) |
| python-multipart | 0.0.34 | Apache-2.0 | SDK HTTP transport (not used by the bridge) |
| referencing | 0.37.0 | MIT | Used by jsonschema |
| rpds-py | 2026.9.1 | MIT | Used by referencing |
| sse-starlette | 3.7.1 | BSD-3-Clause | SDK HTTP transport; loaded when the SDK's server module is imported, not otherwise used by the bridge |
| truststore | 0.10.5 | MIT | SDK HTTP transport (not used by the bridge) |

## Browser tests (dev only, Python)

`playwright==1.66.0` drives the installed Microsoft Edge in the browser tests; it is not shipped. Versions and
licences were read from `importlib.metadata` after `pip install playwright==1.66.0`, which added only these two.
The wheel bundles its Node.js driver (Node.js 26.15.0, MIT) and the playwright-core package (Apache-2.0). No browser
is downloaded: the tests use the installed Edge (`channel="msedge"`).

| Package | Version | Licence | How it's used |
|---|---|---|---|
| playwright | 1.66.0 | Apache-2.0 | Drives Edge in `tests/backend/ui` (dev only) |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | Used by Playwright's sync API (dev only) |

## Build-time only (not shipped in frontend/dist)

- lightningcss 1.33.0 and lightningcss-win32-x64-msvc 1.33.0 (MPL-2.0): a build-time dependency of vite. MPL-2.0 is file-level copyleft and does not apply to this project's code.

Also present as transitive dependencies of the frontend tooling: lru-cache (BlueOak-1.0.0), @csstools/* (MIT-0) and mdn-data (CC0-1.0).
