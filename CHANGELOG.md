# Changelog

## 1.3.0

- Warn when an M3U refresh error persists for 10 minutes by default. Retries keep the timer running, and a
  successful refresh resets it.
- Check M3U accounts for stale data, using the last successful refresh or, before the first success, the account
  creation time.
- Create the 30-second refresh health schedule automatically on the first enabled check and preserve the existing
  full-check interval.
- Use short, credential-free reasons in EPG and M3U alerts, and add **Notification URLs** alongside the existing
  Telegram and email settings.
- Keep state only in Dispatcharr's plugin data folder and remove the automatic legacy migration. See the README when
  upgrading from a version before 1.2.1.
- Restart Dispatcharr after installing or upgrading so Celery workers register the refresh health task.
