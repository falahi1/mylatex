# Releasing MyLaTeX

Pushing to GitHub, PyPI and the MCP Registry are done by you, not by any script in this repository.

## One-time setup

1. Create a PyPI account at https://pypi.org and turn on two-factor authentication.
2. On PyPI, open your account sidebar, then Publishing, then GitHub Actions, and add a pending publisher with exactly these values:
   - PyPI project name: `mylatex`
   - Owner: `falahi1`
   - Repository: `mylatex`
   - Workflow: `release.yml`
   - Environment: `pypi`

   A pending publisher does not reserve the name. The first release creates the project.
3. On GitHub, open the repository, then Settings, then Environments, and create an environment named `pypi`. The name must match the PyPI form exactly.
4. Install the registry tool `mcp-publisher` (see https://modelcontextprotocol.io for the current install method).

## Each release

1. Choose the new version number. Change it in all of these places, which must stay equal (a test checks this):
   - `pyproject.toml`
   - `.claude-plugin/plugin.json`
   - `gemini-extension.json`
   - `server.json`, in both `version` fields
2. Run the tests, then commit the bump in the private repository and mirror it to `mylatex-public`. The two trees must be identical.
3. Push `main` first and let its checks finish, so the cached MiKTeX is warm: GitHub lets a release tag use caches made on `main`. A cold cache still works but downloads packages, and MiKTeX's downloader can stall. The cloud checks must be green on the commit you release: see the Checks runs at https://github.com/falahi1/mylatex/actions .
4. **Run the local check (required).** In PowerShell, in the private repository at the commit you mirrored: `.venv\Scripts\python scripts\release_check.py`. It takes about 35 to 40 minutes and runs the full suite against this computer's MiKTeX, the real Recycle Bin test and the real OneDrive test; add `--run-miktex-install` only if you approve installing a real package into MiKTeX for this run. Tag only when it prints `Result: PASS` and its tree equals the public tree. It refuses to start from Git Bash, with uncommitted changes, or when MiKTeX's auto-install isn't Never.
5. Tag the commit in `mylatex-public`, for example `git tag v0.1.0` and `git push origin v0.1.0`.
6. On GitHub, publish a release for that tag. Publishing the release starts the Release workflow. It runs the checks again on a freshly built wheel, which takes about 30 minutes, and uploads that same wheel to PyPI only if they all pass.
   Publish a normal release, not a pre-release: a pre-release also starts the upload.
7. Wait for the workflow to finish, then check that the new version is on https://pypi.org/project/mylatex/.
8. Publish to the MCP Registry, from the repository root and only after step 7:
   1. `mcp-publisher login github`
   2. `mcp-publisher publish`

   The registry stores only metadata. PyPI ownership is proven by the `mcp-name` line in the README.
9. Run `claude plugin validate --strict .` and fix anything it reports. The Claude Code plugin is installed from this repository's own marketplace (`/plugin marketplace add falahi1/mylatex`), so a push is enough.

   Anthropic's plugin directory is not used: it accepts plugins with a local MCP server only from Verified organizations, which need a proven domain (checked 2026-12-01).

## If the workflow fails

A failed check uploads nothing. Fix the problem, then publish a new release for a new tag. If no upload happened, you can instead delete the release and its tag and publish them again on the fixed commit. A failed run can be re-run from the Actions tab only for an infrastructure failure (a runner or network problem), never to get past a failing test. A version already on PyPI can never be uploaded again, so if a bad release got through, fix the problem and release a new version number.
