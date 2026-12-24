"""DEMO AUTO-TRADER (20 Oct 2026; 22 Oct: part = 1.0 -> one position with the take-profit; stop-to-entry uses each position's real fill; US500 added; 26 Oct: GBPUSD added; 6 Nov: BRENT added - reverses his earlier 6 Nov "signals only, EA is backtest only" instruction, per his explicit go-ahead later the same day). Copies the Signal Desk's trades onto the Capital.com DEMO account, every minute, inside loop.py.

How it works (one pass per minute, right after the desk engines ran):
  * reads docs/data.json (the desk's own trades for today, all markets)
  * NEW desk trade (status open, at most MAX_AGE_MIN old)  -> opens it on demo at market with the desk's stop.
      If the desk trade has a part-close level, it is opened as TWO positions: the "part" (desk part %) with a take-profit at the
      part-close level, and the "rest" with the same stop.
  * desk part done (half = true)                           -> part position closed (if the take-profit has not already done it)
  * desk stop changed (stop to entry, Nasdaq trail)        -> stop moved on every position of that trade
  * desk trade closed (stop / day end / day lock / reverse) -> every position of that trade closed
  * positions gone on Capital.com (their own stop/target)   -> marked closed here
  Desk trades older than MAX_AGE_MIN when first seen are NOT entered (no late entries at a worse price).

Safety: works ONLY on the demo server (CAPITAL_DEMO=1) and only when AUTOTRADE=1; touches ONLY positions it opened itself
(their deal ids are kept in autotrade_state.json); caps new positions per minute and open positions in total; any error is
logged and the desk carries on. 22 Oct fixes: risk limits from autotrade_config.json (open risk <= max_open_risk_pct of the
balance, daily_loss_pct stop, group_risk_aed for US100+US500, skip if lot rounding makes the risk > max_real_risk_x); (Silver removed
4 Nov - was grouped with GOLD)
an order is never sent twice (lost answer -> the position is found and adopted); lost state -> positions matching a desk row are
adopted; a watchdog closes everything past each market's day-end even with a feed error or when switched off. Sizes: AUTOTRADE_RISK_USD dollars lost if a FULL-size trade hits its first stop (1/3-size
trades risk one third)."""
import os, json, time, datetime as dt, requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, 'autotrade_state.json')
LOG_FILE = os.path.join(HERE, 'autotrade_log.json')
CLOSE_FILE = os.path.join(HERE, 'docs', 'close_log.json')   # 12 Dec: why each demo position closed (deal id -> reason), for the Activity tab; recording only
PORTAL = os.path.join(HERE, 'docs', 'data.json')
DEMO_BASE = 'https://demo-api-capital.backend-capital.com'
HOLIDAY_FILE = os.path.join(HERE, 'holidays.json')          # 24 Dec 2026: market holidays and early closes (re-read every minute; rules at the top of that file)
CONFIG_FILE = os.path.join(HERE, 'autotrade_config.json')   # {"on": true, "risk_aed": 20, "max_age_min": 5, "split": true} - edit this file to switch off / resize
def _cfg():
    try:
        with open(CONFIG_FILE) as f: return json.load(f)
    except Exception: return {}
CFG = _cfg()
AED_PER_USD = 3.6725
RISK_USD = float(os.environ['AUTOTRADE_RISK_USD']) if os.environ.get('AUTOTRADE_RISK_USD') else (
    float(CFG['risk_aed']) / AED_PER_USD if 'risk_aed' in CFG else float(CFG.get('risk_usd', 100)))   # config "risk_aed" wins (AED account)
MAX_AGE_MIN = float(os.environ.get('AUTOTRADE_MAX_AGE_MIN', CFG.get('max_age_min', 5)))
SPLIT = bool(CFG.get('split', True))
MAX_NEW_PER_PASS = 8          # new positions per minute, all markets
MAX_OPEN_TOTAL = 24           # positions open at once, all markets
MARKETS = {                   # desk code -> Capital.com epic, quote currency
    'GOLD': dict(epic='GOLD', quote='USD'),
    'USDJPY': dict(epic='USDJPY', quote='JPY'),
    'OIL': dict(epic='OIL_CRUDE', quote='USD'),
    'US100': dict(epic='US100', quote='USD'),
    'US500': dict(epic='US500', quote='USD'),        # 22 Oct: S&P 500 paper (version A, no part close -> one position per leg)
    'GBPUSD': dict(epic='GBPUSD', quote='USD'),      # 26 Oct (his A): GBP/USD v1.04 - one trade a day, part 1.0 -> one position with the take-profit
    'BRENT': dict(epic='OIL_BRENT', quote='USD'),    # 6 Nov (his go-ahead): Brent v1.04 - part 1.0, no target, stop only (1.0x 20-day ADR); epic unverified, watch for feed_error
}
DUBAI = dt.timezone(dt.timedelta(hours=4))

def enabled():
    on = os.environ.get('AUTOTRADE', '1' if _cfg().get('on') else '0') == '1'      # re-read every minute: switching off works at once
    return on and os.environ.get('CAPITAL_DEMO', '1') == '1'

