"""Saved copy of the Capital.com DEMO account for the dashboard (19 Nov).
Why: some internet providers (e.g. in Pakistan) block or break *.workers.dev, so the dashboard cannot reach the Cloudflare price
Worker's /demo route and the demo box / trade sizes go blank. This module writes docs/demo.json (GitHub Pages is reachable
everywhere) with the SAME shape the Worker's /demo returns; the dashboard reads it only when the live Worker does not answer.
Read-only: it only GETs the account, positions and today's closed trades on the DEMO server (autotrade.Demo is hard-wired to
the demo server) - it never places, changes or closes anything. Called from loop.py just before each page save, inside try/except,
so a failure here can never touch trading."""
import os, json, datetime as dt
from zoneinfo import ZoneInfo
import autotrade as A

OUT = os.path.join(A.HERE, 'docs', 'demo.json')

def broker_day_start_utc(now=None):
    """Broker day = New York time + 7 h -> it starts at 17:00 New York the evening before (same rule as the Worker)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    ny = now.astimezone(ZoneInfo('America/New_York'))
    start = ny.replace(hour=17, minute=0, second=0, microsecond=0)
    if start > ny: start -= dt.timedelta(days=1)
    return start.astimezone(dt.timezone.utc)

def _get(api, path):
    r = api.req('GET', path); r.raise_for_status(); return r.json()

def _f(x):
    try: return float(x)
    except Exception: return None

def build(api, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    a = _get(api, '/api/v1/accounts').get('accounts') or []
    acc = next((x for x in a if x.get('preferred')), a[0] if a else {})
    positions = []
    for x in _get(api, '/api/v1/positions').get('positions', []):
        q = x.get('position') or {}; m = x.get('market') or {}
        positions.append(dict(dealId=q.get('dealId'), epic=m.get('epic'), name=m.get('instrumentName'), direction=q.get('direction'),
                              size=q.get('size'), level=q.get('level'), stop=q.get('stopLevel'), profit=q.get('profitLevel'),
                              upl=q.get('upl'), currency=q.get('currency'), opened=q.get('createdDateUTC'), leverage=q.get('leverage'),
                              bid=m.get('bid'), offer=m.get('offer')))
    start = broker_day_start_utc(now); iso = lambda d: d.strftime('%Y-%m-%dT%H:%M:%S')
    closed, realized, errors = [], 0.0, []
    try:
        secs = max(60, int((now - start).total_seconds()))
        try: t = _get(api, '/api/v1/history/transactions?type=TRADE&lastPeriod=%d' % secs)
        except Exception: t = _get(api, '/api/v1/history/transactions?type=TRADE&from=%s&to=%s' % (iso(start), iso(now - dt.timedelta(seconds=1))))
        for x in t.get('transactions', []):
            amt = _f(x.get('size'))
            closed.append(dict(t=x.get('dateUtc'), name=x.get('instrumentName'), amount=amt, currency=x.get('currency'), note=x.get('note'), ref=x.get('reference')))
            if amt is not None: realized += amt
    except Exception as e:
        errors.append(str(e)[:120])
    b = acc.get('balance') or {}
    return dict(at=now.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
                account=dict(id=acc.get('accountId'), name=acc.get('accountName'), type=acc.get('accountType'), currency=acc.get('currency'),
                             balance=b.get('balance'), deposit=b.get('deposit'), upl=b.get('profitLoss'), available=b.get('available')),
                positions=positions, closed_today=closed, realized_today=realized, day_start_utc=start.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
                errors=errors, snapshot=True)

HIST = os.path.join(A.HERE, 'docs', 'demo_hist.json')
HIST_KEEP_DAYS = 400          # closed deals older than this are dropped from the saved history (10 Dec: was 120)
HIST_BACKFILL_DAYS = 90       # look-back (done a few days per pass, read-only); 10 Dec: was 30 - the account's first trades are from 22 Oct
HIST_SYNC_VER = 2             # 10 Dec: bump = re-run the whole look-back once (dedupes, so nothing is doubled) to fill any hole
HEAL_DAYS = 3                 # 10 Dec: every 15th minute re-read the last 3 broker days so a stopped auto-trader can never leave a hole again

def _hist_load():
    try:
        with open(HIST) as f: j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get('tx'), list): return j
    except Exception: pass
    return dict(tx=[], bf_from=None, bf_done=False, bf_fail=0)

def _tx_row(x):
    return dict(t=x.get('dateUtc') or x.get('t'), name=x.get('instrumentName') or x.get('name'), amount=_f(x.get('size') if 'size' in x else x.get('amount')),
                currency=x.get('currency'), note=x.get('note'), ref=x.get('reference') or x.get('ref'))

def update_hist(api, body, now=None):
    """25 Nov: the dashboard's Analytics now shows the REAL Capital.com demo results. Keeps docs/demo_hist.json = every closed deal
    (same fields as closed_today) - merged from each pass's closed_today (no extra API call), plus a one-time read-only look-back of
    HIST_BACKFILL_DAYS days done a few days per pass. Read-only on the demo server; any failure only goes into 'errors'."""
    now = now or dt.datetime.now(dt.timezone.utc)
    h = _hist_load(); tx = h['tx']; seen = {(r.get('ref'), r.get('t'), r.get('amount')) for r in tx}; added = 0
    if h.get('sync_ver') != HIST_SYNC_VER: h['bf_done'] = False; h['bf_from'] = None; h['bf_fail'] = 0; h['sync_ver'] = HIST_SYNC_VER; added += 1      # forces one write
    bf0, done0 = h.get('bf_from'), bool(h.get('bf_done'))
    for x in body.get('closed_today') or []:
        r = _tx_row(x); k = (r['ref'], r['t'], r['amount'])
        if k not in seen and r['t'] and r['amount'] is not None: tx.append(r); seen.add(k); added += 1
    errs = []
    if not h.get('bf_done') and h.get('bf_fail', 0) < 6:
        iso = lambda d: d.strftime('%Y-%m-%dT%H:%M:%S')
        end = dt.datetime.fromisoformat(h['bf_from']).replace(tzinfo=dt.timezone.utc) if h.get('bf_from') else broker_day_start_utc(now)
        floor = now - dt.timedelta(days=HIST_BACKFILL_DAYS)
        for _ in range(4):                                                    # at most 4 one-day windows per pass
            if end <= floor: h['bf_done'] = True; break
            beg = end - dt.timedelta(days=1)
            try:
                t = _get(api, '/api/v1/history/transactions?type=TRADE&from=%s&to=%s' % (iso(beg), iso(end - dt.timedelta(seconds=1))))
                for x in t.get('transactions', []):
                    r = _tx_row(x); k = (r['ref'], r['t'], r['amount'])
                    if k not in seen and r['t'] and r['amount'] is not None: tx.append(r); seen.add(k); added += 1
                end = beg; h['bf_from'] = iso(end); h['bf_fail'] = 0
            except Exception as e:
                h['bf_fail'] = h.get('bf_fail', 0) + 1; errs.append('backfill %s: %s' % (iso(beg)[:10], str(e)[:100])); break
    if now.minute % 15 == 0 and h.get('bf_done'):                              # HEAL: re-read the last HEAL_DAYS broker days (one window per day)
        iso = lambda d: d.strftime('%Y-%m-%dT%H:%M:%S'); end = broker_day_start_utc(now) + dt.timedelta(days=1)
        for _ in range(HEAL_DAYS + 1):
            beg = end - dt.timedelta(days=1)
            try:
                t = _get(api, '/api/v1/history/transactions?type=TRADE&from=%s&to=%s' % (iso(beg), iso(min(end, now) - dt.timedelta(seconds=1))))
                for x in t.get('transactions', []):
                    r = _tx_row(x); k = (r['ref'], r['t'], r['amount'])
                    if k not in seen and r['t'] and r['amount'] is not None: tx.append(r); seen.add(k); added += 1
            except Exception as e:
                errs.append('heal %s: %s' % (iso(beg)[:10], str(e)[:100])); break
            end = beg
    cut = (now - dt.timedelta(days=HIST_KEEP_DAYS)).strftime('%Y-%m-%dT%H:%M:%S')
    tx = [r for r in tx if str(r.get('t') or '') >= cut]; tx.sort(key=lambda r: str(r.get('t') or ''))
    out = dict(at=now.strftime('%Y-%m-%dT%H:%M:%S.000Z'), currency=(body.get('account') or {}).get('currency'), tx=tx,
               bf_from=h.get('bf_from'), bf_done=bool(h.get('bf_done')), bf_fail=h.get('bf_fail', 0), sync_ver=h.get('sync_ver'), errors=errs[-3:])
    if added or errs or not os.path.exists(HIST) or h.get('bf_from') != bf0 or bool(h.get('bf_done')) != done0:
        tmp = HIST + '.tmp'
        with open(tmp, 'w') as f: json.dump(out, f, separators=(',', ':'))
        os.replace(tmp, HIST)
    return '%d deals saved (+%d)%s' % (len(tx), added, '' if not errs else ', ' + errs[-1])

ACTS = os.path.join(A.HERE, 'docs', 'demo_acts.json')
ACT_BACKFILL_DAYS = 30        # look-back for per-deal details (entry / stop / target / exit), read-only, a few days per pass

def _acts_load():
    try:
        with open(ACTS) as f: j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get('deals'), dict): return j
    except Exception: pass
    return dict(deals={}, sample=[], act_from=None, act_done=False, act_fail=0)

ACT_VER = 3    # 7 Dec: bumped 2->3 = rebuild once so closed deals get their real entry back (close rows no longer overwrite the open).  Older note: 3 Dec: bump = throw the saved per-deal file away once and rebuild it (the v1 parser missed Capital's real fields)

def _act_apply(deals, a):
    """3 Dec (v2): one Capital.com activity row -> per-deal record, using the fields Capital really sends (seen in demo_acts.json sample 3 Dec):
    an OPEN row = type POSITION, status ACCEPTED, details.workingOrderId present, details.level = entry, stopLevel, profitLevel (target; limitLevel too if ever sent).
    A CLOSE row = a POSITION row on the SAME dealId WITHOUT workingOrderId (details.level = exit) - inferred, flagged inferred=True, to be confirmed from the `kinds` samples;
    rows that carry details.actions (POSITION_OPENED / _CLOSED / _PARTIALLY_CLOSED / ..AMENDED) are still booked on their affectedDealId as before.
    WORKING_ORDER rows and anything not ACCEPTED are ignored (they were the 890-junk-deals in v1)."""
    d = a.get('details') or {}; t = a.get('dateUTC') or a.get('date')
    acts = d.get('actions') or []
    for ac in acts:
        did = ac.get('affectedDealId') or a.get('dealId'); typ = str(ac.get('actionType') or '')
        if not did: continue
        r = deals.setdefault(did, dict(epic=a.get('epic'), dir=d.get('direction'), closes=[]))
        r['epic'] = r.get('epic') or a.get('epic'); r['dir'] = r.get('dir') or d.get('direction')
        if typ == 'POSITION_OPENED':
            r.update(open_t=t, entry=d.get('level'), size=d.get('size'), sl0=d.get('stopLevel'), sl=d.get('stopLevel'), tp=d.get('profitLevel', d.get('limitLevel')))
        elif typ in ('POSITION_CLOSED', 'POSITION_PARTIALLY_CLOSED'):
            c = dict(t=t, level=d.get('level'), size=d.get('size'), src=a.get('source'), part=(typ != 'POSITION_CLOSED'))
            if c not in r['closes']: r['closes'].append(c)
        elif 'AMENDED' in typ:
            if d.get('stopLevel') is not None: r['sl'] = d.get('stopLevel')
            if d.get('profitLevel', d.get('limitLevel')) is not None: r['tp'] = d.get('profitLevel', d.get('limitLevel'))
    if acts or str(a.get('type')) != 'POSITION' or str(a.get('status')) != 'ACCEPTED' or not a.get('dealId'): return
    did = a['dealId']
    r = deals.setdefault(did, dict(epic=a.get('epic'), dir=None, closes=[]))
    r['epic'] = r.get('epic') or a.get('epic')
    # 7 Dec fix: Capital's CLOSE order row ALSO carries workingOrderId (opposite direction, same dealId), so the old code booked it as a new OPEN and overwrote the real entry
    # (closed trades lost their entry in the page's Activity). Rule: the EARLIEST row of a deal is the open; any later row on the same dealId is a close.
    is_open = bool(d.get('workingOrderId'))
    if is_open and r.get('open_t'):
        if str(t) == str(r['open_t']): pass                # same open row read again (idempotent)
        elif str(t) < str(r['open_t']):                      # this row is older than the stored 'open' -> stored one was really the close; keep it as a close, take this as the open
            c0 = dict(t=r['open_t'], level=r.get('entry'), size=r.get('size'), src=None, part=False, inferred=True)
            if c0['level'] is not None and not any(x.get('t') == c0['t'] and x.get('level') == c0['level'] for x in r['closes']): r['closes'].append(c0)
        else:
            is_open = False                                # later row on an already-opened deal = close
    if is_open:                                            # OPEN row
        r.update(dir=d.get('direction'), open_t=t, entry=d.get('level'), size=d.get('size'), sl0=d.get('stopLevel'), sl=r.get('sl') if r.get('sl') is not None else d.get('stopLevel'),
                 tp=d.get('profitLevel', d.get('limitLevel')))
    elif d.get('level') is not None:                       # CLOSE row (inferred): same dealId, no workingOrderId (or a later row)
        c = dict(t=t, level=d.get('level'), size=d.get('size'), src=a.get('source'), part=False, inferred=True)
        if not any(x.get('t') == c['t'] and x.get('level') == c['level'] for x in r['closes']): r['closes'].append(c)

def _actget(api, path):
    """3 Dec: like _get but keeps Capital's own error text, so a failure shows up in docs/demo_acts.json (errs) instead of vanishing."""
    r = api.req('GET', path)
    if r.status_code != 200: raise RuntimeError('HTTP %s %s' % (r.status_code, (r.text or '')[:150].replace('\n', ' ')))
    return r.json()

