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

M3U checks cover active, unlocked accounts outside the ignore list. Watchdog starts a timer when a check first sees
an account in error and warns after 10 minutes by default. A retry in progress keeps the timer running and preserves
any open warning. A successful refresh resets the timer, even if the account returns to error before the next check.
**Report** and **Status** show when Watchdog first saw the current error.
Watchdog only reads; it never refreshes, edits or re-assigns EPG or playlists. (EPG Janitor can refresh stale sources;
Guide Watchdog tells you that something needs attention.)
The stale check uses the time of the last successful refresh, or the account creation time before the first success.
Removing, disabling or ignoring an account quietly drops its open problems.

A persistent error can read “Playlist 1: refresh failing for 10 min (HTTP 403).” A stale account can read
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
3. Restart the Dispatcharr container after enabling the imported version. Celery registers plugin task names when
   workers start.
4. Configure notification destinations and press **Send test alert**. On a fresh install, press **Apply schedule**
   to create the full guide check. Use it again when changing the full-check interval.
5. Press **Check now** to see the current state. The first check creates the 30-second refresh schedule if needed.
   On upgrade, an existing scheduled check also creates it and preserves the full-check interval.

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
| Alert after M3U error (minutes) | 10 | Minutes since the first check saw the error. Minimum 1. |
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

Starting in 1.3.0, state lives only in Dispatcharr's plugin data folder. Versions 1.2.1 and later already keep state
there, so upgrading from them needs no copy. Only when upgrading from a version before 1.2.1, and only if the directory
above is empty, disable the plugin and copy the contents of `/data/plugin_data/guide_watchdog/` into it. Never copy over a
directory that already has state: it is newer than the old folder. Without the manual copy, an older install starts fresh.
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
