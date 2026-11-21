"""Guide Watchdog: alerts when an EPG source breaks or the guide runs dry.

When a provider's XMLTV feed starts returning 403/404, Dispatcharr's guide quietly falls back to
placeholders and nothing alerts. This plugin checks every EPG source on a schedule and
after each EPG refresh/error, and sends one Telegram/email alert when a problem starts
and one when it clears:
  - a source is in error, or has not refreshed for too long
  - a source's newest programme ends within the horizon (guide about to run out)
  - visible channels are assigned to a disabled/erroring source
  - the share of visible channels with listings in the next hours drops sharply
EPG Janitor's watchdog can refresh stale sources; this one tells you about it.
"""
import datetime
import fcntl
import json
import logging
import os
import shutil
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.mime.text import MIMEText

from celery import shared_task

PLUGIN_KEY = "guide_watchdog"
TASK_NAME = "guide_watchdog.scheduled_check"
LEGACY_DATA_DIR = os.path.join("/data/plugin_data", PLUGIN_KEY)
_context_data_dir = None
LOGGER = logging.getLogger("plugins.guide_watchdog")
# 2 = coverage over channels on a real (non-dummy, non-ignored) source; 1.0.0 divided by all visible channels.
COVERAGE_BASIS = 2

NOTIFY_FIELDS = [
    {"id": "info_notify", "type": "info", "label": "Alerts",
     "description": "Telegram needs outbound HTTPS; email needs outbound SMTP (587/465), which some VPS hosts block."},
    {"id": "server_label", "label": "Server label", "type": "string", "default": "",
     "help_text": "Name used in alerts, e.g. Living room. Empty = hostname."},
    {"id": "telegram_bot_token", "label": "Telegram bot token", "type": "string", "input_type": "password", "default": ""},
    {"id": "telegram_chat_id", "label": "Telegram chat id", "type": "string", "default": ""},
    {"id": "notify_email", "label": "Email to (comma-separated)", "type": "string", "default": ""},
    {"id": "smtp_host", "label": "SMTP host", "type": "string", "default": ""},
    {"id": "smtp_port", "label": "SMTP port", "type": "number", "default": 587},
    {"id": "smtp_security", "label": "SMTP security", "type": "select", "default": "starttls",
     "options": [{"value": "starttls", "label": "STARTTLS"}, {"value": "ssl", "label": "SSL/TLS"}, {"value": "none", "label": "None"}]},
    {"id": "smtp_username", "label": "SMTP username", "type": "string", "default": ""},
    {"id": "smtp_password", "label": "SMTP password", "type": "string", "input_type": "password", "default": ""},
]

FIELDS = [
    {"id": "check_interval_hours", "label": "Check every (hours)", "type": "number", "default": 3},
    {"id": "stale_hours", "label": "Source stale after (hours without a successful refresh)", "type": "number", "default": 36},
    {"id": "horizon_hours", "label": "Warn when a source's listings end within (hours)", "type": "number", "default": 12},
    {"id": "coverage_hours", "label": "Coverage window (hours ahead)", "type": "number", "default": 24,
     "help_text": "A channel counts as covered if it has any listing in this window. Short windows dip every day where a provider's file ends."},
    {"id": "coverage_drop_points", "label": "Alert when coverage drops by (percentage points)", "type": "number", "default": 15},
    {"id": "ignore_sources", "label": "Ignore sources (comma-separated names)", "type": "string", "default": "",
     "help_text": "Sources you have switched off on purpose and do not want reported."},
] + NOTIFY_FIELDS