# ---------------------------------------------------------------- Capital.com demo client
class Demo:
    def __init__(self, session_maker=None):
        self.base = DEMO_BASE                                       # hard-wired: never the live server
        self.key = os.environ['CAPITAL_API_KEY']; self.ident = os.environ['CAPITAL_IDENTIFIER']; self.pw = os.environ['CAPITAL_API_PASSWORD']
        self.h = None; self.rules = {}; self.http = requests.Session(); self.last_order = 0.0; self.last_ref = None
    def login(self):
        try: return self._login()
        except requests.exceptions.ConnectionError:                  # dropped connection: one fresh try
            self.http.close(); self.http = requests.Session(); time.sleep(1); return self._login()
    def _login(self):
        r = self.http.post(self.base + '/api/v1/session', headers={'X-CAP-API-KEY': self.key, 'Content-Type': 'application/json'},
                           json={'identifier': self.ident, 'password': self.pw, 'encryptedPassword': False}, timeout=20)
        r.raise_for_status(); self.h = {'X-SECURITY-TOKEN': r.headers['X-SECURITY-TOKEN'], 'CST': r.headers['CST']}
    def req(self, method, path, retry=True, **kw):
        if self.h is None: self.login()
        for attempt in (0, 1, 2):
            try: r = self.http.request(method, self.base + path, headers=self.h, timeout=20, **kw)
            except requests.exceptions.ConnectionError:              # Capital.com drops idle kept-alive connections: fresh connection, try again
                if attempt == 2 or not retry: raise                  # 22 Oct: an ORDER is never re-sent (it may have gone through)
                self.http.close(); self.http = requests.Session(); time.sleep(1); continue
            if r.status_code == 401 and attempt < 2: self.login(); continue   # 401 = not processed: safe to send again
            return r
    def positions(self):
        r = self.req('GET', '/api/v1/positions'); r.raise_for_status()
        out = {}
        for p in r.json().get('positions', []):
            q = p.get('position', {}); m = p.get('market', {})
            out[q.get('dealId')] = dict(epic=m.get('epic'), size=q.get('size'), level=q.get('level'), direction=q.get('direction'),
                                        stop=q.get('stopLevel'), profit=q.get('profitLevel'), bid=m.get('bid'), offer=m.get('offer'), status=m.get('marketStatus'),
                                        created=q.get('createdDateUTC'), ref=q.get('dealReference'), leverage=q.get('leverage'))
        return out
    def account(self):
        """(balance, open P/L, currency) of the preferred demo account."""
        r = self.req('GET', '/api/v1/accounts'); r.raise_for_status(); A = r.json().get('accounts') or []
        a = next((x for x in A if x.get('preferred')), A[0] if A else None)
        if not a: raise ValueError('no account')
        b = a.get('balance') or {}
        self.available = _num(b.get('available'), None)          # 14 Dec 2026: free margin, for fitting new orders (None = unknown -> no fitting)
        return float(b.get('balance')), float(b.get('profitLoss') or 0), a.get('currency')
    def market_rules(self, epic):
        if epic not in self.rules:
            r = self.req('GET', '/api/v1/markets/' + epic); r.raise_for_status(); j = r.json()
            dr = j.get('dealingRules', {}) or {}; ins = j.get('instrument', {}) or {}; sn = j.get('snapshot', {}) or {}
            mn = float((dr.get('minDealSize') or {}).get('value') or 0.01)
            inc = float((dr.get('minSizeIncrement') or {}).get('value') or mn)
            dp = sn.get('decimalPlacesFactor')
            mf = _num(ins.get('marginFactor'), 0); lev = 100.0 / mf if (mf > 0 and str(ins.get('marginFactorUnit') or 'PERCENTAGE').upper() == 'PERCENTAGE') else None
            self.rules[epic] = dict(min=mn, inc=inc, dp=int(dp) if dp is not None else 5, bid=sn.get('bid'), offer=sn.get('offer'),
                                    status=sn.get('marketStatus'), contract=max(1.0, _num(ins.get('contractSize'), 1.0)), lev=lev)
        return self.rules[epic]
    def market_status(self, epic):
        """Capital.com's own open/shut flag right now (market_rules is cached, so it cannot be used for this). None = not known."""
        try:
            r = self.req('GET', '/api/v1/markets/' + epic)
            return ((r.json().get('snapshot') or {}).get('marketStatus')) if r.status_code == 200 else None
        except Exception: return None
    def _pace(self):                                               # opening orders: max one per 0.1 s (Capital.com limit) -> keep 0.25 s
        w = 0.25 - (time.time() - self.last_order)
        if w > 0: time.sleep(w)
        self.last_order = time.time()
    def confirm(self, ref):
        for _ in range(6):
            r = self.req('GET', '/api/v1/confirms/' + ref)
            if r.status_code == 200:
                j = r.json(); deals = j.get('affectedDeals') or []
                did = (deals[0].get('dealId') if deals else None) or j.get('dealId')
                why = j.get('reason')
                if j.get('dealStatus') != 'ACCEPTED':                # 14 Dec 2026: log Capital.com's FULL answer on a refusal (reason was often None)
                    why = f"reason {j.get('reason') or j.get('rejectReason') or j.get('errorCode') or 'not given'} | reply {json.dumps(j, sort_keys=True)[:400]}"
                return j.get('dealStatus'), did, j.get('level'), why
            time.sleep(0.4)
        return 'UNKNOWN', None, None, 'no confirm'
    def open(self, epic, direction, size, stop, profit=None):
        """Sends the order ONCE. 'UNKNOWN' = it may or may not be open (connection lost / timeout / 5xx / no confirm):
        the caller then reads the positions and adopts it - never sends it again."""
        self._pace(); body = dict(epic=epic, direction=direction, size=size, guaranteedStop=False, stopLevel=stop)
        if profit is not None: body['profitLevel'] = profit
        self.last_ref = None
        try: r = self.req('POST', '/api/v1/positions', retry=False, json=body)
        except requests.exceptions.RequestException as ex: return 'UNKNOWN', None, None, f'{type(ex).__name__} while sending'
        if r.status_code >= 500: return 'UNKNOWN', None, None, f'http {r.status_code} {r.text[:120]}'
        if r.status_code != 200: return 'REJECTED', None, None, f'http {r.status_code} {r.text[:160]}'
        self.last_ref = r.json().get('dealReference')
        try: return self.confirm(self.last_ref)
        except requests.exceptions.RequestException as ex: return 'UNKNOWN', None, None, f'{type(ex).__name__} on confirm'
    def set_stop(self, deal, stop, profit=None):
        body = dict(stopLevel=stop) if profit is None else dict(stopLevel=stop, profitLevel=profit)
        r = self.req('PUT', '/api/v1/positions/' + deal, json=body)
        return r.status_code == 200, r.text[:160]
    def close(self, deal):
        self._pace(); r = self.req('DELETE', '/api/v1/positions/' + deal)
        return r.status_code == 200, r.text[:160]

# ---------------------------------------------------------------- helpers
def _num(x, d):
    try: return float(x)
    except Exception: return d
def broker_now(now):
    """Broker clock = New York time + 7 h (naive datetime) and whether New York is on winter time."""
    from zoneinfo import ZoneInfo
    ny = now.astimezone(ZoneInfo('America/New_York'))
    return ny.replace(tzinfo=None) + dt.timedelta(hours=7), not ny.dst()
def broker_day(now):
    """Broker day = New York time + 7 h (the desk's day)."""
    return broker_now(now)[0].strftime('%Y-%m-%d')
# 24 Dec 2026: holiday early closes, broker clock (New York + 7 h), 15 min before the exchange shuts (gold/oil 1:45 pm, US indices 1:15 pm, Brent ~2:00 pm New York).
EARLY_CLOSE = {'2026-12-24': {'GOLD': (20, 30), 'OIL': (20, 30), 'US100': (20, 0), 'US500': (20, 0), 'BRENT': (20, 40)}}
# 24 Dec 2026: HOLIDAY CALENDAR. holidays.json lists full closures and early closes per market; a day that is not listed is a normal day.
# If the file is missing or broken the last good copy is used, else this built-in safety copy.
HOL_SAFETY = {'2026-12-25': dict(name='Christmas Day', shut=set(MARKETS), close={}), '2027-01-01': dict(name="New Year's Day", shut=set(MARKETS), close={})}
_HOL = dict(sig=None, days=HOL_SAFETY, until=None, bad=None)
def _read_holidays(txt):
    """holidays.json text -> ({date: {name, shut, close (broker clock, margin taken off)}}, covers_until, [entries left out])"""
    J = json.loads(txt); margin = int(J.get('margin_min', 15)); out, bad = {}, []
    if not 0 <= margin <= 60: raise ValueError('margin_min')
    for day, h in J['days'].items():
        try:
            dt.datetime.strptime(day, '%Y-%m-%d'); shut = set(h.get('shut') or []); shut = set(MARKETS) if 'ALL' in shut else shut; close = {}
            for code, t in (h.get('closes_ny') or {}).items():
                ny = dt.datetime.strptime(t, '%H:%M')
                if not 8 <= ny.hour <= 16: raise ValueError(f'{code} {t}')     # New York 8:00 am - 4:59 pm only: a typo can never cost a trading day
                b = ny + dt.timedelta(hours=7) - dt.timedelta(minutes=margin); close[code] = (b.hour, b.minute)
            if not (shut | set(close)) <= set(MARKETS): raise ValueError('unknown market')
            out[day] = dict(name=str(h.get('name') or 'holiday'), shut=shut, close=close)
        except Exception as ex: bad.append(f'{day}: {ex}')
    return out, J.get('covers_until'), bad
