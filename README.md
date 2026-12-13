<h1 align="center">Guide Watchdog for Dispatcharr</h1>

<p align="center">Monitor TV guide coverage and playlist refreshes in Dispatcharr.</p>

<p align="center">
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/funkasaur/dispatcharr-guide-watchdog"></a>
  <a href="https://github.com/funkasaur/dispatcharr-guide-watchdog/commits/"><img alt="Last commit" src="https://img.shields.io/github/last-commit/funkasaur/dispatcharr-guide-watchdog"></a>
  <a href="https://github.com/funkasaur/dispatcharr-guide-watchdog/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/funkasaur/dispatcharr-guide-watchdog"></a>
</p>

## Overview

A [Dispatcharr](https://github.com/Dispatcharr/Dispatcharr) plugin that tells you when your TV guide is about to
break, before viewers see "No information" everywhere.

When a provider's XMLTV feed starts returning 403/404, stops updating, or gets shorter, Dispatcharr keeps the old
listings until they run out and then quietly shows placeholders. Guide Watchdog checks refresh health every 30 seconds,
with full guide checks on a separate schedule and after successful EPG refreshes. It sends one alert when a problem
starts and one when it clears.

## Features

- Checks source freshness, listing horizons and channel coverage.
- Checks M3U accounts for persistent refresh errors and stale data.
- Sends problem and recovery alerts to all configured destinations.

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

M3U checks cover active, unlocked accounts outside the ignore list. Watchdog counts observations of an account in error
at least 30 seconds apart. The default of two observations alerts for a persistent error within about a minute under
normal scheduling. A single failed attempt that leaves the account in error can satisfy the threshold. A successful
refresh starts a new count, even if the account returns to error before the next check. A retry in progress preserves
the count and any open warning. **Report** and **Status** show the number of error checks.
The stale check uses the time of the last successful refresh, or the account creation time before the first success.
Removing, disabling or ignoring an account quietly drops its open problems.

A persistent error can read “Playlist 1: refresh error on 2 checks (HTTP 403).” A stale account can read
“Playlist 1: no successful refresh for 12 h.” EPG and M3U error alerts use short reasons such as “timed out” or
“refresh error (see Dispatcharr).” The refresh check reads account and source status directly, so event history
retention does not affect detection. It picks up EPG errors on the next poll and leaves the coverage debounce on the
full guide check cadence. Watchdog subscribes to successful refresh events. It classifies error text from account and
source rows in memory and stores only the short reason.

## Install

1. Install **Guide Watchdog** from the Dispatcharr plugin registry, or download `guide_watchdog-<version>.zip` from the
   [latest release](https://github.com/funkasaur/dispatcharr-guide-watchdog/releases) and import it under
   Dispatcharr → Plugins (or build it with `python3 build.py`).
2. Approve the requested capabilities and enable **Guide Watchdog**.
3. On upgrade, use **Reload All Plugins** in Dispatcharr → Plugins after enabling the imported version.
4. Configure notification destinations, press **Send test alert**, then **Apply schedule**. On upgrade, apply the
   schedule again to create the 30-second refresh health check.
5. Press **Check now** to see the current state.

Requires Dispatcharr 0.34.0 or later.

### Capabilities

| Capability | Why |
|---|---|
| Run background tasks | Guide and refresh health checks run on Celery beat. |
| Access external network services | Sends alerts to the notification destinations you configure. |

## Settings

| Setting | Default | Meaning |
|---|---|---|
| Check every (hours) | 3 | Full guide check interval. Press **Apply schedule** after changing. |
| Source stale after (hours) | 36 | Hours without a successful refresh. |
| Warn when listings end within (hours) | 12 | Guide horizon per source. |
| Coverage window (hours ahead) | 24 | A channel counts as covered with any listing in this window. |
| Alert when coverage drops by (points) | 15 | Compared with the usual coverage. |
| Ignore sources | blank | Comma-separated names of sources you switched off on purpose. |
| Watch M3U refreshes | On | Check playlist refresh failures and freshness. |
| Alert after M3U error checks | 2 | Number of error observations, at least 30 seconds apart, before an alert. |
| M3U stale after (hours) | 0 | Use twice the account's refresh interval. With both values at 0, skip the stale check. Set a positive value to apply the same limit to all watched accounts. |
| Ignore M3U accounts | blank | Comma-separated account names. |
| Notification URLs | blank | Masked field for one or more destinations. |
| Server label, Telegram, email | blank | Optional label and existing Telegram and SMTP settings. |

### Notification URLs

Separate URLs with spaces in the settings form. The API also accepts newlines. Percent-encode spaces and reserved
characters inside tokens, credentials and paths. Each URL and any destination configured through the existing
Telegram or email fields receives the alert.

| Destination | URL format |
|---|---|
| Telegram | `tgram://<bot_token>/<chat_id>[/<chat_id>...]` |
| Discord | `discord://<webhook_id>/<webhook_token>` |
| Slack | `slack://<T>/<B>/<token>` |
| ntfy | `ntfy://[user:pass@]host/topic` or `ntfys://[user:pass@]host/topic` for HTTPS. `ntfy://topic` uses the hosted service over HTTPS. |
| Gotify | `gotify://host/<token>` or `gotifys://host/<token>` for HTTPS. |
| Pushover | `pover://<user_key>@<app_token>` |
| JSON webhook | `json://host/path` or `jsons://host/path` for HTTPS. Posts `title`, `body` and `type`. |
| SMTP | `mailto://[user:pass@]smtp-host[:port]?to=a@example.com,b@example.com&security=starttls`. Security can be `starttls`, `ssl` or `none`. |

For an SMTP relay without authentication, leave the username and password fields blank or omit `user:pass@` from
the URL. The relay receives mail from `dispatcharr@localhost`.

## Actions

**Check now**, **Report**, **Apply schedule**, **Send test alert**, and **Status** are available from Plugins.
Successful EPG refreshes trigger checks automatically. Successful M3U refreshes check playlist health independently
of the EPG coverage checks.

## Storage

Guide coverage and alert state live in Dispatcharr's plugin data directory. The default paths are
`/data/plugins/_data/guide-watchdog/` for a registry install or `/data/plugins/_data/guide_watchdog/` for a ZIP import.

Starting in 1.3.0, state lives only in Dispatcharr's plugin data folder. To keep state from an earlier
version, disable the plugin and copy the contents of `/data/plugin_data/guide_watchdog/` into the matching directory above.
Without the manual copy, the plugin starts fresh. After installing and enabling the plugin, restart the
Dispatcharr container so the Celery worker registers plugin tasks.
On upgrade from 1.2.2, the plugin keeps open problem IDs and rebuilds their text from safe fields when loading state.
The next check saves the sanitized snapshot.

## Development

```
python3 -m unittest discover -s tests   # no Django, Redis or Celery needed
python3 build.py                        # dist/guide_watchdog-<version>.zip
```

To replay the task publication path, install Celery 5.7.0 in a local test environment and run
`DISPATCHARR_SOURCE=/path/to/dispatcharr-v0.34.1 python3 -m unittest discover -s tests`.

## License

MIT
