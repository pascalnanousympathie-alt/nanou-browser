"""Offline public-edition billing reference. NOT connected to hosted MCP.

Only a trusted server principal and a verified sandbox settlement may enter
this boundary. SQLite is for local development, not Render Free durability.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

FREE_MONTHLY_CREDITS = 1000
PRO_USD_CENTS = 500
PROVIDERS = frozenset({"MVOLA", "ORANGE_MONEY", "AIRTEL_MONEY", "BRED"})
_REQUEST = re.compile(r"[A-Za-z0-9._:-]{8,128}\Z")
_ACCOUNT = re.compile(r"[0-9a-f]{64}\Z")

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    sandbox_pro_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS quota_admins (
    email TEXT PRIMARY KEY,
    account_id TEXT UNIQUE REFERENCES accounts(account_id),
    valid_until INTEGER NOT NULL DEFAULT 0 CHECK (valid_until >= 0)
);
CREATE TABLE IF NOT EXISTS monthly_usage (
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    month TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (account_id, month)
);
CREATE TABLE IF NOT EXISTS sandbox_orders (
    reference TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    request_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    amount_mga INTEGER NOT NULL CHECK (amount_mga >= 300),
    created_at INTEGER NOT NULL,
    notification_digest TEXT,
    payment_reference TEXT UNIQUE,
    settled_at INTEGER,
    UNIQUE(account_id, request_key)
);
CREATE TABLE IF NOT EXISTS sandbox_checkout_attempts (
    reference TEXT PRIMARY KEY REFERENCES sandbox_orders(reference),
    claimed_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sandbox_verified_callbacks (
    reference TEXT PRIMARY KEY REFERENCES sandbox_orders(reference),
    received_at INTEGER NOT NULL
);
"""


def account_id(issuer: str, subject: str) -> str:
    """Call only after issuer/subject have been authenticated, never from tool args."""
    for value in (issuer, subject):
        if not isinstance(value, str) or not 1 <= len(value) <= 1024 or any(
            ord(c) <= 32 or ord(c) == 127 for c in value
        ):
            raise ValueError("Invalid authenticated identity.")
    return hashlib.sha256((issuer + "\0" + subject).encode()).hexdigest()


def _time(now: datetime) -> tuple[int, str]:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("A timezone-aware clock is required.")
    utc = now.astimezone(timezone.utc)
    return int(utc.timestamp()), utc.strftime("%Y-%m")


def _account(value: str) -> str:
    if not isinstance(value, str) or not _ACCOUNT.fullmatch(value):
        raise ValueError("Invalid account identifier.")
    return value


def _admin_email(value):
    # Match exact normalized addresses only: no alias, dot or plus rewriting.
    if not isinstance(value, str) or not value.isascii() or len(value) > 254:
        return None
    value = value.lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+-]{0,63}@[a-z0-9][a-z0-9.-]{0,188}[a-z0-9]", value):
        return None
    return value


def _digest(value: str) -> str:
    if not isinstance(value, str) or not 16 <= len(value) <= 128:
        raise ValueError("Invalid notification token.")
    return hashlib.sha256(value.encode()).hexdigest()


