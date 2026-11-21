<h1 align="center">Guide Watchdog for Dispatcharr</h1>

<p align="center">Detect stale or incomplete TV guide data in Dispatcharr.</p>

<p align="center">
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/funkasaur/dispatcharr-guide-watchdog"></a>
  <a href="https://github.com/funkasaur/dispatcharr-guide-watchdog/commits/"><img alt="Last commit" src="https://img.shields.io/github/last-commit/funkasaur/dispatcharr-guide-watchdog"></a>
  <a href="https://github.com/funkasaur/dispatcharr-guide-watchdog/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/funkasaur/dispatcharr-guide-watchdog"></a>
</p>

## Overview

A [Dispatcharr](https://github.com/Dispatcharr/Dispatcharr) plugin that tells you when your TV guide is about to
break, before viewers see "No information" everywhere.

When a provider's XMLTV feed starts returning 403/404, stops updating, or gets shorter, Dispatcharr keeps the old
listings until they run out and then quietly shows placeholders. Guide Watchdog checks every EPG source on a schedule
and after each EPG refresh or error, and sends one alert when a problem starts and one when it clears.

## Features

- Checks source freshness, listing horizons and channel coverage.
- Sends alerts when issues start and clear.

## Repository structure

```text
dispatcharr-guide-watchdog/
├── guide_watchdog/  # Plugin source, manifest and logo
├── build.py         # Versioned plugin ZIP builder
└── tests/           # Offline unit tests
```

## What it checks

- a source is in error, or has not refreshed successfully for *Source stale after* hours;
- a source's newest listing ends within *Warn when listings end within* hours (the guide is about to run dry);
- visible channels (enabled in at least one channel profile) are assigned to a disabled or failing source;
- the share of visible channels with any listing in the next *Coverage window* hours drops by *Coverage drop*
  percentage points compared with its usual level. Coverage counts real sources only (not dummy EPGs), and a drop
  must be seen on two checks in a row before it alerts, so a refresh in progress does not trigger it.

It only reads; it never refreshes, edits or re-assigns EPG. (EPG Janitor can refresh stale sources; Guide Watchdog
tells you that something needs attention.)

## Install

1. Install **Guide Watchdog** from the Dispatcharr plugin registry, or download `guide_watchdog-<version>.zip` from the
   [latest release](https://github.com/funkasaur/dispatcharr-guide-watchdog/releases) and import it under
   Dispatcharr → Plugins (or build it with `python3 build.py`).
2. Approve the requested capabilities and enable **Guide Watchdog**.
3. Fill in Telegram and/or email, press **Send test alert**, then **Apply schedule**.
4. Press **Check now** to see the current state.

Requires Dispatcharr 0.34.0 or later.

### Capabilities

| Capability | Why |
|---|---|
| Run background tasks | The periodic check runs on Celery beat. |
| Access external network services | Only the optional Telegram/email alerts. There is no telemetry. |

## Settings

| Setting | Default | Meaning |
|---|---|---|
| Check every (hours) | 3 | Press **Apply schedule** after changing. |
| Source stale after (hours) | 36 | Hours without a successful refresh. |
| Warn when listings end within (hours) | 12 | Guide horizon per source. |
| Coverage window (hours ahead) | 24 | A channel counts as covered with any listing in this window. |
| Alert when coverage drops by (points) | 15 | Compared with the usual coverage. |
| Ignore sources | blank | Comma-separated names of sources you switched off on purpose. |
| Server label, Telegram, email | blank | Optional alert settings. |

## Actions

Check now · Report · Apply schedule · Send test alert · Status. A check also runs by itself after Dispatcharr's EPG
refresh/error events.

## Storage

Guide coverage and alert state live in Dispatcharr's plugin data directory. The default paths are
`/data/plugins/_data/guide-watchdog/` for a registry install or `/data/plugins/_data/guide_watchdog/` for a ZIP import.
On first use of an empty state directory, the plugin copies saved state once from
`/data/plugin_data/guide_watchdog/` if present.

## Development

```
python3 -m unittest discover -s tests   # no Django, Redis or Celery needed
python3 build.py                        # dist/guide_watchdog-<version>.zip
```

## License

MIT
