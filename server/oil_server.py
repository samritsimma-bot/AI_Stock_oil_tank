"""OIL STOCK AI plant server.

Polls the ADAM-6017 over Modbus TCP, stores readings in PostgreSQL (or SQLite) and
serves index.html plus the JSON API the dashboard calls. Python 3.8+. PostgreSQL needs
the psycopg package; everything else is the standard library.
"""
import argparse
import collections
import contextlib
import getpass
import hashlib
import hmac
import itertools
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import struct
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_HTML = os.path.join(os.path.dirname(HERE), 'index.html')
TANK_IDS = ['axle', 'gearbox', 'coolant']
DEFAULT_TANK = {'caps': [15000, 15000, 15000], 'low': [25, 25, 25], 'critical': [12, 12, 12],
                'high': [95, 95, 95], 'use': [440, 350, 560], 'lead': [5, 5, 5]}
STALE_S = 15
EVENT_CONFIRM_POLLS = 6
SESSION_TTL_S = 12 * 3600
MAX_BODY = 64 * 1024
OUTBOX_MAX = 20000  # about 2 weeks of minute rows held in memory during a database outage
PBKDF2_ITERATIONS = 240000
HEX_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')


def log(msg):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), msg, flush=True)


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts is not None else None


def load_config(path):
    with open(path, encoding='utf-8') as f:
        cfg = json.load(f)
    tanks = cfg['tanks']
    if [t['id'] for t in tanks] != TANK_IDS:
        raise SystemExit('config.json: tanks must be listed in order %s' % TANK_IDS)
    for t in tanks:
        if float(t['liters_per_count']) == 0:
            raise SystemExit('config.json: liters_per_count must not be 0 (%s)' % t['id'])
    return cfg


# ---------------------------------------------------------------- database
#
# Two backends share one interface. Queries are written once with "?" placeholders;
# the PostgreSQL connection rewrites them to "%s". Times are stored as Unix seconds
# (BIGINT) in both, and PostgreSQL also gets v_* views with real timestamps for
# pgAdmin, Power BI or Grafana.

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS readings(
  ts INTEGER PRIMARY KEY,
  axle_l REAL NOT NULL, gearbox_l REAL NOT NULL, coolant_l REAL NOT NULL,
  n INTEGER NOT NULL CHECK(n > 0));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  tank_id INTEGER NOT NULL CHECK(tank_id BETWEEN 1 AND 3),
  state TEXT NOT NULL CHECK(state IN ('normal','low','critical','high')),
  level REAL NOT NULL,
  delivery TEXT,
  acknowledged_at INTEGER, acknowledged_by TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts);
CREATE TABLE IF NOT EXISTS users(
  username TEXT PRIMARY KEY, salt BLOB NOT NULL, hash BLOB NOT NULL, iterations INTEGER NOT NULL);
