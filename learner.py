#!/usr/bin/env python3
"""24/7 learner (advice only). Reads docs/demo_hist.json + docs/journal*.json (+ its own previous docs/lessons.json),
writes docs/lessons.json. It NEVER changes the live trader, autotrade config or any desk file.
Run from the repo root: python learner.py
R = trade result / the trade's own first stop (approximate when a trade closes in parts).
Trading day = 2 am to 2 am Dubai."""
import json, collections, datetime, os, sys
D = 'docs/'
M = {'Gold':('GOLD','journal.json'),'USD/JPY':('USDJPY','journal_usdjpy.json'),'Oil (WTI)':('OIL_CRUDE','journal_wti.json'),
     'Brent':('OIL_BRENT','journal_brent.json'),'S&P 500':('US500','journal_sp.json'),'Nasdaq':('US100','journal_nq.json'),'GBP/USD':('GBPUSD','journal_gbp.json')}
SINCE = '2026-11-01'
utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
today = (utc + datetime.timedelta(hours=2)).date()          # Dubai (+4) minus the 2 am day start
d7 = str(today - datetime.timedelta(days=6))
def dayof(t): return str((datetime.datetime.fromisoformat(t) + datetime.timedelta(hours=2)).date())
tx = json.load(open(D+'demo_hist.json'))['tx']
try: prev = json.load(open(D+'lessons.json')).get('markets', {})
except Exception: prev = {}
KINDS = {
 'first_stop': 'hit the first stop',
 'day_end_loss': 'closed at day end at a loss',
 'fell_back': 'reached the part target and then fell back to entry',
 'payoff': 'wins are much smaller than losses',
}
out = {}
for k, (code, jf) in M.items():
    T = [x for x in tx if x['name'] == code]
    w = [x['amount'] for x in T if x['amount'] > 0]; l = [-x['amount'] for x in T if x['amount'] < 0]
    net = sum(x['amount'] for x in T); net7 = sum(x['amount'] for x in T if dayof(x['t']) >= d7)
    pf = round(sum(w)/sum(l), 2) if l else None
    aw = sum(w)/max(1, len(w)); al = sum(l)/max(1, len(l))
    days = collections.defaultdict(float)
    for x in T: days[dayof(x['t'])] += x['amount']
    wk = [round(sum(v for d, v in days.items() if str(today-datetime.timedelta(days=6+7*i)) <= d <= str(today-datetime.timedelta(days=7*i)))) for i in range(5, -1, -1)]
    try: j = json.load(open(D+jf))
    except Exception: j = {'days': []}
    JR = []; ex = collections.Counter()
    for d in j.get('days', []):
        if d['date'] < SINCE: continue
        for t in d.get('trades', []):
            st = t.get('status'); ex[st] += 1
            e = t.get('entry', t.get('price')); x = t.get('exit'); s = t.get('stop0', t.get('stop')); sd = t.get('side')
            if st == 'open' or None in (e, x, s) or sd not in ('BUY', 'SELL') or e == s: continue
            JR.append((d['date'], st, ((x-e) if sd == 'BUY' else (e-x)) / abs(e-s)))
    N = len(JR); N7 = sum(1 for d, _, _ in JR if d >= d7); netR = sum(r for *_, r in JR)
    def pick(kind):
        if kind == 'first_stop': return [(d, r) for d, st, r in JR if r < -.3 and st == 'stopped']
        if kind == 'day_end_loss': return [(d, r) for d, st, r in JR if r < -.3 and st == 'eod']
        if kind == 'fell_back': return [(d, r) for d, st, r in JR if st in ('be', 'lock', 'day lock') and -.3 <= r <= .15]
    found = {}
    for kind in ('first_stop', 'day_end_loss', 'fell_back'):
        L = pick(kind); n = len(L); R = sum(r for _, r in L); n7 = sum(1 for d, _ in L if d >= d7)
        ok = (N >= 10 and n >= 3 and R <= -2) if kind != 'fell_back' else (N >= 10 and n >= 0.4*N)
        if ok: found[kind] = dict(count=n, of=N, R=round(R, 1), last7=n7, of7=N7)
    if len(T) >= 20 and l and w and al >= 1.5*aw and (pf or 0) < 1:
        found['payoff'] = dict(count=len(l), of=len(T), R=None, last7=sum(1 for x in T if x['amount'] < 0 and dayof(x['t']) >= d7), of7=sum(1 for x in T if dayof(x['t']) >= d7), avg_win=round(aw, 1), avg_loss=round(al, 1))
    pl = {x['id']: x for x in prev.get(k, {}).get('lessons', [])}
    lessons = []
    for kind, f in found.items():
        lid = k + ':' + kind; p = pl.get(lid, {})
        rate_all = f['count']/f['of'] if f['of'] else 0
        rate7 = f['last7']/f['of7'] if f['of7'] else None
        if f['of7'] < 3: status = 'few trades this week'
        elif f['last7'] == 0: status = 'quiet this week'
        elif rate7 > 1.5*rate_all: status = 'getting worse'
        elif rate7 < 0.5*rate_all: status = 'improving'
        else: status = 'still repeating'
        quiet_since = p.get('quiet_since') if status.startswith('quiet') and p.get('quiet_since') else (str(today) if status.startswith('quiet') else None)
        lessons.append(dict(id=lid, kind=kind, text='%s of %s trades %s' % (f['count'], f['of'], KINDS[kind]) if kind != 'payoff' else 'average win %s AED vs average loss %s AED' % (f['avg_win'], f['avg_loss']),
            first_seen=p.get('first_seen', str(today)), last_seen=str(today), status=status, quiet_since=quiet_since, **f))
    gone = [dict(id=i, text=pl[i].get('text'), first_seen=pl[i].get('first_seen'), cleared=str(today)) for i in pl if i not in {l_['id'] for l_ in lessons}]
    cleared = prev.get(k, {}).get('cleared', [])[-5:] + gone
    out[k] = dict(deals=len(T), net_aed=round(net, 1), last7_aed=round(net7, 1), pf=pf, avg_win=round(aw, 1), avg_loss=round(al, 1), weekly_net=wk,
                  desk=dict(trades=N, net_R=round(netR, 1), exits=dict(ex.most_common(6))), lessons=sorted(lessons, key=lambda z: (z['R'] if z['R'] is not None else 0)), cleared=cleared[-8:])
res = dict(generated=utc.strftime('%Y-%m-%dT%H:%M:%SZ'), trading_day=str(today), advice_only='Nothing here changes the live trader. A rule only goes live after Arslan says yes.',
           method='R = result / the trade\'s own first stop (approximate when closed in parts). Source: docs/demo_hist.json (Capital.com demo deals, AED) + docs/journal*.json (desk journals) since %s.' % SINCE, markets=out)
json.dump(res, open(D+'lessons.json', 'w'), indent=1, ensure_ascii=False)
print('lessons.json written', {k: [(z['kind'], z['count'], z['status']) for z in v['lessons']] for k, v in out.items()})