ACTIONS = [
    {"id": "check_now", "label": "Check now", "description": "Check every EPG source and guide coverage now; alerts on new problems.",
     "button_label": "Check", "button_color": "blue"},
    {"id": "report", "label": "Report", "description": "Per-source status, newest listing, channels assigned, coverage.", "button_label": "Show"},
    {"id": "apply_schedule", "label": "Apply schedule", "description": "Create or update the periodic check (run after changing the interval).",
     "button_label": "Apply"},
    {"id": "test_alert", "label": "Send test alert", "description": "Send a test message to the configured Telegram chat and email.", "button_label": "Test"},
    {"id": "status", "label": "Status", "description": "Last check, open problems and schedule.", "button_label": "Status"},
    {"id": "on_epg_event", "label": "After EPG refresh/error (automatic)", "description": "Runs by itself when an EPG source refreshes or fails.",
     "events": ["epg_refresh", "epg_error"], "button_label": "Run"},
]


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _migrate_state(data_dir):
    pending = os.path.join(data_dir, ".legacy-migration")
    complete = os.path.join(data_dir, ".legacy-migrated")
    if os.path.exists(complete):
        return

    os.makedirs(data_dir, exist_ok=True)
    # Actions and scheduled checks may start in different processes.
    # A lock file opened with the plugin-local open keeps the migration inside plugin storage.
    lock = open(os.path.join(data_dir, ".migration.lock"), "a", encoding="utf-8")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.exists(complete):
            return
        interrupted = os.path.exists(pending)
        if not interrupted and any(name.endswith(".json") for name in os.listdir(data_dir)):
            return
        try:
            names = sorted(name for name in os.listdir(LEGACY_DATA_DIR) if name.endswith(".json"))
        except FileNotFoundError:
            if interrupted:
                raise
            return
        if not names:
            return
        if not interrupted:
            with open(pending, "x", encoding="utf-8"):
                pass
        # Resume interrupted copies without replacing anything already published.
        tmp = pending + ".tmp"
        for name in names:
            dest = os.path.join(data_dir, name)
            if not os.path.exists(dest):
                with open(os.path.join(LEGACY_DATA_DIR, name), "rb") as src, open(tmp, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(tmp, dest)
                LOGGER.info("Migrated legacy plugin state: %s", dest)
        os.replace(pending, complete)
    finally:
        lock.close()


def _data_dir():
    data_dir = _context_data_dir
    if not data_dir:
        try:
            from apps.plugins.loader import PluginManager
            plugin = PluginManager.get().get_plugin(PLUGIN_KEY)
            data_dir = plugin.data_dir if plugin else None
        except Exception:
            LOGGER.warning("Could not look up Dispatcharr plugin storage", exc_info=True)
        if not data_dir:
            # Managed installs keep the registry slug in the config even before discovery.
            storage_key = PLUGIN_KEY
            try:
                from apps.plugins.models import PluginConfig
                cfg = PluginConfig.objects.filter(key=PLUGIN_KEY).first()
                if cfg and cfg.slug not in ("", ".", "..") and os.path.basename(cfg.slug) == cfg.slug:
                    storage_key = cfg.slug
            except Exception:
                LOGGER.debug("Could not load plugin storage slug", exc_info=True)
            plugins_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            data_dir = os.path.join(plugins_dir, "_data", storage_key)
            LOGGER.warning("Using fallback plugin storage: %s", data_dir)
    _migrate_state(data_dir)
    return data_dir


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"), default=str)
    os.replace(tmp, path)


def _settings_from_db():
    from apps.plugins.models import PluginConfig
    cfg = PluginConfig.objects.filter(key=PLUGIN_KEY).first()
    merged = {f["id"]: f.get("default") for f in FIELDS if f.get("type") != "info"}
    if cfg and cfg.settings:
        merged.update(cfg.settings)
    return merged, bool(cfg and cfg.enabled)


def _label(settings):
    return settings.get("server_label") or os.uname().nodename


def _notify(settings, subject, text):
    """Send to Telegram and/or email; return list of delivery errors (never raises)."""
    errors = []
    token, chat = (settings.get("telegram_bot_token") or "").strip(), str(settings.get("telegram_chat_id") or "").strip()
    if token and chat:
        body = f"{subject}\n\n{text}"
        for i in range(0, len(body), 3900):  # Telegram limit 4096; split, never drop
            data = urllib.parse.urlencode({"chat_id": chat, "text": body[i:i + 3900], "disable_web_page_preview": "true"}).encode()
            try:
                urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20).read()
            except Exception as e:
                errors.append(f"telegram: {e}")
                break
    to = [a.strip() for a in (settings.get("notify_email") or "").split(",") if a.strip()]
    if to and settings.get("smtp_host"):
        msg = MIMEText(text, "plain", "utf-8")
        sender = settings.get("smtp_username") or "dispatcharr@localhost"
        msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(to)
        try:
            host, port, sec = settings["smtp_host"], int(settings.get("smtp_port") or 587), settings.get("smtp_security", "starttls")
            server = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context()) if sec == "ssl" else smtplib.SMTP(host, port, timeout=30)
            if sec == "starttls":
                server.starttls(context=ssl.create_default_context())
            if settings.get("smtp_username"):
                server.login(settings["smtp_username"], settings.get("smtp_password") or "")
            server.sendmail(sender, to, msg.as_string())
            server.quit()
        except Exception as e:
            errors.append(f"email: {e}")
    for e in errors:
        LOGGER.warning("Guide Watchdog alert delivery failed: %s", e)
    return errors