"""

PG_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS readings(
         ts BIGINT PRIMARY KEY,
         axle_l DOUBLE PRECISION NOT NULL, gearbox_l DOUBLE PRECISION NOT NULL,
         coolant_l DOUBLE PRECISION NOT NULL,
         n INTEGER NOT NULL CHECK (n > 0))""",
    "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS events(
         id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
         ts BIGINT NOT NULL,
         tank_id SMALLINT NOT NULL CHECK (tank_id BETWEEN 1 AND 3),
         state TEXT NOT NULL CHECK (state IN ('normal','low','critical','high')),
         level DOUBLE PRECISION NOT NULL,
         delivery TEXT,
         acknowledged_at BIGINT, acknowledged_by TEXT, note TEXT)""",
    "CREATE INDEX IF NOT EXISTS events_ts ON events(ts)",
    """CREATE TABLE IF NOT EXISTS audit(
         id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
         ts BIGINT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT)""",
    "CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts)",
    """CREATE TABLE IF NOT EXISTS users(
         username TEXT PRIMARY KEY, salt BYTEA NOT NULL, hash BYTEA NOT NULL,
         iterations INTEGER NOT NULL)""",
    """CREATE OR REPLACE VIEW v_readings AS
         SELECT to_timestamp(ts) AS time, axle_l, gearbox_l, coolant_l, n FROM readings""",
    """CREATE OR REPLACE VIEW v_events AS
         SELECT id, to_timestamp(ts) AS time, tank_id,
                (ARRAY['axle','gearbox','coolant'])[tank_id] AS tank, state, level, delivery,
                to_timestamp(acknowledged_at) AS acknowledged_time, acknowledged_by, note
         FROM events""",
    """CREATE OR REPLACE VIEW v_audit AS
         SELECT id, to_timestamp(ts) AS time, actor, action, detail FROM audit""",
]


class DatabaseError(Exception):
    """The database could not be reached or rejected a statement.

    bad_data is True when the statement itself was rejected (constraint, bad value),
    False for outages such as a refused connection or a lost server.
    """

    def __init__(self, msg, bad_data=False):
        super().__init__(msg)
        self.bad_data = bad_data


class _Conn:
    """Thin wrapper so both drivers take "?" placeholders and return dict-like rows."""

    def __init__(self, raw, paramstyle):
        self.raw = raw
        self.pg = paramstyle == 'format'

    def execute(self, sql, params=()):
        if self.pg:
            if '%' in sql:
                raise ValueError('literal % is not allowed in queries')
            sql = sql.replace('?', '%s')
        return self.raw.execute(sql, params)


class Database:
    kind = 'base'

    def __init__(self):
        self._ready = False
        self._ready_lock = threading.Lock()

    def describe(self):
        raise NotImplementedError

    def _open(self):
        raise NotImplementedError

    def _create_schema(self, conn):
        raise NotImplementedError

    def _driver_module(self):
        raise NotImplementedError

    def _driver_errors(self):
        return (self._driver_module().Error,)

    @contextlib.contextmanager
    def connect(self):
        """Yield a connection; commit on success, roll back on error, always close.

        Driver errors are re-raised as DatabaseError so callers need one except clause.
        """
        try:
            raw = self._open()
        except self._driver_errors() as e:
            raise self._wrap(e) from e
        try:
            conn = _Conn(raw, 'format' if self.kind == 'postgresql' else 'qmark')
            if not self._ready:
                with self._ready_lock:
                    if not self._ready:
                        self._create_schema(conn)
                        raw.commit()
                        self._ready = True
            yield conn
            raw.commit()
        except self._driver_errors() as e:
            self._rollback(raw)
            raise self._wrap(e) from e
        except BaseException:
            self._rollback(raw)
            raise
        finally:
            raw.close()

    def _wrap(self, e):
        mod = self._driver_module()
        bad = isinstance(e, (mod.IntegrityError, mod.DataError))
        return DatabaseError(str(e).strip() or e.__class__.__name__, bad_data=bad)

    def _rollback(self, raw):
        try:
            raw.rollback()
        except self._driver_errors():
            pass  # connection already broken; close() below discards it

    def get_setting(self, key, default):
        with self.connect() as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    def set_setting(self, key, value):
        with self.connect() as db:
            db.execute('INSERT INTO settings(key,value) VALUES(?,?) '
                       'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, json.dumps(value)))

    def audit(self, actor, action, detail=None):
        with self.connect() as db:
            db.execute('INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)',
                       (int(time.time()), actor, action, json.dumps(detail, ensure_ascii=False)))


class SqliteDatabase(Database):
    kind = 'sqlite'

    def __init__(self, path):
        super().__init__()
        self.path = path

    def describe(self):
        return 'SQLite %s' % self.path

    def _driver_module(self):
        return sqlite3

    def _open(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _create_schema(self, conn):
        conn.raw.execute('PRAGMA journal_mode=WAL')
        conn.raw.executescript(SQLITE_SCHEMA)


class PostgresDatabase(Database):
    kind = 'postgresql'

    def __init__(self, settings):
        super().__init__()
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError:
            raise SystemExit('PostgreSQL needs the psycopg package. Run install.bat, or:\n'
                             '  python -m pip install "psycopg[binary]"')
        self.psycopg, self.dict_row = psycopg, dict_row
        self.host = settings.get('host', '127.0.0.1')
        self.port = int(settings.get('port', 5432))
        self.dbname = settings.get('dbname', 'oil_stock')
        self.user = settings.get('user', 'oil_ai')
        self.schema = settings.get('schema', 'oil_ai')
        if not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', self.schema):
            raise SystemExit('config.json: database.schema must be lowercase letters, digits, _')

    def describe(self):
        return 'PostgreSQL %s@%s:%d/%s (schema %s)' % (self.user, self.host, self.port, self.dbname, self.schema)

    def _driver_module(self):
        return self.psycopg

    def _open(self):
        # The password comes from PGPASSWORD (server/.env) or the user's pgpass file.
        return self.psycopg.connect(
            host=self.host, port=self.port, dbname=self.dbname, user=self.user,
            connect_timeout=5, application_name='oil_stock_ai', row_factory=self.dict_row,
            options='-c search_path=%s' % self.schema)

    def _create_schema(self, conn):
        conn.raw.execute('CREATE SCHEMA IF NOT EXISTS %s' % self.schema)
        for stmt in PG_SCHEMA:
            conn.raw.execute(stmt)


def open_database(cfg):
    d = cfg.get('database', 'oil_stock.db')
    if isinstance(d, str):
        d = {'type': 'sqlite', 'path': d}
    kind = d.get('type', 'sqlite')
    if kind == 'sqlite':
        path = d.get('path', 'oil_stock.db')
        return SqliteDatabase(path if os.path.isabs(path) else os.path.join(HERE, path))
    if kind == 'postgresql':
        return PostgresDatabase(d)
    raise SystemExit('config.json: database.type must be "postgresql" or "sqlite"')


def load_env_file(path):
    """Load KEY=VALUE lines into os.environ without overriding variables already set."""
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


# ---------------------------------------------------------------- modbus

class ModbusError(Exception):
    pass


def _recv_exact(sock, n):
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ModbusError('device closed the connection')
        buf += chunk
    return buf


def read_holding_registers(host, port, unit, start, count, timeout):
    tid = secrets.randbelow(0xFFFF) + 1
    request = struct.pack('>HHHBBHH', tid, 0, 6, unit, 3, start, count)
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request)
        rtid, proto, length, _unit = struct.unpack('>HHHB', _recv_exact(sock, 7))
        if rtid != tid or proto != 0 or not 2 <= length <= 260:
            raise ModbusError('invalid Modbus header from device')
        body = _recv_exact(sock, length - 1)
    if body[0] == 0x83:
        raise ModbusError('device returned Modbus exception %d' % body[1])
    if body[0] != 3 or body[1] != count * 2 or len(body) != 2 + count * 2:
        raise ModbusError('unexpected Modbus response')
    return list(struct.unpack('>%dH' % count, body[2:]))


def raw_to_liters(raw, tank_cfg):
    return (raw - float(tank_cfg['raw_at_zero'])) * float(tank_cfg['liters_per_count'])


def read_tanks(cfg, caps):
    """Return (raws, liters) or raise ModbusError/OSError/ValueError."""
    mb, tanks = cfg['modbus'], cfg['tanks']
    regs = [int(t['register']) for t in tanks]
    first = min(regs)
    values = read_holding_registers(mb['host'], int(mb['port']), int(mb['unit']), first,
                                    max(regs) - first + 1, float(mb['timeout_s']))
    raws = [values[r - first] for r in regs]
    liters = []
    for i, (raw, t) in enumerate(zip(raws, tanks)):
        lt = raw_to_liters(raw, t)
        cap = caps[i]
        if lt < -0.05 * cap or lt > 1.05 * cap:
            raise ValueError('%s: raw %d gives %.0f L, outside 0-%d L (check wiring / 4-20mA signal)'
                             % (t['id'], raw, lt, cap))
        liters.append(min(max(lt, 0.0), cap))
    return raws, liters


# ---------------------------------------------------------------- shared state + poller

def tank_state(pct, s, i):
    if pct <= s['critical'][i]:
        return 'critical'
    if pct <= s['low'][i]:
        return 'low'
    if pct >= s['high'][i]:
        return 'high'
    return 'normal'


class App:
    def __init__(self, cfg, db):
        self.cfg = cfg
        self.db = db
        self.lock = threading.Lock()
        self.tank = json.loads(json.dumps(DEFAULT_TANK))
        self.loaded = False
        self.latest = None
        self.modbus_ok_ts = None
        self.modbus_error = 'not polled yet'
        self.db_error = None
        self.bucket = None
        self.bucket_sum = [0.0, 0.0, 0.0]
        self.bucket_n = 0
        self.committed = [None, None, None]
        self.pending = [(None, 0)] * 3
        self.outbox = collections.deque()  # (sql, params) not yet written to the database
        self.sessions = {}
        self.stop = threading.Event()
        self.load_state()

    def load_state(self):
        """Read tank settings and last event states. Retried by the poller until it works."""
        try:
            tank = self.db.get_setting('tank', DEFAULT_TANK)
            committed = self._last_event_states()
        except DatabaseError as e:
            self.note_db_error(e)
            return
        with self.lock:
            self.tank = tank
            self.committed = committed
            self.loaded = True
        self.note_db_ok()

    def note_db_error(self, e):
        msg = str(e).splitlines()[0] if str(e) else e.__class__.__name__
        with self.lock:
            changed = msg != self.db_error
            self.db_error = msg
        if changed:
            log('Database error: %s (readings are kept in memory and saved when it is back)' % msg)

    def note_db_ok(self):
        with self.lock:
            was = self.db_error
            self.db_error = None
        if was:
            log('Database OK again')

    def save(self, sql, params):
        """Queue a write and flush the queue. A database outage never loses or blocks readings."""
        self.outbox.append((sql, params))
        while len(self.outbox) > OUTBOX_MAX:
            self.outbox.popleft()
            log('Outbox full: dropped the oldest unsaved row')
        self.flush_outbox()

    def flush_outbox(self):
        # Only the poller thread touches the outbox. Rows leave it only after their
        # transaction committed, so a failed commit never loses a reading.
        while self.outbox:
            batch = list(itertools.islice(self.outbox, 500))
            try:
                self._write(batch)
            except DatabaseError as e:
                if not e.bad_data:
                    self.note_db_error(e)  # outage: keep everything, retry next poll
                    return
                # A row the database rejects would block the queue forever: find and drop it.
                batch = batch[:1]
                try:
                    self._write(batch)
                except DatabaseError as e1:
                    if not e1.bad_data:
                        self.note_db_error(e1)
                        return
                    log('Dropped a row the database rejected: %s %r (%s)' % (batch[0][0], batch[0][1], e1))
            for _ in batch:
                self.outbox.popleft()
        self.note_db_ok()

    def _write(self, rows):
        with self.db.connect() as db:
            for sql, params in rows:
                db.execute(sql, params)

    def _last_event_states(self):
        with self.db.connect() as db:
            rows = db.execute('SELECT tank_id, state FROM events WHERE id IN '
                              '(SELECT MAX(id) FROM events GROUP BY tank_id)').fetchall()
        states = [None, None, None]
        for r in rows:
            states[r['tank_id'] - 1] = r['state']
        return states

    def caps(self):
        with self.lock:
            return list(self.tank['caps'])

    # ---- polling
    def poll_forever(self):
        interval = float(self.cfg['modbus']['poll_s'])
        while not self.stop.is_set():
            started = time.time()
            try:
                if not self.loaded:
                    self.load_state()
                self.poll_once()
                self.flush_outbox()
            except Exception:
                # Never let one bad poll kill the poller thread.
                log('ERROR in poller\n%s' % traceback.format_exc())
            self.stop.wait(max(0.5, interval - (time.time() - started)))
        self.flush_bucket()
        self.flush_outbox()
        if self.outbox:
            log('Stopping with %d rows not saved (database offline)' % len(self.outbox))

    def poll_once(self):
        try:
            raws, liters = read_tanks(self.cfg, self.caps())
        except (OSError, ModbusError, ValueError) as e:
            msg = str(e) or e.__class__.__name__
            with self.lock:
                changed = msg != self.modbus_error
                self.modbus_error = msg
            if changed:
                log('ADAM read failed: %s' % msg)
            return
        now = time.time()
        with self.lock:
            if self.modbus_error:
                log('ADAM read OK: raw=%s liters=%s' % (raws, [round(x) for x in liters]))
            self.latest = {'ts': now, 'raws': raws, 'liters': liters}
            self.modbus_ok_ts = now
            self.modbus_error = None
        self.accumulate(now, liters)
        self.check_events(now, liters)

    def accumulate(self, now, liters):
        bucket = int(now // 60) * 60
        if self.bucket is not None and bucket != self.bucket:
            self.flush_bucket()
        if self.bucket != bucket:
            self.bucket, self.bucket_sum, self.bucket_n = bucket, [0.0, 0.0, 0.0], 0
        self.bucket_sum = [a + b for a, b in zip(self.bucket_sum, liters)]
        self.bucket_n += 1

    def flush_bucket(self):
        if self.bucket is None or not self.bucket_n:
            return
        n = self.bucket_n
        avg = [s / n for s in self.bucket_sum]
        self.bucket_n = 0
        self.save('INSERT INTO readings(ts,axle_l,gearbox_l,coolant_l,n) VALUES(?,?,?,?,?) '
                  'ON CONFLICT(ts) DO UPDATE SET axle_l=excluded.axle_l, gearbox_l=excluded.gearbox_l, '
                  'coolant_l=excluded.coolant_l, n=excluded.n',
                  (self.bucket, avg[0], avg[1], avg[2], n))

    def check_events(self, now, liters):
        if not self.loaded:
            return  # last states unknown until the database answers; avoid duplicate events
        with self.lock:
            s = {k: list(v) for k, v in self.tank.items()}
        for i, lt in enumerate(liters):
            pct = lt / s['caps'][i] * 100
            state = tank_state(pct, s, i)
            cand, count = self.pending[i]
            count = count + 1 if cand == state else 1
            self.pending[i] = (state, count)
            if count < EVENT_CONFIRM_POLLS or state == self.committed[i]:
                continue
            first = self.committed[i] is None
            self.committed[i] = state
            if first and state == 'normal':
                continue
            log('Tank %s -> %s (%.1f%%)' % (TANK_IDS[i], state, pct))
            self.save('INSERT INTO events(ts,tank_id,state,level) VALUES(?,?,?,?)',
                      (int(now), i + 1, state, round(pct, 2)))

    # ---- views
    def latest_payload(self):
        with self.lock:
            latest, err, caps = self.latest, self.modbus_error, list(self.tank['caps'])
        if latest is None or time.time() - latest['ts'] > STALE_S:
            return None, 'ADAM not responding: %s' % (err or 'no recent reading')
        out = {'ok': True, 'timestamp': iso(latest['ts'])}
        for i, k in enumerate(TANK_IDS):
            out[k + '_percent'] = round(min(max(latest['liters'][i] / caps[i] * 100, 0), 100), 2)
            out[k + '_liters'] = round(latest['liters'][i], 1)
            out[k + '_raw'] = latest['raws'][i]
        return out, None

    # ---- auth
    def new_session(self, user):
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = time.time()
            self.sessions = {t: v for t, v in self.sessions.items() if v[1] > now}
            self.sessions[token] = (user, now + SESSION_TTL_S)
        return token

    def session_user(self, token):
        if not token:
            return None
        with self.lock:
            v = self.sessions.get(token)
        return v[0] if v and v[1] > time.time() else None

    def end_session(self, token):
        with self.lock:
            self.sessions.pop(token, None)


def hash_password(password, salt, iterations):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)


def check_login(db, username, password):
    with db.connect() as c:
        row = c.execute('SELECT salt, hash, iterations FROM users WHERE username=?', (username,)).fetchone()
        any_user = row is not None or c.execute('SELECT 1 FROM users LIMIT 1').fetchone() is not None
    if not any_user:
        return 'No user yet. On the server PC run: python oil_server.py --set-password admin'
    if row is None or not hmac.compare_digest(hash_password(password, row['salt'], row['iterations']), row['hash']):
        return 'Wrong username or password'
    return None


# ---------------------------------------------------------------- validation

def _num_list(o, key, integer=False):
    v = o.get(key)
    if not isinstance(v, list) or len(v) != 3:
        raise ValueError('%s must be a list of 3 numbers' % key)
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
            raise ValueError('%s must contain numbers >= 0' % key)
        if integer and int(x) != x:
            raise ValueError('%s must contain whole numbers' % key)
        out.append(int(x) if integer else float(x))
    return out


def validate_tank(o):
    if not isinstance(o, dict):
        raise ValueError('settings must be an object')
    s = {k: _num_list(o, k) for k in ('caps', 'low', 'critical', 'high', 'use')}
    s['lead'] = _num_list(o, 'lead', integer=True)
    for i in range(3):
        if s['caps'][i] <= 0:
            raise ValueError('capacity must be > 0')
        if not s['critical'][i] < s['low'][i] < s['high'][i] <= 100:
            raise ValueError('limits must satisfy critical < low < high <= 100')
        if s['lead'][i] > 60:
            raise ValueError('lead time must be 0-60 days')
    colors = o.get('colors')
    if colors is not None:
        if not isinstance(colors, list) or len(colors) != 3 or not all(
                isinstance(c, str) and HEX_COLOR.match(c) for c in colors):
            raise ValueError('colors must be 3 hex colours like #1a2b3c')
        s['colors'] = colors
    return s


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = 'OilStockAI'
    sys_version = ''

    def log_message(self, fmt, *args):
        pass

    @property
    def app(self):
        return self.server.app

    def do_GET(self):
        self._dispatch('GET')

    def do_POST(self):
        self._dispatch('POST')

    def _dispatch(self, method):
        try:
            if (self.headers.get('Host') or '').lower() not in self.server.allowed_hosts:
                return self.send_json(403, {'ok': False, 'error': 'Open the dashboard at http://localhost:%d'
                                            % self.server.server_port})
            url = urlparse(self.path)
            path = url.path.rstrip('/') or '/'
            body = None
            if method == 'POST':
                if (self.headers.get('Content-Type') or '').split(';')[0].strip() != 'application/json':
                    return self.send_json(415, {'ok': False, 'error': 'JSON body required'})
                length = int(self.headers.get('Content-Length') or 0)
                if length > MAX_BODY:
                    return self.send_json(413, {'ok': False, 'error': 'body too large'})
                raw = self.rfile.read(length) if length else b'{}'
                try:
                    body = json.loads(raw.decode('utf-8'))
                except ValueError:
                    return self.send_json(400, {'ok': False, 'error': 'invalid JSON'})
            self.route(method, path, parse_qs(url.query), body)
        except DatabaseError as e:
            log('Database error on %s %s: %s' % (method, self.path, e))
            self.send_json(503, {'ok': False, 'error': 'Database offline. Check that PostgreSQL is running.'})
        except Exception:
            log('ERROR handling %s %s\n%s' % (method, self.path, traceback.format_exc()))
            self.send_json(500, {'ok': False, 'error': 'internal server error'})

    def route(self, method, path, query, body):
        if method == 'GET' and path in ('/', '/index.html'):
            return self.send_index()
        if not path.startswith('/api/'):
            return self.send_json(404, {'ok': False, 'error': 'not found'})
        if path.startswith('/api/line/'):
            return self.send_json(501, {'ok': False, 'error': 'LINE alerts are not configured on this server yet'})
        m = re.fullmatch(r'/api/plans/([0-2])', path)
        if method == 'POST' and m:
            return self.save_plan(int(m.group(1)), body)
        m = re.fullmatch(r'/api/events/(\d+)/ack', path)
        if method == 'POST' and m:
            return self.ack_event(int(m.group(1)), body)
        handler = {
            ('GET', '/api/health'): self.health,
            ('GET', '/api/latest'): self.latest,
            ('GET', '/api/history'): lambda: self.history(query),
            ('GET', '/api/plans'): self.plans,
            ('GET', '/api/events'): self.events,
            ('GET', '/api/audit'): self.audit_rows,
            ('GET', '/api/auth/status'): self.auth_status,
            ('POST', '/api/auth/login'): lambda: self.login(body),
            ('POST', '/api/auth/logout'): self.logout,
            ('GET', '/api/auth/tank'): self.get_tank,
            ('POST', '/api/auth/tank'): lambda: self.save_tank(body),
        }.get((method, path))
        if handler is None:
            return self.send_json(404, {'ok': False, 'error': 'not found'})
        return handler()

    # ---- responses
    def send_json(self, status, obj, cookie=None):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(data)

    def send_index(self):
        with open(INDEX_HTML, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(data)

    def token(self):
        c = SimpleCookie(self.headers.get('Cookie') or '')
        return c['oilsid'].value if 'oilsid' in c else None

    def user(self):
        return self.app.session_user(self.token())

    def require_user(self):
        u = self.user()
        if not u:
            self.send_json(401, {'ok': False, 'error': 'Login required'})
        return u

    # ---- endpoints
    def health(self):
        app = self.app
        try:
            with app.db.connect() as db:
                db.execute('SELECT 1').fetchone()
            db_ok, db_err = True, None
        except DatabaseError as e:
            db_ok, db_err = False, str(e).splitlines()[0] if str(e) else 'offline'
        with app.lock:
            ok_ts, err = app.modbus_ok_ts, app.modbus_error
        self.send_json(200, {
            'ok': True, 'database_online': db_ok, 'database_configured': True, 'database': app.db.kind,
            'database_error': db_err, 'unsaved_rows': len(app.outbox),
            'ingest_configured': False,
            'modbus_online': ok_ts is not None and time.time() - ok_ts <= STALE_S,
            'modbus_error': err, 'last_reading_at': iso(ok_ts), 'server_time': iso(time.time())})

    def latest(self):
        payload, err = self.app.latest_payload()
        if payload is None:
            return self.send_json(503, {'ok': False, 'error': err})
        self.send_json(200, payload)

    def history(self, query):
        try:
            hours = int((query.get('hours') or ['24'])[0])
        except ValueError:
            return self.send_json(400, {'ok': False, 'error': 'hours must be a whole number'})
        hours = min(max(hours, 1), 20000)
        since = int(time.time()) - hours * 3600
        caps = self.app.caps()
        with self.app.db.connect() as db:
            rows = db.execute('SELECT (ts/3600)*3600 AS h, AVG(axle_l) a, AVG(gearbox_l) g, AVG(coolant_l) c, '
                              'SUM(n) n FROM readings WHERE ts >= ? GROUP BY h ORDER BY h', (since,)).fetchall()
        out = []
        for r in rows:
            row = {'timestamp': iso(r['h']), 'n': r['n']}
            for i, (k, v) in enumerate(zip(TANK_IDS, (r['a'], r['g'], r['c']))):
                row[k + '_percent'] = round(min(max(v / caps[i] * 100, 0), 100), 2)
                row[k + '_liters'] = round(v, 1)
            out.append(row)
        self.send_json(200, {'ok': True, 'rows': out})

    def plans(self):
        self.send_json(200, {'ok': True, 'rows': self.app.db.get_setting('plans', [])})

    def save_plan(self, i, body):
        try:
            p = {k: body.get(k) for k in ('safety', 'order')} if isinstance(body, dict) else {}
            for k, v in p.items():
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1e7:
                    raise ValueError('%s must be a number between 0 and 10,000,000' % k)
        except ValueError as e:
            return self.send_json(400, {'ok': False, 'error': str(e)})
        plans = self.app.db.get_setting('plans', [])
        if len(plans) != 3:
            plans = [{'safety': 3, 'order': 0} for _ in range(3)]
        plans[i] = p
        self.app.db.set_setting('plans', plans)
        self.app.db.audit(self.user() or 'local', 'plan.save', {'tank': TANK_IDS[i], **p})
        self.send_json(200, {'ok': True})

    def events(self):
        with self.app.db.connect() as db:
            rows = db.execute('SELECT * FROM events ORDER BY id DESC LIMIT 200').fetchall()
        self.send_json(200, {'ok': True, 'rows': [{
            'id': r['id'], 'ts': iso(r['ts']), 'tank_id': r['tank_id'], 'state': r['state'], 'level': r['level'],
            'delivery': r['delivery'], 'acknowledged_at': iso(r['acknowledged_at']),
            'acknowledged_by': r['acknowledged_by'], 'note': r['note']} for r in rows]})

    def ack_event(self, event_id, body):
        user = self.require_user()
        if not user:
            return
        note = body.get('note') if isinstance(body, dict) else None
        if not isinstance(note, str) or not note.strip() or len(note) > 500:
            return self.send_json(400, {'ok': False, 'error': 'note must be 1-500 characters'})
        with self.app.db.connect() as db:
            cur = db.execute('UPDATE events SET acknowledged_at=?, acknowledged_by=?, note=? '
                             'WHERE id=? AND acknowledged_at IS NULL',
                             (int(time.time()), user, note.strip(), event_id))
            updated = cur.rowcount
        if updated == 0:
            return self.send_json(409, {'ok': False, 'error': 'event not found or already acknowledged'})
        self.app.db.audit(user, 'event.ack', {'id': event_id, 'note': note.strip()})
        self.send_json(200, {'ok': True})

    def audit_rows(self):
        with self.app.db.connect() as db:
            rows = db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 200').fetchall()
        self.send_json(200, {'ok': True, 'rows': [{
            'ts': iso(r['ts']), 'actor': r['actor'], 'action': r['action'],
            'detail': json.loads(r['detail']) if r['detail'] else None} for r in rows]})

    def auth_status(self):
        u = self.user()
        self.send_json(200, {'ok': True, 'authenticated': bool(u), 'user': u})

    def login(self, body):
        if not isinstance(body, dict):
            return self.send_json(400, {'ok': False, 'error': 'invalid request'})
        username = str(body.get('username') or '').strip()
        password = str(body.get('password') or '')
        err = check_login(self.app.db, username, password)
        if err:
            time.sleep(1)
            self.app.db.audit(username or '?', 'login.fail')
            return self.send_json(401, {'ok': False, 'error': err})
        token = self.app.new_session(username)
        self.app.db.audit(username, 'login')
        self.send_json(200, {'ok': True}, cookie='oilsid=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d'
                       % (token, SESSION_TTL_S))

    def logout(self):
        token = self.token()
        user = self.app.session_user(token)
        self.app.end_session(token)
        if user:
            self.app.db.audit(user, 'logout')
        self.send_json(200, {'ok': True}, cookie='oilsid=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0')

    def get_tank(self):
        with self.app.lock:
            settings = json.loads(json.dumps(self.app.tank))
        self.send_json(200, {'ok': True, 'settings': settings})

    def save_tank(self, body):
        user = self.require_user()
        if not user:
            return
        try:
            s = validate_tank(body)
        except ValueError as e:
            return self.send_json(400, {'ok': False, 'error': str(e)})
        self.app.db.set_setting('tank', s)
        with self.app.lock:
            self.app.tank = s
        self.app.db.audit(user, 'tank.save', s)
        self.send_json(200, {'ok': True})


# ---------------------------------------------------------------- cli

def set_password(db, username):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{3,32}', username):
        raise SystemExit('Username: 3-32 letters, digits, _ . -')
    pw = getpass.getpass('New password for %s: ' % username)
    if len(pw) < 8:
        raise SystemExit('Password must be at least 8 characters')
    if getpass.getpass('Repeat password: ') != pw:
        raise SystemExit('Passwords do not match')
    salt = secrets.token_bytes(16)
    with db.connect() as c:
        c.execute('INSERT INTO users(username,salt,hash,iterations) VALUES(?,?,?,?) '
                  'ON CONFLICT(username) DO UPDATE SET salt=excluded.salt, hash=excluded.hash, '
                  'iterations=excluded.iterations',
                  (username, salt, hash_password(pw, salt, PBKDF2_ITERATIONS), PBKDF2_ITERATIONS))
    db.audit(username, 'password.set')
    print('Password saved for %s' % username)


def test_modbus(cfg, db):
    try:
        caps = db.get_setting('tank', DEFAULT_TANK)['caps']
    except DatabaseError as e:
        print('(database offline, using default 15,000 L capacity: %s)' % str(e).splitlines()[0])
        caps = DEFAULT_TANK['caps']
    mb = cfg['modbus']
    print('Reading ADAM at %s:%s unit %s ...' % (mb['host'], mb['port'], mb['unit']))
    try:
        raws, liters = read_tanks(cfg, caps)
    except (OSError, ModbusError, ValueError) as e:
        print('FAILED: %s' % e)
        return 1
    for i, k in enumerate(TANK_IDS):
        print('%-8s raw=%5d  %8.0f L  %5.1f%%' % (k, raws[i], liters[i], liters[i] / caps[i] * 100))
    return 0


def write_env_value(path, key, value):
    """Set KEY=value in a .env file, keeping its other lines."""
    lines = []
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as f:
            lines = [ln.rstrip('\r\n') for ln in f]
    out, done = [], False
    for ln in lines:
        if ln.split('=', 1)[0].strip() == key:
            if not done:
                out.append('%s=%s' % (key, value))
                done = True
        else:
            out.append(ln)
    if not done:
        out.append('%s=%s' % (key, value))
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')


def setup_postgres(db, env_path):
    """Create the app's login role and database with an admin login, then the tables."""
    if db.kind != 'postgresql':
        raise SystemExit('config.json: set "database": {"type": "postgresql", ...} first')
    for name in (db.user, db.dbname):
        if not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', name):
            raise SystemExit('config.json: database user and dbname must be lowercase letters, digits, _')
    from psycopg import sql
    print('PostgreSQL at %s:%d' % (db.host, db.port))
    admin = input('Admin user [postgres]: ').strip() or 'postgres'
    admin_pw = getpass.getpass('Password for %s (set when PostgreSQL was installed): ' % admin)
    app_pw = os.environ.get('PGPASSWORD') or secrets.token_urlsafe(24)
    try:
        with db.psycopg.connect(host=db.host, port=db.port, dbname='postgres', user=admin,
                                password=admin_pw, connect_timeout=5, autocommit=True) as c:
            exists = c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (db.user,)).fetchone()
            verb = 'ALTER ROLE {} LOGIN PASSWORD {}' if exists else 'CREATE ROLE {} LOGIN PASSWORD {}'
            c.execute(sql.SQL(verb).format(sql.Identifier(db.user), sql.Literal(app_pw)))
            print('%s login role %s' % ('Updated' if exists else 'Created', db.user))
            if c.execute('SELECT 1 FROM pg_database WHERE datname=%s', (db.dbname,)).fetchone():
                print('Database %s already exists' % db.dbname)
            else:
                c.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                    sql.Identifier(db.dbname), sql.Identifier(db.user)))
                print('Created database %s (UTF8)' % db.dbname)
            c.execute(sql.SQL('GRANT CONNECT, CREATE ON DATABASE {} TO {}').format(
                sql.Identifier(db.dbname), sql.Identifier(db.user)))
    except db.psycopg.Error as e:
        raise SystemExit('FAILED: %s' % ((str(e).strip().splitlines() or [e.__class__.__name__])[0]))
    write_env_value(env_path, 'PGPASSWORD', app_pw)
    os.environ['PGPASSWORD'] = app_pw
    print('Saved the %s password in %s' % (db.user, env_path))
    try:
        with db.connect() as c:
            c.execute('SELECT 1').fetchone()
    except DatabaseError as e:
        raise SystemExit('Role and database are ready, but creating tables failed: %s' % e)
    print('Tables ready in schema %s. Done: run start_oil_ai.bat' % db.schema)
    return 0


class OilHTTPServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second copy bind the same port silently;
    # refuse instead so a double-started server fails loudly.
    allow_reuse_address = os.name != 'nt'


def main():
    ap = argparse.ArgumentParser(description='OIL STOCK AI plant server')
    ap.add_argument('--config', default=os.path.join(HERE, 'config.json'))
    ap.add_argument('--open', action='store_true', help='open the dashboard in the browser')
    ap.add_argument('--set-password', metavar='USER', help='create or change a login user')
    ap.add_argument('--test-modbus', action='store_true', help='read the ADAM once and exit')
    ap.add_argument('--setup-postgres', action='store_true',
                    help='create the PostgreSQL role, database and tables (asks for the admin password)')
    args = ap.parse_args()

    env_path = os.path.join(HERE, '.env')
    load_env_file(env_path)
    cfg = load_config(args.config)
    db = open_database(cfg)

    try:
        if args.setup_postgres:
            return setup_postgres(db, env_path)
        if args.set_password:
            return set_password(db, args.set_password)
    except DatabaseError as e:
        raise SystemExit('Database error: %s\nIs PostgreSQL running? For a new install run setup_postgres.bat' % e)
    if args.test_modbus:
        return test_modbus(cfg, db)

    app = App(cfg, db)
    poller = threading.Thread(target=app.poll_forever, name='modbus-poller', daemon=True)
    poller.start()

    bind, port = cfg['http']['bind'], int(cfg['http']['port'])
    try:
        server = OilHTTPServer((bind, port), Handler)
    except OSError as e:
        log('Cannot open port %d (%s). Is the server already running? Open %s'
            % (port, e, 'http://localhost:%d' % port))
        return 1
    server.daemon_threads = True
    server.app = app
    server.allowed_hosts = {'localhost:%d' % port, '127.0.0.1:%d' % port}
    server.allowed_hosts.update(h.lower() for h in cfg['http'].get('allowed_hosts', []))
    url = 'http://localhost:%d' % port
    log('OIL STOCK AI server on %s  (ADAM %s:%s, database %s)'
        % (url, cfg['modbus']['host'], cfg['modbus']['port'], db.describe()))
    if args.open:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        log('Stopping...')
        app.stop.set()
        poller.join(timeout=5)
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