def holidays():
    try:
        try: s = os.stat(HOLIDAY_FILE)
        except OSError: _HOL['sig'] = None; raise                       # missing for a moment (git pull): read again as soon as it is back
        sig = (s.st_mtime_ns, s.st_size)
        if sig != _HOL['sig']:
            _HOL['sig'] = sig
            with open(HOLIDAY_FILE) as f: days, until, bad = _read_holidays(f.read())
            _HOL.update(days=dict(HOL_SAFETY, **days), until=until, bad='; '.join(bad) or None)
    except Exception as ex: _HOL['bad'] = f'file not read ({type(ex).__name__}) - using the last good copy'
    return _HOL['days']
def holiday(code, bday):
    """(name, shut all day?, early close or None) of a market on a broker day; None on a normal day."""
    h = holidays().get(bday)
    if not h or not (code in h['shut'] or code in h['close']): return None
    return h['name'], code in h['shut'], h['close'].get(code)
SHUT_NOW = ('CLOSED', 'OFFLINE', 'SUSPENDED')                             # Capital.com marketStatus values that mean "shut"; anything else = carry on as always
def day_end(code, bnow, winter):
    """Day-end close of each market on the broker clock (same as the desk)."""
    fri = bnow.weekday() == 4
    hm = {'GOLD': (22, 50) if (fri or winter) else (23, 0),             # Mon-Thu 22:50 in US winter (from 2 Nov), Fri 22:50
          'USDJPY': (14, 0) if fri else (18, 0),
          'OIL': (21, 0) if bnow.strftime('%Y-%m-%d') >= '2026-11-09' else (20, 0),   # 8 Nov: oil v1.16 (stack5) closes at 21:00 broker from Mon 9 Nov (rows 34/35 = 2100)
          'US100': (22, 50) if fri else (23, 0),
          'US500': (22, 30),
          'GBPUSD': (23, 45),                                            # 26 Oct: GBP/USD v1.04 closes everything at 23:45 broker
          'BRENT': (21, 30)}.get(code, (23, 0))                          # 6 Nov: Brent v1.04 closes everything at 21:30 broker (his spec's own fixed exit time, no fri/winter variation)
    hm = min(hm, EARLY_CLOSE.get(bnow.strftime('%Y-%m-%d'), {}).get(code, hm))   # 24 Dec 2026: holiday early close - never later than the normal close
    h = holiday(code, bnow.strftime('%Y-%m-%d'))                                 # holiday calendar: early close (never later than the normal close) or shut all day
    if h: hm = (0, 0) if h[1] else min(hm, h[2])
    return bnow.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
GROUPS = ({'US100', 'US500'},)                                           # moves together: one risk cap per group (Silver dropped 4 Nov)
# 25 Nov 2026 (his call: #741 and #754 go live): the two overnight Nasdaq add-ons are journal + card entries of the Nasdaq desk (markets.US100.down3 / .wtirel,
# own journals, entry at the RTH close, force-close at the NEXT trading day's RTH close). Here each card becomes one extra desk-style row for the US100 market:
# opened once (age <= MAX_AGE_MIN, with the stop and the 1R take-profit at Capital.com so it holds without the desk), closed when the card closes, and
# exempt from the "earlier day" / day-end watchdog - their own watchdog closes them at the next trading day's RTH close + 2 min. v1.02's rows are untouched.
OVERNIGHT = {'down3': 'N741', 'wtirel': 'N754'}
# 12 Dec 2026 (his yes, voice 12:15 pm PKT: "when we are closing the day, we are not holding any more trades"): NEW overnight add-ons are switched
# off with "overnight_addons": false in autotrade_config.json (re-read every minute). A trade already open keeps being tracked and is closed by its
# own watchdog / the card / its stop or target as before - only new entries stop. Set it back to true to switch them on again.
def overnight_on(): return bool(_cfg().get('overnight_addons', True))
def dubai_clock(btxt):
    """Desk broker timestamp '2026-11-25 22:59:00' -> Dubai clock text '12:59 am' (broker = New York + 7 h)."""
    from zoneinfo import ZoneInfo
    b = dt.datetime.fromisoformat(str(btxt)[:19]); ny = (b - dt.timedelta(hours=7)).replace(tzinfo=ZoneInfo('America/New_York'))
    return ny.astimezone(DUBAI).strftime('%I:%M %p').lstrip('0').lower()
def overnight_rows(m):
    """Desk-style rows for the open / last closed trade of each overnight add-on card of a market (an open card -> status 'open'; closed -> 'closed')."""
    out = []
    for key, tag in OVERNIGHT.items():
        c = (m or {}).get(key) or {}
        if c.get('state') not in ('open', 'closed') or c.get('entry') is None or not c.get('entry_time') or not c.get('entry_day'): continue
        try: row = dict(time=dubai_clock(c['entry_time']), side='BUY', tag=tag, _day=str(c['entry_day']), _overnight=True, price=float(c['entry']), entry=float(c['entry']))
        except Exception: continue
        if c['state'] == 'open':
            if c.get('stop') is None or c.get('target') is None: continue
            row.update(status='open', stop=float(c['stop']), stop0=float(c['stop']), half_px=float(c['target']), part=1.0, size='full')
        else:
            row.update(status='closed')
        out.append(row)
    return out
def overnight_deadline(entry_day, code):
    """Watchdog deadline of an overnight trade: the next trading (week)day's day-end close + 2 min, on the broker clock."""
    d = dt.datetime.strptime(entry_day, '%Y-%m-%d') + dt.timedelta(days=1)
    while d.weekday() >= 5 or (holiday(code, d.strftime('%Y-%m-%d')) or (0, False))[1]: d += dt.timedelta(days=1)   # skips weekends and days the market is shut
    return day_end(code, d, False) + dt.timedelta(minutes=2)
def group_of(code): return next((g for g in GROUPS if code in g), {code})
# 14 Dec 2026: Capital.com's leverage on this demo account dropped (11 Dec: 200 on every market; 14 Dec new trades: GOLD 20, USDJPY/GBPUSD 30),
# so the same trades now tie up ~7-10x more margin and orders get refused when the account is full (USDJPY 12:28 pm, OIL 1:06 pm desk times).
# Leverage per market: the broker's market details first, then what today's own positions show, then this fallback (retail levels; OIL/BRENT/US100/US500 not yet seen at the new level).
LEV_FALLBACK = {'GOLD': 20, 'USDJPY': 30, 'GBPUSD': 30, 'US100': 20, 'US500': 20, 'OIL': 10, 'BRENT': 10}
def margin_aed(code, cfg, size, px, rules, lev):
    """AED of free margin one order of `size` ties up: notional / leverage (USDJPY: size is in dollars)."""
    notional_usd = size * rules.get('contract', 1.0) * (1.0 if cfg['quote'] == 'JPY' else float(px))
    return notional_usd * AED_PER_USD / max(1.0, float(lev))
