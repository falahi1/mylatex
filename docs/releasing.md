# Releasing MyLaTeX

Pushing to GitHub, PyPI, the MCP Registry and Anthropic's directory are done by you, not by any script in this repository.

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
2. Run the tests, then commit the bump.
3. Push the commit, then tag it, for example `git tag v0.1.0` and `git push origin v0.1.0`.
4. On GitHub, publish a release for that tag. Publishing the release starts the Release workflow, which builds the interface and the wheel and uploads it to PyPI.
   Publish a normal release, not a pre-release: a pre-release also starts the upload.
5. Wait for the workflow to finish, then check that the new version is on https://pypi.org/project/mylatex/.
6. Publish to the MCP Registry, from the repository root and only after step 5:
   1. `mcp-publisher login github`
   2. `mcp-publisher publish`

   The registry stores only metadata. PyPI ownership is proven by the `mcp-name` line in the README.
7. Submit the plugin to Anthropic's directory:
   1. Run `claude plugin validate --strict .` and fix anything it reports.
   2. Submit at https://claude.ai/directory/manage. The directory needs a paid Claude plan.

## If the workflow fails

Re-run it from the Actions tab on GitHub. A version already on PyPI can never be uploaded again, so if a bad release got through, fix the problem and release a new version number.
