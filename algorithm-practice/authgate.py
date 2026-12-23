"""Password verification and short-lived signed course sessions."""
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import urlsplit

SESSION_SECONDS = 12 * 60 * 60

def password_digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), 600000).hex()

def configured():
    try:
        return len(bytes.fromhex(os.environ['COURSE_PASSWORD_SALT'])) >= 16 and len(bytes.fromhex(os.environ['COURSE_PASSWORD_HASH'])) == 32 and len(bytes.fromhex(os.environ['COURSE_SESSION_KEY'])) >= 32
    except (KeyError, ValueError):
        return False

def verify_password(password):
    if not configured() or not isinstance(password, str) or len(password.encode('utf-8')) > 256:
        return False
    result = password_digest(password, os.environ['COURSE_PASSWORD_SALT'])
    return hmac.compare_digest(result, os.environ['COURSE_PASSWORD_HASH'])

def make_session(now=None):
    if not configured(): raise ValueError('course authentication is not configured')
    issued = int(time.time() if now is None else now)
    data = str(issued) + '.' + secrets.token_hex(16)
    signature = hmac.new(bytes.fromhex(os.environ['COURSE_SESSION_KEY']), data.encode(), hashlib.sha256).hexdigest()
    return data + '.' + signature

def valid_session(token, now=None):
    if not configured() or not isinstance(token, str): return False
    try:
        issued, nonce, signature = token.split('.')
        timestamp = int(issued)
        if len(nonce) != 32 or len(signature) != 64: return False
        current = int(time.time() if now is None else now)
        if timestamp > current or current - timestamp > SESSION_SECONDS: return False
        data = issued + '.' + nonce
        expected = hmac.new(bytes.fromhex(os.environ['COURSE_SESSION_KEY']), data.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError): return False

def safe_next(path):
    if not isinstance(path, str) or '\\' in path or any(ord(c) < 32 for c in path): return '/course/'
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith('/course/') or parsed.path.startswith('//'): return '/course/'
    return path