def utc_of(txt):
    """Capital.com 'createdDateUTC' ('2026-10-22T08:05:12.345') -> aware UTC datetime (None if missing)."""
    if not txt: return None
    try: return dt.datetime.fromisoformat(str(txt).replace('Z', '')[:26]).replace(tzinfo=dt.timezone.utc)
    except Exception: return None
SLEEP = time.sleep                                                     # tests replace it
def load(path, default):
    try:
        with open(path) as f: return json.load(f)
    except Exception: return default
def save(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f: json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
def now_dubai(): return dt.datetime.now(DUBAI)
def entry_time(txt, now):
    """Desk time '1:06 pm' (Dubai) -> the latest Dubai datetime at that clock time that is not in the future."""
    t = dt.datetime.strptime(txt.strip().upper(), '%I:%M %p').time()
    c = dt.datetime.combine(now.date(), t, tzinfo=DUBAI)
    return c if c <= now + dt.timedelta(minutes=1) else c - dt.timedelta(days=1)
def weight(code, e):
    s = e.get('size')
    if code == 'GOLD': return float(e.get('size_x') or 1.0)         # gold v2.15: leg size 1 / 1.5 / 2.25 (real-yield x strong-family); older rows 1
    if isinstance(s, (int, float)): return float(s)
    s = str(s).lower()
    return 1.0 if s in ('full', '1', '1.0') else (1 / 3 if s in ('third', '1/3', '⅓') else 1.0)
def key_of(code, e, day):
    return '|'.join(str(x) for x in (code, e.get('_day') or day, e.get('time'), e.get('side'), e.get('tag') or e.get('name') or e.get('sig') or ''))
def rnd_size(x, rules):
    inc = rules['inc'] or 0.01; n = int(x / inc + 1e-9) * inc
    return round(n, 6)
def rnd_px(x, rules): return None if x is None else round(float(x), max(0, min(8, rules['dp'])))

# ---------------------------------------------------------------- sizing (shared by opening and adopting)
def plan(code, cfg, e, rules):
    """What we would send for this desk row: sizes, stop, target, target risk and the REAL risk after lot rounding (AED)."""
    px = float(e['price']); stop0 = float(e.get('stop0') or e['stop']); dist = abs(px - stop0)
    if dist <= 0: return None
    usd_per_unit = (dist / px if cfg['quote'] == 'JPY' else dist) * rules['contract']
    risk_usd = RISK_USD * weight(code, e)
    # 13 Dec 2026 (his 10 Dec rule): HARD cap on what one desk trade can lose at its first stop, all its positions together.
    # Over the cap -> the trade is opened SMALLER, never skipped. "max_pos_risk_aed": 0 or missing = off.
    pos_cap = float(CFG_NOW().get('max_pos_risk_aed') or 0)
    if pos_cap > 0: risk_usd = min(risk_usd, pos_cap / AED_PER_USD)
    size = risk_usd / usd_per_unit
    part = float(e.get('part', 0.5)) if (SPLIT and e.get('half_px') is not None and not e.get('half')) else 0.0
    if part >= 0.999:                                            # 22 Oct (yen v1.04 HA 7am): whole trade closes at the target -> ONE position with the take-profit
        p_size = max(rnd_size(size, rules), rules['min']); r_size = 0.0
    else:
        p_size = rnd_size(size * part, rules) if part > 0 else 0.0
        r_size = rnd_size(size - p_size, rules)
        if p_size < rules['min'] or r_size < rules['min']:      # too small to split: one position, part handled by the stop move
            p_size = 0.0; r_size = max(rnd_size(size, rules), rules['min'])
    side = 'BUY' if e['side'] == 'BUY' else 'SELL'
    # 22 Oct: OIL sells - desk stop/target are bid prices, Capital.com triggers a sell's stop/target on the ask -> add the spread
    # 6 Nov: same fix applied to BRENT sells (same bid/ask issue, same instrument family) - own config key, same 0.04 default as OIL unless set
    sell_spread_key = {'OIL': 'oil_sell_spread', 'BRENT': 'brent_sell_spread'}.get(code)
    adj = float(e.get('spread') or CFG_NOW().get(sell_spread_key, 0.04)) if (sell_spread_key and side == 'SELL') else 0.0
    stop = rnd_px(float(e['stop']) + adj, rules)
    tp = None if e.get('half_px') is None else rnd_px(float(e['half_px']) + adj, rules)
    target_aed = risk_usd * AED_PER_USD
    real_aed = round((p_size + r_size) * usd_per_unit * AED_PER_USD, 2)      # what the first stop really costs after lot rounding / minimum size
    return dict(px=px, part=part, p_size=p_size, r_size=r_size, side=side, stop=stop, tp=tp if p_size > 0 else None, adj=adj,
                usd_per_unit=usd_per_unit, target_aed=round(target_aed, 2), real_aed=real_aed, risk_usd=round(risk_usd, 2))
def CFG_NOW(): return _cfg() or CFG

# ---------------------------------------------------------------- one pass
_API = [None]
def run_once(api=None, portal=PORTAL, now=None):
    if os.environ.get('CAPITAL_DEMO', '1') != '1': return 'off'          # never anything but the demo
    on = enabled()
    st = load(STATE_FILE, {'trades': {}}); st.setdefault('trades', {}); log = load(LOG_FILE, []); CL = load(CLOSE_FILE, {})
    T = st['trades']
    has_open = any(tr.get('state') == 'open' for tr in T.values())
    if not on and not has_open: return 'off'                           # 22 Oct: switched off = no NEW trades; open ones are still managed / closed
    C = CFG_NOW()
    MAX_RISK_PCT = float(C.get('max_open_risk_pct', 15)); DAY_LOSS_PCT = float(C.get('daily_loss_pct', 5))
    GROUP_AED = float(C.get('group_risk_aed', 150)); REAL_X = float(C.get('max_real_risk_x', 1.3)); GONE_MIN = int(C.get('gone_minutes', 10))
    now = now or now_dubai(); stamp = now.strftime('%a %d %b %I:%M %p').replace(' 0', ' ')
    def note(market, what, detail, ok=True):
        log.append(dict(t=stamp, market=market, action=what, detail=detail, ok=ok)); print('AUTOTRADE', market, what, detail, 'ok' if ok else 'FAILED')
    def closed(k, tr, role, d, why):                                   # 12 Dec: remember the reason by deal id (no effect on trading)
        try: CL[d['id']] = dict(k=k, role=role, why=why, market=tr.get('market'), side=tr.get('side'), opened=tr.get('opened_at'), at=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        except Exception: pass
    def save_cl():
        try: save(CLOSE_FILE, dict(sorted(CL.items(), key=lambda kv: kv[1].get('at', ''))[-4000:]))
        except Exception: pass
    def skip(code, k, why):
        T[k] = dict(market=code, state='not entered', why=why, at=stamp); note(code, 'skip', f'{k}: {why}', False)
    def open_ids(): return {d['id'] for tr in T.values() for r in ('part', 'rest') for d in [tr.get(r)] if d and d.get('open')}
    def all_ids(): return {d['id'] for tr in T.values() for r in ('part', 'rest') for d in [tr.get(r)] if d and d.get('id')}
    try:
        D = load(portal, {}); mk = D.get('markets', {})
        if api is None:
            if _API[0] is None: _API[0] = Demo()
            api = _API[0]
        live = api.positions()                                     # what is really open on the demo account
        today = broker_day(now); bnow, winter = broker_now(now)
        epics = {c['epic']: code for code, c in MARKETS.items()}
        # 0) account balance (risk caps) and the day's start (daily loss stop)
        try:
            bal, upl, cur = api.account(); st['balance'] = bal; st['balance_ccy'] = cur; equity = bal + upl
        except Exception as ex:
            bal = float(st.get('balance') or C.get('balance_fallback_aed', 1100)); equity = bal
            note('ALL', 'account not read - using last known balance', f'{bal} ({type(ex).__name__})', False)
        if (st.get('day') or {}).get('date') != today:
            st['day'] = dict(date=today, start_balance=bal, start_equity=equity, stopped=False)
        day = st['day']; day_pl = round(equity - float(day['start_equity']), 2); day['pl'] = day_pl
        if not day.get('stopped') and day_pl <= -DAY_LOSS_PCT / 100 * float(day['start_balance']):
            day['stopped'] = True; note('ALL', 'DAILY LOSS STOP', f'day P/L {day_pl} AED <= -{DAY_LOSS_PCT}% of {day["start_balance"]} - no new trades until the next broker day', False)
        # 1) positions that disappeared (their own stop / take-profit on Capital.com)
        for k, tr in T.items():
            for role in ('part', 'rest'):
                d = tr.get(role)
                if d and d.get('open') and d['id'] not in live:
                    d['open'] = False; d['closed_by'] = 'Capital.com stop/target'; closed(k, tr, role, d, 'Capital.com stop/target'); note(tr['market'], f'{role} closed on demo', k)
            if tr.get('state') == 'open' and not any((tr.get(r) or {}).get('open') for r in ('part', 'rest')) and any(tr.get(r) for r in ('part', 'rest')):
                tr['state'] = 'closed'
        # 1b) ADOPT: an untracked demo position that matches an open desk row (state lost / order answer lost) becomes ours again
        if on:
            mine = all_ids()
            for did, p in live.items():
                code = epics.get(p.get('epic'))
                if code is None or did in mine: continue
                cr = utc_of(p.get('created')); m = mk.get(code) or {}
                if cr is None or not isinstance(m.get('entries'), list): continue
                rules = None
                for e in m['entries']:
                    if e.get('status') != 'open' or ('BUY' if e.get('side') == 'BUY' else 'SELL') != p.get('direction'): continue
                    k = key_of(code, e, today); tr = T.get(k)
                    slot_free = tr is not None and tr.get('state') == 'open' and not all(tr.get(r) for r in ('part', 'rest'))
                    if not (tr is None or tr.get('adoptable') or slot_free): continue
                    try: et = entry_time(e['time'], now)
                    except Exception: continue
                    if abs((cr - et).total_seconds()) > 600: continue
                    rules = rules or api.market_rules(MARKETS[code]['epic']); pl = plan(code, MARKETS[code], e, rules)
                    if pl is None: continue
                    sz = float(p.get('size') or 0)
                    if not any(c > 0 and abs(sz - c) <= 0.2 * c for c in (pl['p_size'], pl['r_size'], pl['p_size'] + pl['r_size'])): continue
                    if tr is None or tr.get('state') != 'open':
                        tr = T[k] = dict(market=code, state='open', side=pl['side'], stop=float(e['stop']), desk_price=pl['px'], opened_at=stamp,
                                         risk_usd=pl['risk_usd'], risk_aed=pl['real_aed'], px_adj=pl['adj'], part_x=pl['part'], adopted=True)
                    role = 'part' if (p.get('profit') is not None and pl['p_size'] > 0) else 'rest'
                    if tr.get(role): role = 'rest' if role == 'part' else 'part'
                    if tr.get(role): continue
                    tr[role] = dict(id=did, size=sz, level=p.get('level'), tp=p.get('profit'), open=True, adopted=True); mine.add(did)
                    note(code, f'ADOPTED {role}', f'{k}: untracked {p.get("direction")} {sz} at {p.get("level")} matches the desk row')
                    break
        # 1c) untracked positions that match nothing: left alone, logged once an hour
        seen_u = st.setdefault('untracked_seen', {}); mine = open_ids()
        for did in list(seen_u):
            if did not in live: seen_u.pop(did)
        for did, p in live.items():
            if p.get('epic') in epics and did not in mine:
                last = seen_u.get(did)
                if last is None or (now - dt.datetime.fromisoformat(last)).total_seconds() >= 3600:
                    seen_u[did] = now.isoformat(); note('ALL', 'untracked position on demo (not ours / merged?) - left alone', f"{did} {p.get('epic')} {p.get('direction')} {p.get('size')}", False)
        # 24 Dec 2026: holiday calendar reminders (log only) - once a week when the calendar runs out soon, once a day when an entry can't be read
        holidays(); cal = st.setdefault('calendar', {}); until = _HOL['until']
        if until and today > (dt.datetime.strptime(until, '%Y-%m-%d') - dt.timedelta(days=45)).strftime('%Y-%m-%d') and cal.get('due', '') <= today:
            cal['due'] = (dt.datetime.strptime(today, '%Y-%m-%d') + dt.timedelta(days=7)).strftime('%Y-%m-%d'); note('ALL', 'holiday calendar needs the next year', f'holidays.json ends on {until}', False)
        if _HOL['bad'] and cal.get('bad') != today: cal['bad'] = today; note('ALL', 'holiday calendar problem', _HOL['bad'][:200], False)
        def shut_now(d): return (live.get(d['id']) or {}).get('status') in SHUT_NOW
        def hourly(tr, what, detail):                              # the same "market shut" message at most once an hour per trade
            last = tr.get('shut_note')
            if last is None or (now - dt.datetime.fromisoformat(last)).total_seconds() >= 3600: tr['shut_note'] = now.isoformat(); note(tr['market'], what, detail, False)
        closes, opens, moves, leg_retries = [], [], [], []
        RETRY_MIN = float(C.get('retry_minutes', 5))
        seen = set(); counted = set(); open_keys = set()
        for code, cfg in MARKETS.items():
            m = mk.get(code) or {}
            if m.get('feed_error') in (False, 'False') and isinstance(m.get('entries'), list): counted.add(code)   # minutes that count for "desk row gone"
            if m.get('feed_error') in (True, 'True'): continue        # desk not sure of its prices: change nothing this minute
            for e in (m.get('entries') or []) + (overnight_rows(m) if code == 'US100' else []):
                k = key_of(code, e, today); seen.add(k); tr = T.get(k); status = e.get('status')
                if tr is not None and tr.get('state') == 'retry':        # 14 Dec 2026: refused / no free margin -> try again for RETRY_MIN minutes
                    mins = (now - dt.datetime.fromisoformat(tr['since'])).total_seconds() / 60
                    if on and status == 'open' and not e.get('half') and mins <= RETRY_MIN and k not in open_keys:
                        opens.append((code, cfg, e, k)); open_keys.add(k)
                    else:
                        end = f'desk row {status}' if status != 'open' else ('part already closed on the desk' if e.get('half') else f'{RETRY_MIN:g} min of retries used')
                        tr['state'] = 'not entered'; tr['why'] = f"{tr.get('why')} - retries ended: {end}"; note(code, 'retry ended', f'{k}: {end}', False)
                    continue
                if tr is None:
                    if k in open_keys: continue                        # 22 Oct: same key twice in one pass -> open once
                    age = (now - entry_time(e['time'], now)).total_seconds() / 60
                    if e.get('_overnight') and status == 'open' and not overnight_on():   # 12 Dec: overnight add-ons off - no new entry
                        skip(code, k, 'overnight add-ons switched off (no trades held overnight)'); continue
                    if status == 'open' and age <= MAX_AGE_MIN:
                        if on: opens.append((code, cfg, e, k)); open_keys.add(k)
                    else: T[k] = dict(market=code, state='not entered', why=f'desk trade seen {age:.0f} min after entry, status {status}', at=stamp)
                    continue
                if tr.get('state') != 'open': continue
                if tr.get('retry_leg'):                                # 14 Dec 2026: one leg open, the other refused -> try that leg again
                    if on and status == 'open' and not e.get('half'): leg_retries.append((code, cfg, e, k))
                    else: note(code, 'retry ended', f"{k} {tr['retry_leg']['role']}: desk row {status}{' (part closed)' if e.get('half') else ''}", False); tr.pop('retry_leg')
                if status != 'open':                                   # desk closed it (stop, day end, day lock, reverse, close_now)
                    closes.append((k, tr, f'desk: {status}'))
                    continue
                if e.get('half') and tr.get('part') and tr['part'].get('open'):
                    closes.append((k, dict(tr, rest=None), 'desk: part close'))
                want = e.get('stop')
                if want is not None:   # 21 Oct: ignore tiny desk stop wobbles (yen stop flipped 0.6 pip every minute as the entry-bar spread was re-read)
                    cur = float(tr.get('stop', want)); rd = abs(float(e.get('price') or want) - float(e.get('stop0') or want))
                    be = abs(float(want) - float(e.get('entry') if e.get('entry') is not None else (e.get('price') or want))) <= 0.02 * max(rd, 1e-9)
                    if abs(float(want) - cur) > max(1e-9, 0.05 * rd): moves.append((k, tr, float(want), be))
        # WATCHDOG (runs even with a feed error or when switched off): past the market's day-end (+2 min) or from an earlier broker day -> close
        # ... and desk row vanished for GONE_MIN counted minutes in a row (the desk re-drew its day) -> close
        for k, tr in T.items():
            if tr.get('state') != 'open': continue
            if tr.get('overnight'):                                  # 25 Nov: #741 / #754 are held overnight on purpose - their own deadline
                dl = overnight_deadline(k.split('|')[1], tr['market'])
                if bnow >= dl: closes.append((k, tr, f'watchdog: past the next trading day close {dl:%d %b %I:%M %p} broker')); continue
                if k in seen:
                    if tr.get('missing'): tr['missing'] = 0
                    continue
                if tr['market'] in counted:
                    tr['missing'] = tr.get('missing', 0) + 1
                    if tr['missing'] >= GONE_MIN: closes.append((k, tr, f'desk row gone {GONE_MIN} minutes'))
                continue
            if k.split('|')[1] < today: closes.append((k, tr, 'left over from an earlier day')); continue
            end = day_end(tr['market'], bnow, winter)
            if bnow >= end + dt.timedelta(minutes=2): hd = holiday(tr['market'], today); closes.append((k, tr, f'watchdog: past day-end {end:%I:%M %p} broker' + (f' (holiday hours: {hd[0]})' if hd else ''))); continue
            if k in seen:
                if tr.get('missing'): tr['missing'] = 0
                continue
            if tr['market'] in counted:
                tr['missing'] = tr.get('missing', 0) + 1
                if tr['missing'] >= GONE_MIN: closes.append((k, tr, f'desk row gone {GONE_MIN} minutes'))
        # 2) closes first (so a reverse never meets the old position)
        done_c = set()
        for k, tr, why in closes:
            for role in ('part', 'rest'):
                d = tr.get(role)
                if d and d.get('open') and (k, role) not in done_c:
                    shut = d['id'] in live and shut_now(d)             # 24 Dec 2026: market shut at Capital.com -> keep the trade on our books, close it the minute it reopens
                    if shut:
                        last = d.get('shut_try')                    # (still tried every 10 min in case the flag is wrong, and only believed when the position is really gone)
                        if last is not None and (now - dt.datetime.fromisoformat(last)).total_seconds() < 600: continue
                        d['shut_try'] = now.isoformat()
                    ok, msg = api.close(d['id']) if d['id'] in live else (True, 'already gone')
                    if shut:
                        ok = ok and d['id'] not in api.positions()
                        if not ok: hourly(T[k], 'market shut - close waits', f'{k} ({why}): closes as soon as Capital.com reopens the market'); continue
                    if ok: T[k][role]['open'] = False; T[k][role]['closed_by'] = why; done_c.add((k, role)); closed(k, tr, role, d, why)
                    note(tr['market'], f'close {role}', f'{k} ({why}) {"" if ok else msg}', ok)
            if not any((T[k].get(r) or {}).get('open') for r in ('part', 'rest')): T[k]['state'] = 'closed'
        # 3) stop moves
        for k, tr, want, be in moves:
            if T[k].get('state') != 'open': continue
            rules = api.market_rules(MARKETS[tr['market']]['epic']); s = rnd_px(want + float(T[k].get('px_adj') or 0), rules); ok_all = True
            for role in ('part', 'rest'):
                d = T[k].get(role)
                if d and d.get('open') and shut_now(d): ok_all = False; hourly(T[k], 'market shut - stop move waits', k); continue
                if d and d.get('open'):
                    s_d = rnd_px(d['level'], rules) if (be and d.get('level') is not None) else s   # 22 Oct: stop to entry = this position's REAL fill, not the desk price
                    ok, msg = api.set_stop(d['id'], s_d, d.get('tp'))
                    if not ok and s_d != s: ok, msg = api.set_stop(d['id'], s, d.get('tp')); s_d = s     # real-fill level refused: use the desk level
                    ok_all &= ok
                    if not ok: note(tr['market'], f'move stop {role} FAILED', f'{k} to {s_d}: {msg}', False)
            if ok_all: T[k]['stop'] = want; note(tr['market'], 'stop moved', f'{k} to {s}' + (' (stop to entry: each position at its own fill price)' if be else ''))
        # 4) opens (risk limits first)
        def at_risk(tr):                                       # a trade whose stop is at/beyond its entry risks nothing more
            try:
                s, p = float(tr.get('stop')), float(tr.get('desk_price'))
                if (tr.get('side') == 'BUY' and s >= p) or (tr.get('side') == 'SELL' and s <= p): return 0.0
            except Exception: pass
            return float(tr.get('risk_aed') or 0)
        def open_risk(codes=None):
            return sum(at_risk(tr) for tr in T.values() if tr.get('state') == 'open' and (codes is None or tr.get('market') in codes))
        n_open = len(open_ids())
        if opens and C.get('margin_fit', True) and getattr(api, 'available', None) is not None:
            try: api.account()                                     # read free margin again: closes above (desk reverse) just released some
            except Exception: pass
        # 14 Dec 2026: free margin. Capital.com refuses an order that needs more margin than is free; size it down to fit instead (never skipped).
        free_left = [getattr(api, 'available', None) if C.get('margin_fit', True) else None]
        USE = float(C.get('margin_use_pct', 90)) / 100
        LEV_CFG = dict(LEV_FALLBACK, **(C.get('leverage') or {}))
        learned = {}
        for p in sorted(live.values(), key=lambda p: str(p.get('created') or '')):     # newest position of each market wins
            cr = utc_of(p.get('created'))
            if p.get('leverage') and cr is not None and (now - cr).total_seconds() <= 86400: learned[p.get('epic')] = float(p['leverage'])
        def lev_of(code, cfg, rules):
            if rules.get('lev'): return rules['lev'], 'broker'
            if learned.get(cfg['epic']): return learned[cfg['epic']], 'own positions'
            return LEV_CFG.get(code, 20), 'fallback'
        def fit(code, cfg, px, rules, legs, force=False):
            """legs [(role, size, target)] -> (legs that fit the free margin, note) or (None, why). Unknown free margin -> unchanged.
            With only the fallback leverage (a guess) the full size is sent first and only sized down after Capital.com refuses it (force)."""
            if free_left[0] is None: return legs, ''
            lev, src = lev_of(code, cfg, rules)
            if src == 'fallback' and not force: return legs, ''
            per = margin_aed(code, cfg, 1.0, px, rules, lev)
            tot = sum(sz for _, sz, _ in legs); need = tot * per; room = max(0.0, free_left[0] * USE)
            if need <= room + 1e-9: return legs, ''
            f = room / need if need > 0 else 0.0
            new = [(r, rnd_size(sz * f, rules), pf) for r, sz, pf in legs]
            if any(sz < rules['min'] for _, sz, _ in new):
                one = rnd_size(tot * f, rules)                       # too small to split: one position, part handled by the stop move
                new = [(legs[0][0], one, legs[0][2])] if len(legs) == 1 else [('rest', one, None)]
                if one < rules['min']: new = []
            if not new: return None, f'needs {need:.1f} AED free margin, only {free_left[0]:.1f} AED free (leverage {lev:g})'
            return new, f'sized down to fit free margin: full size needs {need:.1f} AED, {free_left[0]:.1f} AED free (leverage {lev:g})'
        def took(code, cfg, px, rules, sz):
            if free_left[0] is not None: free_left[0] -= margin_aed(code, cfg, sz, px, rules, lev_of(code, cfg, rules)[0])
        for code, cfg, e, k in opens[:MAX_NEW_PER_PASS]:
            prev = T.get(k) or {}
            if n_open >= MAX_OPEN_TOTAL: skip(code, k, 'too many open positions'); continue
            hd = holiday(code, today)
            if hd and hd[1]: skip(code, k, f'market shut all day ({hd[0]})'); continue
            if not e.get('_overnight') and bnow >= day_end(code, bnow, winter): skip(code, k, 'after the day-end close' + (f' (holiday hours: {hd[0]})' if hd else '')); continue
            if st['day'].get('stopped'): skip(code, k, f'daily loss stop (day P/L {st["day"].get("pl")} AED)'); continue
            # 13 Dec 2026 (his 10 Dec rule): no BUY and SELL open at the same time in one market. Closes run first in this same pass,
            # so a desk REVERSE (old trade closed, new one opened) still goes through; only a new trade AGAINST a still-open one is skipped.
            if C.get('block_opposite'):
                want_side = 'BUY' if e['side'] == 'BUY' else 'SELL'
                opp = next((k2 for k2, t2 in T.items() if t2.get('market') == code and t2.get('state') == 'open' and t2.get('side') != want_side
                            and any((t2.get(r) or {}).get('open') for r in ('part', 'rest'))), None)
                if opp: skip(code, k, f'opposite trade still open ({opp}) - no BUY and SELL at the same time'); continue
            if getattr(api, 'market_status', None) is not None and api.market_status(cfg['epic']) in SHUT_NOW:   # surprise closure: no order is sent, looks again next minute
                T[k] = dict(market=code, state='retry', why='market shut at Capital.com', at=stamp, since=prev.get('since') or now.isoformat(), tries=prev.get('tries', 0))
                if not prev: note(code, 'market shut - not opened', f'{k}: Capital.com says the market is shut - looks again for {RETRY_MIN:g} min', False)
                continue
            rules = api.market_rules(cfg['epic']); pl = plan(code, cfg, e, rules)
            if pl is None: skip(code, k, 'zero stop distance'); continue
            if pl['real_aed'] > REAL_X * pl['target_aed']:
                skip(code, k, f'real risk {pl["real_aed"]} AED after lot rounding > {REAL_X}x target {pl["target_aed"]} AED'); continue
            cap = MAX_RISK_PCT / 100 * bal; tot = open_risk() + pl['real_aed']
            if tot > cap: skip(code, k, f'open risk would be {tot:.2f} AED > {MAX_RISK_PCT}% of balance {bal:.2f} ({cap:.2f})'); continue
            g = group_of(code); gt = open_risk(g) + pl['real_aed']
            if len(g) > 1 and gt > GROUP_AED: skip(code, k, f'{"+".join(sorted(g))} open risk would be {gt:.2f} AED > {GROUP_AED:.0f}'); continue
            side, stop, tp, real_aed = pl['side'], pl['stop'], pl['tp'], pl['real_aed']
            legs = [(r, z, pf) for r, z, pf in (('part', pl['p_size'], tp), ('rest', pl['r_size'], None)) if z > 0]
            legs, fit_note = fit(code, cfg, pl['px'], rules, legs, force=bool(prev.get('tries')))   # after a refusal the leverage guess is used up front
            if legs is None:                                          # not even the minimum size fits: wait for free margin
                T[k] = dict(market=code, state='retry', why=f'no free margin: {fit_note}', at=stamp, since=prev.get('since') or now.isoformat(), tries=prev.get('tries', 0) + 1)
                note(code, 'waiting for free margin', f'{k}: {fit_note} - tries again for {RETRY_MIN:g} min', False); continue
            if fit_note:
                real_aed = round(sum(z for _, z, _ in legs) * pl['usd_per_unit'] * AED_PER_USD, 2)
                note(code, 'sized down (free margin)', f'{k}: {fit_note} | trade risk now {real_aed} AED')
            T[k] = dict(market=code, state='open', side=side, stop=float(e['stop']), desk_price=pl['px'], opened_at=stamp,
                        risk_usd=pl['risk_usd'], risk_aed=real_aed, px_adj=pl['adj'], part_x=pl['part'], overnight=bool(e.get('_overnight')))
            if prev.get('tries'): T[k]['tries'] = prev['tries']
            unknown = False; refused = []
            for attempt in (0, 1):
              if attempt == 1:                                        # 14 Dec 2026: refused -> size down to the free margin Capital.com reports now and send once more
                if not refused or unknown or getattr(api, 'available', None) is None: break
                try: api.account(); free_left[0] = getattr(api, 'available', None)
                except Exception: break
                legs2, n2 = fit(code, cfg, pl['px'], rules, [(r, z, pf) for r, z, pf, _ in refused], force=True)
                if not legs2 or sum(z for _, z, _ in legs2) >= sum(z for _, z, _, _ in refused) - 1e-9: break
                legs = legs2; refused = []; real_aed = round(sum(z for r, z, _ in legs if not (T[k].get(r) or {}).get('open')) * pl['usd_per_unit'] * AED_PER_USD
                                                             + sum((T[k].get(r) or {}).get('size', 0) for r in ('part', 'rest') if (T[k].get(r) or {}).get('open')) * pl['usd_per_unit'] * AED_PER_USD, 2)
                T[k]['risk_aed'] = real_aed; note(code, 'sized down after refusal (free margin)', f'{k}: {n2} | trade risk now {real_aed} AED')
              for role, sz, prof in legs:
                if sz <= 0: continue
                stt, did, lvl, why = api.open(cfg['epic'], side, sz, stop, prof)
                if stt != 'ACCEPTED' and stt != 'REJECTED':           # 22 Oct: answer lost -> look for it on the account, NEVER send it again
                    SLEEP(2)
                    try: after = api.positions()
                    except Exception: after = {}
                    taken = all_ids(); ref = getattr(api, 'last_ref', None)
                    def fits(p):
                        cr = utc_of(p.get('created'))
                        return (p.get('epic') == cfg['epic'] and p.get('direction') == side and abs(float(p.get('size') or 0) - sz) <= max(1e-9, rules['inc'] / 2)
                                and cr is not None and (now - cr).total_seconds() <= 180)
                    cands = [(i, p) for i, p in after.items() if i not in taken and fits(p)]
                    cands.sort(key=lambda ip: (ref is None or ip[1].get('ref') != ref, -utc_of(ip[1]['created']).timestamp()))
                    if cands:
                        did, p = cands[0]; stt = 'ACCEPTED'; lvl = p.get('level'); live[did] = p
                        note(code, f'order answer lost ({why}) - position found and ADOPTED', f'{k} {role} {did}')
                    else: unknown = True
                if stt == 'ACCEPTED' and did:
                    T[k][role] = dict(id=did, size=sz, level=lvl, tp=prof, open=True); n_open += 1; took(code, cfg, pl['px'], rules, sz)
                    note(code, f'OPEN {side} {role}', f'{k} size {sz} at {lvl} stop {stop}' + (f' target {prof}' if prof else '') + f' | trade risk {real_aed} AED')
                    if role == 'part' and pl['part'] >= 0.999 and prof is not None and lvl is not None:   # 22 Oct: yen tiny target -> same distance from the REAL fill
                        new_tp = rnd_px(float(lvl) + (float(e['half_px']) - pl['px']) + pl['adj'], rules)
                        if new_tp != prof:
                            ok, msg = api.set_stop(did, stop, new_tp)
                            if ok: T[k][role]['tp'] = new_tp
                            note(code, 'target moved to fill + desk distance' if ok else 'target move FAILED', f'{k} {prof} -> {new_tp} {"" if ok else msg}', ok)
                else:
                    note(code, f'open {role} REJECTED', f'{k} size {sz} stop {stop}: {stt} {why}', False)
                    if stt == 'REJECTED': refused.append((role, sz, prof, why))
            if not any((T[k].get(r) or {}).get('open') for r in ('part', 'rest')):
                if refused and not unknown:                           # 14 Dec 2026: refused -> try again for RETRY_MIN minutes (free margin may come back)
                    T[k] = dict(market=code, state='retry', why=f'rejected by Capital.com: {refused[0][3]}', at=stamp, since=prev.get('since') or now.isoformat(), tries=prev.get('tries', 0) + 1)
                    note(code, 'will retry', f'{k}: try {T[k]["tries"]}, again next minute for up to {RETRY_MIN:g} min', False)
                else:
                    T[k]['state'] = 'not entered'; T[k]['why'] = 'order answer lost and no position found (adopted later if it appears)' if unknown else 'rejected by Capital.com'
                    if unknown: T[k]['adoptable'] = True
            elif refused and not unknown:                             # one leg open, the other refused -> retry that leg
                role, sz, prof, why = refused[0]
                T[k]['retry_leg'] = dict(role=role, size=sz, tp=prof, since=now.isoformat(), tries=1, why=why)
                note(code, 'will retry leg', f'{k} {role}: again next minute for up to {RETRY_MIN:g} min', False)
        # 14 Dec 2026: retry a refused leg of a trade that is already open (USDJPY 12:28 pm desk time: part opened, rest refused)
        for code, cfg, e, k in leg_retries:
            if holiday(code, today) and bnow >= day_end(code, bnow, winter): T[k].pop('retry_leg'); continue   # holiday hours: nothing opens after the early close
            tr = T[k]; L = tr['retry_leg']; mins = (now - dt.datetime.fromisoformat(L['since'])).total_seconds() / 60
            if mins > RETRY_MIN or L['tries'] > 1 + int(RETRY_MIN):
                note(code, 'retry ended', f"{k} {L['role']}: {RETRY_MIN:g} min of retries used", False); tr.pop('retry_leg'); continue
            rules = api.market_rules(cfg['epic']); stop = rnd_px(float(e['stop']) + float(tr.get('px_adj') or 0), rules)
            legs, fit_note = fit(code, cfg, float(e['price']), rules, [(L['role'], L['size'], L['tp'])])
            if legs is None: L['tries'] += 1; note(code, 'waiting for free margin', f"{k} {L['role']}: {fit_note}", False); continue
            role, sz, prof = legs[0]
            stt, did, lvl, why = api.open(cfg['epic'], tr['side'], sz, stop, prof)
            if stt == 'ACCEPTED' and did:
                tr[role] = dict(id=did, size=sz, level=lvl, tp=prof, open=True); took(code, cfg, float(e['price']), rules, sz); tr.pop('retry_leg')
                note(code, f'OPEN {tr["side"]} {role} (retry)', f'{k} size {sz} at {lvl} stop {stop}' + (f' | {fit_note}' if fit_note else ''))
            else:
                L['tries'] += 1; note(code, f'retry {role} REJECTED', f'{k} size {sz}: {stt} {why}', False)
                if stt != 'REJECTED': tr.pop('retry_leg')                 # answer lost: never send again (adoption finds it)
        if opens:                                                   # same-direction positions must stay separate (else switch "split" off)
            after = api.positions()
            for k2, tr in T.items():
                for r in ('part', 'rest'):
                    d = tr.get(r)
                    if d and d.get('open') and d['id'] not in after: note(tr['market'], f'CHECK {r} not on account right after opening', k2, False)
        for code, cfg, e, k in opens[MAX_NEW_PER_PASS:]:
            T[k] = dict(market=code, state='not entered', why='too many new trades in one minute', at=stamp)
        # keep 4 days of state, 400 log lines
        cut = (now - dt.timedelta(days=4)).strftime('%Y-%m-%d')
        st['trades'] = {k: v for k, v in T.items() if v.get('state') == 'open' or k.split('|')[1] >= cut}
        st['risk_usd'] = RISK_USD; st['open_positions'] = len(open_ids()); st['open_risk_aed'] = round(open_risk(), 2)
        save(STATE_FILE, st); save(LOG_FILE, log[-400:]); save_cl()
        return 'ok' if on else 'off (managing open trades)'
    except Exception as ex:
        note('ALL', 'error', f'{type(ex).__name__}: {str(ex)[:200]}', False); _API[0] = None
        try: save(STATE_FILE, st); save(LOG_FILE, log[-400:]); save_cl()
        except Exception: pass
        return 'error'
