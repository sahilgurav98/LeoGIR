"""Supabase Auth, short-lived sign-in sessions and user-scoped requests."""
import base64
import json
import os
import re
import secrets
from threading import Lock
from time import time

import requests
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SETTINGS = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY")
SESSION_DAYS = 7
SESSION_SECONDS = SESSION_DAYS * 24 * 60 * 60
# Active tabs share a single refresh token. The encrypted ticket survives restarts.
_sessions = {}
_session_lock = Lock()


def remember(account):
    key = secrets.token_urlsafe(32)
    account["until"] = time() + SESSION_SECONDS
    account["refresh_lock"] = Lock()
    with _session_lock:
        # Sweep stale entries on sign-in rather than scanning everyone on every rerun.
        now = time()
        for old in list(_sessions):
            if _sessions[old]["until"] <= now:
                del _sessions[old]
        _sessions[key] = account
    return key


def restore(key):
    with _session_lock:
        account = _sessions.get(key)
        if account and account["until"] <= time():
            del _sessions[key]
            return None
        return account


def ticket_cipher():
    # Use a separate encryption key scoped to this app and Supabase project.
    kdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=("LeoGIR sign-in v1 " + os.environ["SUPABASE_URL"]).encode())
    key = kdf.derive(os.environ["SUPABASE_SECRET_KEY"].encode())
    return Fernet(base64.urlsafe_b64encode(key))


def make_ticket(key, account):
    data = [key, account["name"], account["refresh"], account["until"]]
    return ticket_cipher().encrypt(json.dumps(data).encode()).decode()


def open_ticket(ticket):
    if not isinstance(ticket, str) or not ticket or len(ticket) > 8192:
        return None, None
    try:
        key, name, refresh, until = json.loads(ticket_cipher().decrypt(ticket.encode()))
    except (InvalidToken, ValueError):
        return None, None
    if until <= time():
        return None, None
    account = restore(key)
    if account is None:
        # After a restart Supabase must accept the refresh token before we sign in.
        account = dict(name=name, refresh=refresh, expires=0, until=until, refresh_lock=Lock())
        access(account)
        with _session_lock:
            account = _sessions.setdefault(key, account)
    return key, account


def forget(key):
    with _session_lock:
        _sessions.pop(key, None)


class AccountError(Exception):
    """Safe messages for display. Never show HTTP bodies or token headers."""


def request(path, body=None, token=None):
    base = os.environ["SUPABASE_URL"].strip().rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", base):
        raise AccountError("Check the Supabase project URL.")
    # The single privileged call accepts only a validated handle.
    lookup = path == "rest/v1/rpc/axis_login_email"
    key = "SUPABASE_SECRET_KEY" if lookup else "SUPABASE_PUBLISHABLE_KEY"
    headers = {"apikey": os.environ[key]}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None and path.startswith("rest/v1/axis_"):
        headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
    try:
        response = requests.request("POST" if body is not None else "GET", base+"/"+path,
                                    headers=headers, json=body, timeout=(4, 12), allow_redirects=False)
        if response.status_code == 429:
            raise AccountError("Too many attempts. Wait a few minutes and retry.")
        if not 200 <= response.status_code < 300:
            if path == "auth/v1/signup":
                raise AccountError("Could not register. Check the username, email and password requirements.")
            if path.endswith("grant_type=password"):
                raise AccountError("Check your username, password and email confirmation.")
            if response.status_code == 401 or path.endswith("grant_type=refresh_token"):
                raise AccountError("Session expired or keys invalid. Sign in again.")
            raise AccountError("Supabase request failed. Check the project keys and database setup.")
        return response.json() if response.content else None
    except (requests.RequestException, ValueError):
        raise AccountError("Could not reach Supabase. Check your connection and retry.") from None


def authenticate(name, password, email=None):
    name = name.strip().lower()
    if not re.fullmatch("[a-z0-9_]{3,24}", name):
        raise AccountError("Use 3–24 letters, digits or underscores for your username.")
    if email is not None:
        if len(password) < 12 or len(password.encode()) > 72:
            raise AccountError("Choose at least 12 characters, up to 72 UTF-8 bytes.")
        request("auth/v1/signup", {"email":email.strip(), "password":password, "data":{"username":name}})
        return None
    address = request("rest/v1/rpc/axis_login_email", {"handle":name})
    details = request("auth/v1/token?grant_type=password",
                      {"email":address or "unknown@invalid.invalid", "password":password})
    if not address or not details.get("access_token"):
        raise AccountError("Check your username, password and email confirmation.")
    return {"name":name, "access":details["access_token"], "refresh":details["refresh_token"],
            "expires":time()+details["expires_in"]}


def access(account):
    if account["expires"] >= time()+60:
        return account["access"]
    # Two tabs can share one sign-in. Rotate the refresh token only once.
    with account.setdefault("refresh_lock", Lock()):
        if account["expires"] < time()+60:
            details = request("auth/v1/token?grant_type=refresh_token", {"refresh_token":account["refresh"]})
            account.update(access=details["access_token"], refresh=details["refresh_token"],
                           expires=time()+details["expires_in"])
    return account["access"]


def sign_out(account):
    request("auth/v1/logout?scope=local", {}, access(account))


def read_table(account, table, columns):
    rows = []
    order = "day.desc,set_id" if table == "axis_sets" else "day.desc"
    while True:
        page = request(f"rest/v1/{table}?select={columns}&order={order}&limit=500&offset={len(rows)}",
                       token=access(account))
        rows.extend(page)
        if len(page) < 500:
            return rows


def load_log(account):
    sets = read_table(account, "axis_sets", "details,set_id")
    plans = read_table(account, "axis_plans", "day,items")
    return [r["details"] for r in sets], {r["day"]:r["items"] for r in plans}


def save_set(account, row):
    request("rest/v1/axis_sets?on_conflict=user_id,set_id",
            {"set_id":row["id"], "day":row["date"][:10], "details":row}, access(account))


def save_plan(account, day, items):
    request("rest/v1/axis_plans?on_conflict=user_id,day", {"day":day,"items":items}, access(account))
