# Agent instructions for dispatcharr-guide-watchdog

## Scope

Watches EPG source freshness, listing expiry and channel coverage.

## Repository layout

- `guide_watchdog/plugin.py` contains the runtime plugin and its metadata.
- `guide_watchdog/plugin.json` is the generated Dispatcharr manifest.
- `guide_watchdog/logo.png` is bundled with the plugin.
- `build.py` regenerates the manifest and packages a versioned ZIP.
- `tests/test_guide_watchdog.py` contains the offline unit tests.

## Build and test

- From the root, run `python3 -m unittest discover -s tests`.
- Run `python3 build.py` to write `dist/guide_watchdog-<version>.zip`.
- The offline tests use the repository's stubs rather than a running Dispatcharr stack.
- The builder gets plugin version, declared capabilities, settings and actions from the
  `Plugin` class.
- Review generated manifest changes alongside edits to plugin metadata.

## Runtime conventions

- Keep the check read-only with respect to guide sources and channels.
- Check on the documented period and after EPG refresh or error.
- Preserve alert deduplication and recovery notices.
- Require two consecutive coverage-drop checks and exclude dummy sources from coverage.

## Install and check

- The README documents the plugin registry and release ZIP import in Dispatcharr's Plugins
  UI.
- For a local build, import the versioned ZIP after running the test suite.
- Use the settings and actions documented in the README when verifying a deployment.
- Follow the documented reload steps so the workers use the imported version.