def update_acts(api, now=None):
    """Writes docs/demo_acts.json = per-deal details read from Capital.com's own activity list (today + a one-time look-back).
    3 Dec: the file is ALWAYS written (even when Capital refuses a request) with the reason in 'errs' and the call style that worked in 'via';
    each window is tried as from/to, then as lastPeriod when it ends now. The first rows are kept as 'sample' so the real field names can be checked."""
    now = now or dt.datetime.now(dt.timezone.utc)
    h = _acts_load()
    if h.get('ver') != ACT_VER: h = dict(deals={}, sample=[], act_from=None, act_done=False, act_fail=0, kinds=[], ver=ACT_VER)      # one-time rebuild with the v2 parser
    h.setdefault('kinds', []); deals = h['deals']; iso = lambda x: x.strftime('%Y-%m-%dT%H:%M:%S'); n = 0
    errs = []; via = [h.get('via')]
    def pull(beg, end):
        paths = [('from-to', '/api/v1/history/activity?from=%s&to=%s&detailed=true' % (iso(beg), iso(end)))]
        if (now - end).total_seconds() < 120:
            paths.append(('lastPeriod', '/api/v1/history/activity?lastPeriod=%d&detailed=true' % max(10, int((now - beg).total_seconds()))))
        last = None
        for name, path in ([x for x in paths if x[0] == via[0]] + [x for x in paths if x[0] != via[0]]):
            try: j = _actget(api, path)
            except Exception as e: last = '%s: %s %s' % (name, type(e).__name__, str(e)[:170]); continue
            rows = j.get('activities') or []
            if rows and len(h['sample']) < 3: h['sample'].extend(rows[:3 - len(h['sample'])])
            for a in sorted(rows, key=lambda x: str(x.get('dateUTC') or x.get('date') or '')):
                _act_apply(deals, a)
                k = '|'.join([str(a.get('type')), str(a.get('status')), str(a.get('source')), ','.join(sorted((a.get('details') or {}).keys()))])      # one real sample of every row shape, to check the parser against
                if len(h['kinds']) < 24 and not any(x.get('k') == k for x in h['kinds']): h['kinds'].append(dict(k=k, row=a))
            via[0] = name
            return len(rows)
        raise RuntimeError(last or 'no call style worked')
    for beg, end in ((now - dt.timedelta(days=1), now), (now - dt.timedelta(days=2), now - dt.timedelta(days=1))):   # every pass: the last two days, one day per call
        try: n += pull(beg, end)
        except Exception as e: errs.append('%s %s' % (type(e).__name__, str(e)[:200]))
    if not h.get('act_done') and h.get('act_fail', 0) < 6 and not errs:
        end = dt.datetime.fromisoformat(h['act_from']).replace(tzinfo=dt.timezone.utc) if h.get('act_from') else now - dt.timedelta(days=2)
        floor = now - dt.timedelta(days=ACT_BACKFILL_DAYS)
        for _ in range(3):
            if end <= floor: h['act_done'] = True; break
            beg = end - dt.timedelta(days=1)
            try: n += pull(beg, end); end = beg; h['act_from'] = iso(end); h['act_fail'] = 0
            except Exception as e: h['act_fail'] = h.get('act_fail', 0) + 1; errs.append('backfill ' + str(e)[:200]); break
    cut = (now - dt.timedelta(days=HIST_KEEP_DAYS)).strftime('%Y-%m-%dT%H:%M:%S')
    for k in [k for k, r in deals.items() if str(r.get('open_t') or (r['closes'][0]['t'] if r['closes'] else '9')) < cut]: del deals[k]
    out = dict(at=now.strftime('%Y-%m-%dT%H:%M:%S.000Z'), deals=deals, sample=h['sample'], act_from=h.get('act_from'), act_done=bool(h.get('act_done')), act_fail=h.get('act_fail', 0), via=via[0], errs=errs[-3:], ver=ACT_VER, kinds=h['kinds'])
    tmp = ACTS + '.tmp'
    with open(tmp, 'w') as f: json.dump(out, f, separators=(',', ':'))
    os.replace(tmp, ACTS)
    return '%d rows read, %d deals%s' % (n, len(deals), (', ' + errs[-1]) if errs else '')

def write(api=None):
    if os.environ.get('CAPITAL_DEMO', '1') != '1': return 'off'              # never anything but the demo
    api = api or A.Demo()
    body = build(api)
    if not body['account'].get('id'): return 'no account read - file left as it was'   # never overwrite a good copy with an empty one
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f: json.dump(body, f, separators=(',', ':'))
    os.replace(tmp, OUT)
    msg = 'saved %d open, %d closed today' % (len(body['positions']), len(body['closed_today']))
    try: msg += ' | history: ' + update_hist(api, body)                       # never lets a history problem touch the live copy above
    except Exception as e: msg += ' | history error: %s %s' % (type(e).__name__, str(e)[:100])
    try: msg += ' | details: ' + update_acts(api)                              # per-deal entry/stop/target/exit; same isolation
    except Exception as e: msg += ' | details error: %s %s' % (type(e).__name__, str(e)[:100])
    return msg

if __name__ == '__main__':
    print(write())