def _system_event(event_type, **details):
    try:
        from core.utils import log_system_event
        log_system_event(event_type, **details)
    except Exception:
        LOGGER.exception("could not log system event")


def _visible_channel_ids():
    """Channels enabled in at least one profile (what players actually show)."""
    from apps.channels.models import Channel, ChannelProfileMembership
    ids = set(ChannelProfileMembership.objects.filter(enabled=True).values_list("channel_id", flat=True))
    return ids or set(Channel.objects.values_list("id", flat=True))


def _collect(settings):
    from django.db.models import Count, Max
    from apps.channels.models import Channel
    from apps.epg.models import EPGSource, ProgramData

    now = _now()
    ignore = {s.strip().lower() for s in (settings.get("ignore_sources") or "").split(",") if s.strip()}
    visible = _visible_channel_ids()
    assigned = dict(Channel.objects.filter(id__in=visible, epg_data__isnull=False)
                    .values_list("epg_data__epg_source_id").annotate(n=Count("id")))
    newest = dict(ProgramData.objects.values_list("epg__epg_source_id").annotate(m=Max("end_time")))

    sources = []
    for s in EPGSource.objects.all().order_by("name"):
        if s.source_type == "dummy":
            continue
        horizon = newest.get(s.id)
        sources.append({
            "id": s.id, "name": s.name, "type": s.source_type, "active": s.is_active, "status": s.status,
            "message": (s.last_message or "")[:200], "updated": s.updated_at.isoformat() if s.updated_at else None,
            "newest_listing": horizon.isoformat() if horizon else None,
            "hours_left": round((horizon - now).total_seconds() / 3600, 1) if horizon else None,
            "visible_channels_assigned": assigned.get(s.id, 0), "ignored": s.name.lower() in ignore,
        })

    # Dummy sources have no programme rows (listings are generated at export), and unmapped channels have no guide
    # to lose, so coverage counts only channels on a real source.
    window_end = now + datetime.timedelta(hours=float(settings.get("coverage_hours") or 24))
    real = [s["id"] for s in sources if not s["ignored"]]
    with_epg = Channel.objects.filter(id__in=visible, epg_data__epg_source_id__in=real)
    n_epg = with_epg.count()
    covered = with_epg.filter(epg_data__programs__end_time__gt=now, epg_data__programs__start_time__lt=window_end).distinct().count()
    return {"checked": now.isoformat(), "sources": sources, "visible_channels": len(visible),
            "channels_with_epg": n_epg, "covered": covered,
            "coverage_pct": round(100.0 * covered / max(1, n_epg), 1)}