class SandboxLedger:
    """Durable local transactions for synthetic/sandbox testing only."""

    def __init__(self, path: Path, *, pro_price_mga: int):
        if type(pro_price_mga) is not int or not 300 <= pro_price_mga <= 10**8:
            raise ValueError("An explicit server-side MGA price is required.")
        if str(path) == ":memory:":
            raise ValueError("Use a dedicated on-disk development database.")
        self.path = Path(path)
        self.pro_price_mga = pro_price_mga
        with self._connection() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _ensure_account(db, owner):
        db.execute("INSERT INTO accounts(account_id) VALUES (?) ON CONFLICT(account_id) DO NOTHING", (owner,))

    def sync_quota_admin(self, owner, verified_email, token_expires, now):
        """Internal trusted OAuth path only; never expose as an MCP tool.

        An allowlisted email is bound once to a verified issuer/subject hash.
        The short lease cannot outlive the verified token. Changing email or
        losing the verified claim revokes the lease, not the identity binding.
        A different subject cannot take over an already bound address.
        """
        owner = _account(owner)
        stamp, _ = _time(now)
        email = _admin_email(verified_email)
        valid = (email is not None and type(token_expires) is int
                 and stamp < token_expires <= stamp + 3600)
        with self._transaction() as db:
            bound = db.execute("SELECT email FROM quota_admins WHERE account_id=?", (owner,)).fetchone()
            if not valid or (bound and bound[0] != email):
                if bound:
                    db.execute("UPDATE quota_admins SET valid_until=0 WHERE account_id=?", (owner,))
                return False
            row = db.execute("SELECT account_id FROM quota_admins WHERE email=?", (email,)).fetchone()
            if row is None or row[0] not in (None, owner):
                return False
            self._ensure_account(db, owner)
            db.execute("""UPDATE quota_admins SET account_id=?,valid_until=?
                       WHERE email=? AND (account_id IS NULL OR account_id=?)""",
                       (owner, min(token_expires, stamp + 900), email, owner))
            return True

    @staticmethod
    def _state(db, owner, stamp, month):
        account = db.execute(
            "SELECT sandbox_pro_until FROM accounts WHERE account_id=?", (owner,)
        ).fetchone()
        usage = db.execute(
            "SELECT used FROM monthly_usage WHERE account_id=? AND month=?", (owner, month)
        ).fetchone()
        admin = bool(db.execute(
            "SELECT 1 FROM quota_admins WHERE account_id=? AND valid_until>?", (owner, stamp)
        ).fetchone())
        pro = bool(account and account[0] > stamp)
        unlimited = admin or pro
        used = usage[0] if usage else 0
        return {"sandbox": True, "plan": "admin" if admin else "pro" if pro else "free", "month": month,
                "used": used, "remaining": None if unlimited else max(0, FREE_MONTHLY_CREDITS-used),
                "limit": None if unlimited else FREE_MONTHLY_CREDITS,
                "pro_until": account[0] if account else 0}

    def usage(self, owner: str, now: datetime) -> dict:
        owner = _account(owner)
        stamp, month = _time(now)
        with self._transaction() as db:
            return self._state(db, owner, stamp, month)

    def _consume_in_transaction(self, db, owner, stamp, month):
        """Internal only: reserve credit in an already-held ledger transaction."""
        self._ensure_account(db, owner)
        state = self._state(db, owner, stamp, month)
        if state["plan"] == "free" and state["remaining"] == 0:
            return {**state, "allowed": False}
        db.execute("""INSERT INTO monthly_usage(account_id,month,used) VALUES (?,?,1)
                   ON CONFLICT(account_id,month) DO UPDATE SET used=monthly_usage.used+1""", (owner, month))
        return {**self._state(db, owner, stamp, month), "allowed": True}

    def consume(self, owner: str, now: datetime) -> dict:
        """Reserve one attempted billable action atomically, before execution."""
        owner = _account(owner)
        stamp, month = _time(now)
        with self._transaction() as db:
            return self._consume_in_transaction(db, owner, stamp, month)

    def create_intent(self, owner: str, request_key: str, provider: str, now: datetime) -> dict:
        """Create a local quote; never creates a merchant payment or returns a pay URL."""
        owner = _account(owner)
        stamp, _ = _time(now)
        if not isinstance(request_key, str) or not _REQUEST.fullmatch(request_key) or not isinstance(provider, str) or provider not in PROVIDERS:
            raise ValueError("Invalid checkout request.")
        with self._transaction() as db:
            self._ensure_account(db, owner)
            existing = db.execute(
                "SELECT reference,provider,amount_mga FROM sandbox_orders WHERE account_id=? AND request_key=?",
                (owner, request_key),
            ).fetchone()
            if existing:
                if existing["provider"] != provider:
                    raise ValueError("Idempotency key already belongs to a different provider.")
                return {"reference": existing["reference"], "provider": provider,
                        "amount_mga": existing["amount_mga"], "currency": "MGA", "sandbox": True}
            reference = "NB-" + str(uuid4())
            db.execute("""INSERT INTO sandbox_orders
                       (reference,account_id,request_key,provider,amount_mga,created_at)
                       VALUES (?,?,?,?,?,?)""",
                       (reference, owner, request_key, provider, self.pro_price_mga, stamp))
            return {"reference": reference, "provider": provider, "amount_mga": self.pro_price_mga,
                    "currency": "MGA", "sandbox": True}

    def claim_sandbox_checkout(self, owner: str, reference: str, now: datetime) -> dict:
        """Reserve a single provider POST durably; ambiguous failures need read-back."""
        owner = _account(owner)
        stamp, _ = _time(now)
        with self._transaction() as db:
            order = db.execute(
                "SELECT * FROM sandbox_orders WHERE reference=? AND account_id=?", (reference, owner)
            ).fetchone()
            if not order or order["notification_digest"] or order["settled_at"] is not None:
                raise ValueError("Checkout unavailable.")
            existing = db.execute(
                "SELECT 1 FROM sandbox_checkout_attempts WHERE reference=?", (reference,)
            ).fetchone()
            if existing:
                raise ValueError("Checkout already attempted; reconcile by read-back.")
            db.execute("INSERT INTO sandbox_checkout_attempts VALUES (?,?)", (reference, stamp))
            return {"reference": reference, "provider": order["provider"],
                    "amount_mga": order["amount_mga"], "currency": "MGA", "sandbox": True}

    def bind_sandbox_readback(self, owner: str, reference: str, data: dict) -> None:
        """Internal: bind token only from independently authenticated Papi read-back."""
        owner = _account(owner)
        with self._transaction() as db:
            order = db.execute(
                "SELECT * FROM sandbox_orders WHERE reference=? AND account_id=?", (reference, owner)
            ).fetchone()
            if not order or not isinstance(data, dict) or (
                data.get("isTestMode") is not True
                or data.get("merchantPaymentReference") != reference
                or type(data.get("amount")) is not int or data["amount"] != order["amount_mga"]
                or data.get("currency") != "MGA"
                or data.get("paymentMethod") not in (None, order["provider"])
                or data.get("linkStatus") != "ACTIVE"
                or data.get("paymentStatus") not in (None, "PENDING")
            ):
                raise ValueError("Sandbox checkout read-back mismatch.")
            digest = _digest(data.get("notificationToken"))
            if order["notification_digest"] and order["notification_digest"] != digest:
                raise ValueError("Checkout token cannot be replaced.")
            db.execute("UPDATE sandbox_orders SET notification_digest=? WHERE reference=?", (digest, reference))

    def settle_verified_sandbox(self, callback: dict, readback: dict, now: datetime) -> dict:
        """Internal only. Caller MUST first verify raw webhook HMAC and obtain read-back
        over an authenticated provider channel. Never call with request-provided read-back.
        """
        stamp, month = _time(now)
        if not isinstance(callback, dict) or not isinstance(readback, dict):
            raise ValueError("Invalid sandbox settlement.")
        reference = callback.get("merchantPaymentReference")
        payment_ref = callback.get("paymentReference")
        if not isinstance(reference, str) or not isinstance(payment_ref, str) or not _REQUEST.fullmatch(payment_ref):
            raise ValueError("Invalid payment reference.")
        with self._transaction() as db:
            order = db.execute("SELECT * FROM sandbox_orders WHERE reference=?", (reference,)).fetchone()
            if not order or not order["notification_digest"]:
                raise ValueError("Unknown or unbound checkout.")
            if (
                readback.get("isTestMode") is not True or readback.get("linkStatus") != "PAID"
                or callback.get("paymentStatus") != "SUCCESS" or readback.get("paymentStatus") != "SUCCESS"
                or readback.get("papiPaymentReference") != payment_ref
                or readback.get("merchantPaymentReference") != reference
                or callback.get("currency") != "MGA" or readback.get("currency") != "MGA"
                or type(callback.get("amount")) is not int or callback["amount"] != order["amount_mga"]
                or type(readback.get("amount")) is not int or readback["amount"] != order["amount_mga"]
                or callback.get("paymentMethod") != order["provider"] or readback.get("paymentMethod") != order["provider"]
                or type(callback.get("fee")) is not int or not 0 <= callback["fee"] <= order["amount_mga"]
                or _digest(callback.get("notificationToken")) != order["notification_digest"]
                or _digest(readback.get("notificationToken")) != order["notification_digest"]
            ):
                raise ValueError("Sandbox settlement mismatch.")
            result = self._settle_order(db, order, payment_ref, stamp, month)
            # A provider GET recovery must never create this signed-path marker.
            db.execute("""INSERT INTO sandbox_verified_callbacks(reference,received_at)
                       VALUES (?,?) ON CONFLICT(reference) DO NOTHING""", (reference, stamp))
            return result

    def _reconcile_authenticated_sandbox(self, owner, reference, readback, now):
        """Offline sandbox recovery only, with trusted authenticated provider data.

        Never dispatch this method from request arguments. The public callback
        path must still verify the provider signature and all callback fields.
        """
        owner = _account(owner)
        stamp, month = _time(now)
        if not isinstance(readback, dict) or not isinstance(reference, str):
            raise ValueError("Invalid sandbox read-back.")
        payment_ref = readback.get("papiPaymentReference")
        if not isinstance(payment_ref, str) or not _REQUEST.fullmatch(payment_ref):
            raise ValueError("Invalid payment reference.")
        with self._transaction() as db:
            order = db.execute(
                "SELECT * FROM sandbox_orders WHERE reference=? AND account_id=?",
                (reference, owner),
            ).fetchone()
            claim = db.execute(
                "SELECT 1 FROM sandbox_checkout_attempts WHERE reference=?", (reference,)
            ).fetchone()
            if not order or not claim or not order["notification_digest"]:
                raise ValueError("Unknown or unbound sandbox checkout.")
            if (readback.get("isTestMode") is not True
                    or readback.get("merchantPaymentReference") != reference
                    or readback.get("linkStatus") != "PAID"
                    or readback.get("paymentStatus") != "SUCCESS"
                    or readback.get("currency") != "MGA"
                    or readback.get("paymentMethod") != order["provider"]
                    or type(readback.get("amount")) is not int
                    or readback["amount"] != order["amount_mga"]
                    or _digest(readback.get("notificationToken")) != order["notification_digest"]):
                raise ValueError("Sandbox read-back settlement mismatch.")
            return self._settle_order(db, order, payment_ref, stamp, month)

    def _settle_order(self, db, order, payment_ref, stamp, month):
        """Shared atomic idempotent finalization after independent verification."""
        reference = order["reference"]
        owner = order["account_id"]
        if order["settled_at"] is not None:
            if order["payment_reference"] != payment_ref:
                raise ValueError("Settled checkout cannot change payment reference.")
            return {"duplicate": True, **self._state(db, owner, stamp, month)}
        other = db.execute("SELECT reference FROM sandbox_orders WHERE payment_reference=?", (payment_ref,)).fetchone()
        if other:
            raise ValueError("Payment reference already used.")
        previous = db.execute("SELECT sandbox_pro_until FROM accounts WHERE account_id=?", (owner,)).fetchone()[0]
        # Development convention: 30 days per verified sandbox purchase.
        # A production recurring calendar contract requires separate approval.
        expires = max(stamp, previous) + int(timedelta(days=30).total_seconds())
        db.execute("UPDATE accounts SET sandbox_pro_until=? WHERE account_id=?", (expires, owner))
        db.execute("UPDATE sandbox_orders SET payment_reference=?,settled_at=? WHERE reference=?",
                   (payment_ref, stamp, reference))
        return {"duplicate": False, **self._state(db, owner, stamp, month)}
