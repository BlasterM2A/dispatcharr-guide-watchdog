# Changelog

## 1.3.0

- Warn when an M3U refresh error persists for 10 minutes by default. Retries keep the timer running, and a
  successful refresh resets it.
- Create the 30-second refresh health schedule automatically on the first enabled check and preserve the existing
  full-check interval.
- Restart Dispatcharr after installing or upgrading so Celery workers register the refresh health task.
