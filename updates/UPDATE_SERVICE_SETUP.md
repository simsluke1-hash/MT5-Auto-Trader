# GitHub Releases update service

This project is configured for `simsluke1-hash/MT5-Auto-Trader`. The updater reads the latest public GitHub Release manifest at:

`https://github.com/simsluke1-hash/MT5-Auto-Trader/releases/latest/download/latest.json`

The repository and its releases must be public for the unauthenticated desktop updater to download release assets. Do not commit credentials, tokens, cTrader secrets, account passwords, local databases, or user trading data.

## First release

1. Upload the project files to the repository root (the contents of this folder, not the enclosing folder).
2. Set the repository default branch to `main` if it is not already.
3. In GitHub, open Actions and enable workflows if prompted.
4. Run `Build Windows installer and publish release` once using `workflow_dispatch`, or push a version tag such as `v1.1.0`.
5. Confirm the workflow completes and the Release contains `MT5AutoTrader-Setup.exe` and `latest.json`.
6. Install the Windows installer and use Check for updates.

The workflow builds on a GitHub-hosted Windows runner; a native Windows executable is not generated in this Linux environment.