def _problems(snap, settings, prev_cov):
    stale_h, horizon_h = float(settings.get("stale_hours") or 36), float(settings.get("horizon_hours") or 12)
    now = datetime.datetime.fromisoformat(snap["checked"])
    probs = {}
    for s in snap["sources"]:
        if s["ignored"]:
            continue
        key = f"src{s['id']}"
        if not s["active"]:
            if s["visible_channels_assigned"]:
                probs[key] = f"{s['name']}: disabled but {s['visible_channels_assigned']} visible channels use it ({s['message'] or s['status']})"
            continue
        if s["status"] == "error":
            probs[key] = f"{s['name']}: refresh error: {s['message']}"
        elif s["updated"] and (now - datetime.datetime.fromisoformat(s["updated"])).total_seconds() > stale_h * 3600:
            probs[key] = f"{s['name']}: no refresh for {round((now - datetime.datetime.fromisoformat(s['updated'])).total_seconds() / 3600)} h"
        elif s["hours_left"] is None and s["visible_channels_assigned"]:
            probs[key] = f"{s['name']}: no listings at all, {s['visible_channels_assigned']} visible channels assigned"
        elif s["hours_left"] is not None and s["hours_left"] < horizon_h and s["visible_channels_assigned"]:
            probs[key] = f"{s['name']}: listings run out in {s['hours_left']} h"
    drop = float(settings.get("coverage_drop_points") or 15)
    if prev_cov is not None and prev_cov - snap["coverage_pct"] >= drop:
        probs["coverage"] = f"Guide coverage fell from {prev_cov}% to {snap['coverage_pct']}% of channels on a real guide source"
    return probs


def _do_check(settings, trigger):
    state_path = os.path.join(_data_dir(), "state.json")
    snap = _collect(settings)
    state = _load_json(state_path, {})
    prev = state.get("problems", {})
    if state.get("coverage_basis") != COVERAGE_BASIS:
        # Old numbers are on another scale: start the baseline over and drop the old coverage problem quietly.
        state.update({"coverage_basis": COVERAGE_BASIS, "coverage_baseline": None, "coverage_low": 0})
        prev.pop("coverage", None)
    # Coverage baseline only moves up slowly, so a gradual slide still trips the alert.
    base_cov = state.get("coverage_baseline")
    probs = _problems(snap, settings, base_cov)
    # A coverage drop must show on two checks in a row before it alerts (one-off dips clear on the next refresh).
    state["coverage_low"] = state.get("coverage_low", 0) + 1 if "coverage" in probs else 0
    if "coverage" in probs and state["coverage_low"] < 2 and "coverage" not in prev:
        probs.pop("coverage")
        snap["coverage_pending"] = True
    if "coverage" not in probs and not snap.get("coverage_pending"):
        state["coverage_baseline"] = snap["coverage_pct"] if base_cov is None else max(snap["coverage_pct"], round(base_cov * 0.9 + snap["coverage_pct"] * 0.1, 1))

    new = {k: v for k, v in probs.items() if prev.get(k) != v and k not in prev}
    cleared = {k: v for k, v in prev.items() if k not in probs}
    if new or cleared:
        lines = [f"🔴 {v}" for v in new.values()] + [f"🟢 cleared: {v}" for v in cleared.values()]
        still = [v for k, v in probs.items() if k not in new]
        if still:
            lines.append("\nStill open:\n" + "\n".join(f"• {v}" for v in still))
        lines.append(f"\nCoverage: {snap['covered']}/{snap['channels_with_epg']} channels on a real guide source have listings "
                     f"in the next {settings.get('coverage_hours') or 24} h ({snap['coverage_pct']}%).")
        icon = "⚠️" if new else "✅"
        subject = f"{icon} Guide Watchdog ({_label(settings)}): {len(probs)} open problem(s)"
        errs = _notify(settings, subject, "\n".join(lines))
        _system_event("guide_watchdog_alert", new=len(new), cleared=len(cleared), open=len(probs), trigger=trigger, delivery_errors=errs)

    state.update({"problems": probs, "last": snap, "last_trigger": trigger})
    _save_json(state_path, state)
    msg = "\n".join(f"• {v}" for v in probs.values()) or "No problems."
    return {"status": "warning" if probs else "ok",
            "message": f"{msg}\n\nCoverage {snap['coverage_pct']}% ({snap['covered']}/{snap['channels_with_epg']} channels on real sources)."}


def _report():
    st = _load_json(os.path.join(_data_dir(), "state.json"), {})
    snap = st.get("last")
    if not snap:
        return {"status": "ok", "message": "No check has run yet."}
    rows = []
    for s in snap["sources"]:
        left = f"{s['hours_left']} h left" if s["hours_left"] is not None else "no listings"
        rows.append(f"• {s['name']} [{'on' if s['active'] else 'off'}{', ignored' if s['ignored'] else ''}] {s['status']}, {left}, "
                    f"{s['visible_channels_assigned']} visible ch, refreshed {str(s['updated'])[:16]}")
    return {"status": "ok", "message": f"Checked {snap['checked'][:16]} UTC ({st.get('last_trigger')})\n" + "\n".join(rows) +
            f"\n\nCoverage {snap['coverage_pct']}% ({snap['covered']}/{snap.get('channels_with_epg')}); baseline {st.get('coverage_baseline')}%",
            "snapshot": snap}


