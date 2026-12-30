| file | change | reason |
|---|---|---|
| `backend/src/jadawel/config/settings/base.py` | `EMAIL_BACKEND` is the fork's database queue, `djcelery_email` is no longer an installed app (its task name is kept in `arabase/tasks.py`), `EMAIL_TIMEOUT` is 30 seconds, `JADAWEL_MAX_EMAILS_PER_MINUTE` counts emails, `CELERY_EMAIL_CHUNK_SIZE` and the Celery rate limit are gone | About 5 single emails a minute went out instead of 50, and the waiting ones held up live updates and jobs in the same worker |
| `backend/src/jadawel/core/emails.py`, `core/user/emails.py` | `email_priority` on the email classes | Password resets and confirmations go before invitations, and those before notification digests |
| `backend/src/jadawel/core/notifications/handler.py` | Digest emails are queued inside the transaction that marks the notifications as sent | A restart in between lost the digest |
| `docker-compose.yml`, `docker-compose.no-caddy.yml` | Pass on `JADAWEL_MAX_EMAILS_PER_MINUTE`; `docker-compose.yml` no longer lists `JADAWEL_AUTOMATION_WORKFLOW_RESPONSE_TIMEOUT_MAX_SECONDS` twice | The limit couldn't be set; Docker Compose refuses a file with a duplicate key |
