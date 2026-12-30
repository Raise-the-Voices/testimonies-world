"""
gunicorn settings, read by scripts/systemd/rtv-cases-backend.service and by
backend/Dockerfile. WEB_* values can be set in the environment (backend/.env
on the server).

Do not set SCRIPT_NAME: gunicorn reads it too, and answers 500 to every
request whose path does not start with it.
"""
import os

# Every interface, as a container needs. The systemd unit passes
# --bind 127.0.0.1:8040, so on the server only nginx can connect.
bind = f"0.0.0.0:{os.environ.get('PORT', '8040')}"
workers = int(os.environ.get('WEB_CONCURRENCY', '2'))
worker_class = os.environ.get('WEB_WORKER_CLASS', 'gthread')
threads = int(os.environ.get('WEB_THREADS', '2'))
timeout = int(os.environ.get('WEB_TIMEOUT', '60'))
graceful_timeout = int(os.environ.get('WEB_GRACEFUL_TIMEOUT', '30'))
keepalive = int(os.environ.get('WEB_KEEPALIVE', '5'))
max_requests = int(os.environ.get('WEB_MAX_REQUESTS', '1000'))
max_requests_jitter = int(os.environ.get('WEB_MAX_REQUESTS_JITTER', '50'))

accesslog = '-'
errorlog = '-'
loglevel = os.environ.get('LOG_LEVEL', 'info').lower()
access_log_format = (
    '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s '
    '"%(f)s" "%(a)s" %(L)s'
)

# Only nginx can reach gunicorn, so its forwarded headers are trusted.
forwarded_allow_ips = '*'
