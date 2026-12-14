from slowapi import Limiter
from slowapi.util import get_remote_address

LOGIN_RATE_LIMIT = "5/minute;30/hour"
EMAIL_RATE_LIMIT = "3/minute;10/hour"
AVATAR_UPLOAD_RATE_LIMIT = "5/minute;20/hour"
DOCS_RATE_LIMIT = "20/minute;100/hour"

limiter = Limiter(key_func=get_remote_address)