def _ensure_schedule(settings):
    from django_celery_beat.models import IntervalSchedule, PeriodicTask
    hours = max(1, int(float(settings.get("check_interval_hours") or 3)))
    every, _ = IntervalSchedule.objects.get_or_create(every=hours, period=IntervalSchedule.HOURS)
    # queue dvr: Dispatcharr 0.33's prefork default worker rejects plugin tasks as unregistered (upstream #1460);
    # the thread-pool dvr worker has them.
    PeriodicTask.objects.update_or_create(name="Guide Watchdog check",
                                          defaults={"task": TASK_NAME, "interval": every, "crontab": None, "enabled": True, "queue": "dvr"})
    return f"Checks every {hours} h."


@shared_task(name=TASK_NAME)
def scheduled_check():
    settings, enabled = _settings_from_db()
    if not enabled:
        return "disabled"
    return _do_check(settings, "schedule")["message"]


class Plugin:
    name = "Guide Watchdog"
    version = "1.2.2"
    description = ("Alerts by Telegram/email when an EPG source errors, stops refreshing or is about to run out of "
                   "listings, or guide coverage drops; one alert when it starts, one when it clears.")
    author = "funkasaur"
    license = "MIT"
    help_url = "https://github.com/funkasaur/dispatcharr-guide-watchdog"
    repo_url = "https://github.com/funkasaur/dispatcharr-guide-watchdog"
    manifest_version = 2
    min_dispatcharr_version = "v0.34.0"
    # background_tasks: check every few hours on Celery beat; outbound_network: optional Telegram/SMTP alerts.
    capabilities = ["background_tasks", "outbound_network"]
    fields = FIELDS
    actions = ACTIONS

    def run(self, action, params, context):
        global _context_data_dir
        _context_data_dir = context.get("data_dir") or _context_data_dir
        settings = context.get("settings", {})
        if action == "check_now":
            return _do_check(settings, "manual")
        if action == "on_epg_event":
            return _do_check(settings, f"epg event {params.get('source_name', '')}".strip())
        if action == "report":
            return _report()
        if action == "apply_schedule":
            return {"status": "ok", "message": _ensure_schedule(settings)}
        if action == "status":
            st = _load_json(os.path.join(_data_dir(), "state.json"), {})
            try:
                from django_celery_beat.models import PeriodicTask
                pt = PeriodicTask.objects.filter(task=TASK_NAME).first()
                sched = f"{pt.interval} enabled={pt.enabled} last_run={pt.last_run_at}" if pt else "not scheduled"
            except Exception as e:
                sched = f"unknown ({e})"
            snap = st.get("last") or {}
            probs = "\n".join(f"• {v}" for v in st.get("problems", {}).values()) or "none"
            return {"status": "ok", "message": f"Last check: {str(snap.get('checked'))[:16]} UTC ({st.get('last_trigger')})\n"
                                               f"Coverage {snap.get('coverage_pct')}% ({snap.get('covered')}/{snap.get('channels_with_epg')} on real sources), "
                                               f"baseline {st.get('coverage_baseline')}%, low checks {st.get('coverage_low', 0)}\n"
                                               f"Open: {probs}\nSchedule: {sched}"}
        if action == "test_alert":
            if not ((settings.get("telegram_bot_token") and settings.get("telegram_chat_id")) or
                    (settings.get("notify_email") and settings.get("smtp_host"))):
                return {"status": "error", "message": "No Telegram chat or email configured."}
            errs = _notify(settings, f"✅ Guide Watchdog ({_label(settings)}) test", "Test alert from the Guide Watchdog plugin.")
            return {"status": "error" if errs else "ok", "message": "; ".join(errs) or "Sent."}
        return {"status": "error", "message": f"Unknown action {action}"}
