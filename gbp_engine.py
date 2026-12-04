"""GBP/USD crowd engine (v1.14 = v1.13 + SECOND trade at 10:00 on every main-trade day: same final side, stop 1.0 x range, target 0.2 x stop, no lock, close 23:45 (desk code +/-10); FOMC buy now FULL size. MT4 his run 16, 3 Dec 2026: net $35,652.91, max DD $2,790.97, 8,444 trades, 69.6% closed in profit, 36.9% hit target, profit days 68.8%.
GBP_CROWD v1.04 rules, MT4-proven 24 Oct 2026: his run 5, 3,810 trades 2011-2026, net $15,966.95 at 0.10 lot,
max DD $1,636.34, net/DD 9.76, profit days 54.3% of weekdays, 57.3% of trades closed in profit; v1.03 = his run 4, 3,810 trades 2011-2026, net $12,108.90 at 0.10 lot,
max DD $2,090.54, net/DD 5.79, all 4 periods positive, 95.3% of weekdays traded, profit days 49.2%; v1.02 = layers 1-3 only). Pure functions, no I/O - used by gbp_run.py (desk) and the parity tests.
Signal (weekly, CFTC Traders in Financial Futures, British Pound 096742; Tuesday report used from the Monday after = report date + 6 days):
  layer 1: leveraged funds' net/OI in the top / bottom 10% of the last 52 weeks -> fade them (SELL / BUY)
  layer 2: else small traders' (non-reportable) net/OI in the top / bottom 20% -> fade them
  layer 3: else small traders' 1-week change of net/OI in the top / bottom 25% -> fade it
  layer 4 (v1.03, daily): else EUR/GBP at 10:00 broker of the last 20 trading days BEFORE today: z of the newest > 1.5 -> BUY (pound cheap
           vs euro, snaps back), z < -1.5 -> SELL
  layer 5 (v1.03, weekly): else FOLLOW leveraged funds in EURO futures (CFTC TFF 099741): net/OI in the top 25% of 52 weeks -> BUY, bottom 25% -> SELL
Trade: one a day, entry at the first bar from 10:00 to 10:05 broker (New York + 7 h), stop 1.0 x the 14-day average daily range,
target 1.0 x stop, close 23:45 broker; a trade still open when the day has no 23:45 bar closes at the day's last price (v1.02 catch-up).
v1.04 REGIME rules on crowd days (layers 1-3), regime = percentile of today's 14-day range among the last 250 days (min 120):
  busy (>= 0.8): stop 1.25 x range, target 1.5 x stop
  calm (< 0.5): once the trade is +0.35 x stop in profit, the stop moves to entry + 5 pips (from the next minute); and if GBP ran
        ahead of / behind EUR from 00:00 to 10:00 broker by >= 0.3 (each move in its own 14-day range) -> trade AGAINST that gap.
v1.05 (MT4 his run 7, 7 Nov 2026): EXTRA half-size SELL at 10:00 on the day after a UK or US holiday (POST_HOL), stop 1.5 x range, no target, close 23:45.
v1.06 (MT4 his run 8, 7 Nov 2026: 4,176 trades, net $16,244.01, max DD $1,596.44, profit days 55.3%, every period up vs v1.05):
  EXTRA half-size BUY at 10:00 on FOMC statement days (FOMC_DAYS, federalreserve.gov), stop 1.0 x range, no target, close 20:55 broker
  (before the 21:00 statement). Source: Mueller, Tahbaz-Salehi & Vedolin (2017) - the dollar weakens on FOMC days.
v1.08 (MT4 his run 9, 8 Nov 2026: 4,385 trades, net $19,717.63, max DD $1,517.42, net/DD 12.99, 62.6% closed in profit, profit days 63.4%,
  trade on 98% of weekdays, every period up vs v1.06) = v1.06 + 4 upgrades:
  a) calm days (layers 1-3): lock at +0.25 x stop (was 0.35) and NO target (close 23:45);
  b) Tuesday (broker): any main trade locks at +0.2 x stop (stop -> entry + 5 pips), target unchanged;
  c) layer 6 (desk code 8): else FOLLOW euro asset managers' 1-week change of net/OI (CFTC TFF 099741): 52-week percentile >= 0.7 -> BUY, <= 0.3 -> SELL;
  d) layer 7 (desk code 9): else FADE GBP "other reportables" net/OI at a 52-week extreme (096742): percentile >= 0.9 -> SELL, <= 0.1 -> BUY.
  Layers 6/7 use the plain rules (stop 1.0 x range, target 1.0 x stop). Source for c/d: Menkhoff, Sarno, Schmeling & Schrimpf (2016).
v1.09 (MT4 his run 10, 18 Nov 2026: 4,385 trades, net $22,745.74, max DD $1,420.31, net/DD 16.0, 63.0% closed in profit, every period up vs v1.08)
  = v1.08 + AUD calm flip: on CALM days (modes calm / calm_gap, after the gap rule) the side follows Australian-dollar leveraged funds'
  1-week change of net/OI (CFTC TFF 232741, report date + 6 days): 52-week percentile (strict, min 40) >= 0.9 -> BUY, <= 0.1 -> SELL;
  0 = keep the side. Same stop / lock / no target as any calm day. 187 of 1,936 calm days flipped 2010-2026 (MT4 = Python).
v1.12 (MT4 his run 14, 23 Nov 2026: 4,385 trades, net $27,346.73, max DD $1,667.28, 63.6% closed in profit, every period up vs v1.09;
  run 13 with the macro vote: $28,610.70) = v1.09 + CALM-DAY VOTE (price-only, EA row 46 Vote_Use_Macro=false): on calm days NOT flipped
  by the AUD rule, 3 fade votes known at 10:00 broker - B: 10:00 open in the top / bottom 10% of today's 00:00-09:59 range
  ((o10-low)/(high-low)*2-1 >= 0.8 -> SELL, <= -0.8 -> BUY); C: yesterday's body (close-open)/(high-low) >= 0.8 -> SELL, <= -0.8 -> BUY;
  D: (o10 - close 3 weekdays back) / 14-day range >= 1.2129 -> SELL, <= -1.1182 -> BUY. Sign of B+C+D against our side -> flip.
  274 days changed vs v1.09 in MT4 (-$3,085 / 59.9% in profit -> +$1,516 / 70.4%)."""
import numpy as np, pandas as pd

Q1, Q2, Q3 = 0.10, 0.20, 0.25
STOP_X, TGT_X, RANGE_DAYS = 1.0, 1.0, 14
ENTRY_MIN, ENTRY_LATE, CLOSE_MIN = 10 * 60, 5, 23 * 60 + 45
COST = 0.00015                                   # 1.5 pips (the research cost); the desk uses max(this, live spread)
LAYER_NAME = {1: 'Layer 1 · hedge funds crowded', 2: 'Layer 2 · small traders crowded', 3: 'Layer 3 · small traders jumped in',
              4: 'Layer 4 · pound stretched vs euro', 5: 'Layer 5 · euro hedge funds trend', 6: 'Holiday sell · day after a UK/US holiday',
              7: 'FOMC buy · Fed decision day', 8: 'Layer 6 · euro asset managers moving', 9: 'Layer 7 · pound corporates crowded',
              10: 'Second trade · small target, same side'}
Q5, EG_W, EG_Z = 0.25, 20, 1.5
HOL_SIZE, HOL_STOP = 0.5, 1.5                    # v1.05 extra trade
POST_HOL = frozenset([
    '2010-09-07', '2010-10-12', '2010-11-12', '2010-11-26', '2010-12-29', '2011-01-04', '2011-01-18', '2011-02-22',
    '2011-04-25', '2011-05-03', '2011-05-31', '2011-07-05', '2011-09-06', '2011-10-11', '2011-11-14', '2011-11-25',
    '2011-12-28', '2012-01-03', '2012-01-17', '2012-02-21', '2012-04-09', '2012-05-08', '2012-05-29', '2012-06-06',
    '2012-07-05', '2012-09-04', '2012-10-09', '2012-11-13', '2012-11-23', '2012-12-27', '2013-01-02', '2013-01-22',
    '2013-02-19', '2013-04-01', '2013-05-07', '2013-05-28', '2013-07-05', '2013-09-03', '2013-10-15', '2013-11-12',
    '2013-11-29', '2013-12-27', '2014-01-02', '2014-01-21', '2014-02-18', '2014-04-21', '2014-05-06', '2014-05-27',
    '2014-07-07', '2014-09-02', '2014-10-14', '2014-11-12', '2014-11-28', '2014-12-29', '2015-01-02', '2015-01-20',
    '2015-02-17', '2015-04-06', '2015-05-05', '2015-05-26', '2015-07-06', '2015-09-08', '2015-10-13', '2015-11-12',
    '2015-11-27', '2015-12-29', '2016-01-04', '2016-01-19', '2016-02-16', '2016-03-28', '2016-05-03', '2016-05-31',
    '2016-07-05', '2016-09-06', '2016-10-11', '2016-11-14', '2016-11-25', '2016-12-28', '2017-01-03', '2017-01-17',
    '2017-02-21', '2017-04-17', '2017-05-02', '2017-05-30', '2017-07-05', '2017-09-05', '2017-10-10', '2017-11-13',
    '2017-11-24', '2017-12-27', '2018-01-02', '2018-01-16', '2018-02-20', '2018-04-02', '2018-05-08', '2018-05-29',
    '2018-07-05', '2018-09-04', '2018-10-09', '2018-11-13', '2018-11-23', '2018-12-27', '2019-01-02', '2019-01-22',
    '2019-02-19', '2019-04-22', '2019-05-07', '2019-05-28', '2019-07-05', '2019-09-03', '2019-10-15', '2019-11-12',
    '2019-11-29', '2019-12-27', '2020-01-02', '2020-01-21', '2020-02-18', '2020-04-13', '2020-05-11', '2020-05-26',
    '2020-07-06', '2020-09-08', '2020-10-13', '2020-11-12', '2020-11-27', '2020-12-29', '2021-01-04', '2021-01-19',
    '2021-02-16', '2021-04-05', '2021-05-04', '2021-06-01', '2021-06-21', '2021-07-06', '2021-09-07', '2021-10-12',
    '2021-11-12', '2021-11-26', '2021-12-29', '2022-01-04', '2022-01-18', '2022-02-22', '2022-04-18', '2022-05-03',
    '2022-05-31', '2022-06-06', '2022-06-21', '2022-07-05', '2022-09-06', '2022-09-20', '2022-10-11', '2022-11-14',
    '2022-11-25', '2022-12-28', '2023-01-03', '2023-01-17', '2023-02-21', '2023-04-10', '2023-05-02', '2023-05-09',
    '2023-05-30', '2023-06-20', '2023-07-05', '2023-09-05', '2023-10-10', '2023-11-13', '2023-11-24', '2023-12-27',
    '2024-01-02', '2024-01-16', '2024-02-20', '2024-04-01', '2024-05-07', '2024-05-28', '2024-06-20', '2024-07-05',
    '2024-09-03', '2024-10-15', '2024-11-12', '2024-11-29', '2024-12-27', '2025-01-02', '2025-01-21', '2025-02-18',
    '2025-04-21', '2025-05-06', '2025-05-27', '2025-06-20', '2025-07-07', '2025-09-02', '2025-10-14', '2025-11-12',
    '2025-11-28', '2025-12-29', '2026-01-02', '2026-01-20', '2026-02-17', '2026-04-06', '2026-05-05', '2026-05-26',
    '2026-06-22', '2026-07-06', '2026-09-08', '2026-10-13', '2026-11-12', '2026-11-27', '2026-12-29', '2027-01-04',
    '2027-01-19', '2027-02-16', '2027-03-29', '2027-05-04', '2027-06-01', '2027-06-21', '2027-07-06', '2027-09-07',
    '2027-10-12', '2027-11-12', '2027-11-26', '2027-12-29'])

FOMC_SIZE, FOMC_STOP, FOMC_CLOSE_MIN = 1.0, 1.0, 20 * 60 + 55      # v1.06 extra trade; v1.14: FULL size (was 0.5)
SEC_SIZE, SEC_STOP, SEC_TGT = 1.0, 1.0, 0.2                         # v1.14 second trade: same side as the main trade, stop 1.0 x range, target 0.2 x stop, no lock, close 23:45
FOMC_DAYS = frozenset([
    '2010-08-10', '2010-09-21', '2010-11-03', '2010-12-14', '2011-01-26', '2011-03-15', '2011-04-27', '2011-06-22',
    '2011-08-09', '2011-09-21', '2011-11-02', '2011-12-13', '2012-01-25', '2012-03-13', '2012-04-25', '2012-06-20',
    '2012-08-01', '2012-09-13', '2012-10-24', '2012-12-12', '2013-01-30', '2013-03-20', '2013-05-01', '2013-06-19',
    '2013-07-31', '2013-09-18', '2013-10-30', '2013-12-18', '2014-01-29', '2014-03-19', '2014-04-30', '2014-06-18',
    '2014-07-30', '2014-09-17', '2014-10-29', '2014-12-17', '2015-01-28', '2015-03-18', '2015-04-29', '2015-06-17',
    '2015-07-29', '2015-09-17', '2015-10-28', '2015-12-16', '2016-01-27', '2016-03-16', '2016-04-27', '2016-06-15',
    '2016-07-27', '2016-09-21', '2016-11-02', '2016-12-14', '2017-02-01', '2017-03-15', '2017-05-03', '2017-06-14',
    '2017-07-26', '2017-09-20', '2017-11-01', '2017-12-13', '2018-01-31', '2018-03-21', '2018-05-02', '2018-06-13',
    '2018-08-01', '2018-09-26', '2018-11-08', '2018-12-19', '2019-01-30', '2019-03-20', '2019-05-01', '2019-06-19',
    '2019-07-31', '2019-09-18', '2019-10-30', '2019-12-11', '2020-01-29', '2020-04-29', '2020-06-10', '2020-07-29',
    '2020-09-16', '2020-11-05', '2020-12-16', '2021-01-27', '2021-03-17', '2021-04-28', '2021-06-16', '2021-07-28',
    '2021-09-22', '2021-11-03', '2021-12-15', '2022-01-26', '2022-03-16', '2022-05-04', '2022-06-15', '2022-07-27',
    '2022-09-21', '2022-11-02', '2022-12-14', '2023-02-01', '2023-03-22', '2023-05-03', '2023-06-14', '2023-07-26',
    '2023-09-20', '2023-11-01', '2023-12-13', '2024-01-31', '2024-03-20', '2024-05-01', '2024-06-12', '2024-07-31',
    '2024-09-18', '2024-11-07', '2024-12-18', '2025-01-29', '2025-03-19', '2025-05-07', '2025-06-18', '2025-07-30',
    '2025-09-17', '2025-10-29', '2025-12-10', '2026-01-28', '2026-03-18', '2026-04-29', '2026-06-17', '2026-07-29',
    '2026-09-16', '2026-10-28', '2026-12-09', '2027-01-27', '2027-03-17', '2027-04-28', '2027-06-09', '2027-07-28',
    '2027-09-15', '2027-10-27', '2027-12-08'])

def is_fomc_day(day):
    """v1.06: True on an FOMC statement day (list = the EA's fmD list, 2010-2027)."""
    return str(pd.Timestamp(day).date()) in FOMC_DAYS

def is_post_holiday(day):
    """v1.05: True on the weekday after a UK or US holiday (list = the EA's hpD list, 2010-2027)."""
    return str(pd.Timestamp(day).date()) in POST_HOL

REG_W, REG_MIN, BUSY_Q, CALM_Q = 250, 120, 0.8, 0.5
BUSY_STOP, BUSY_TGT, LOCK_AT, LOCK_PX, DIV_X = 1.25, 1.5, 0.25, 0.0005, 0.3     # v1.08: calm lock 0.35 -> 0.25
CALM_TGT, TUE_LOCK_AT = 0.0, 0.2                 # v1.08: calm days no target; Tuesday lock at +0.2 x stop (any main layer)
Q6, Q7 = 0.3, 0.1                                # v1.08 layers 6 / 7 thresholds
Q_AUD = 0.10                                     # v1.09 AUD calm flip threshold
VOTE_B, VOTE_C, VOTE_D_BUY, VOTE_D_SELL = 0.8, 0.8, -1.1182, 1.2129   # v1.12 calm vote (EA rows 47-50)

def rank_pct(v, win=52, minp=26):
    """rolling 52-week percentile of the newest value = pandas rolling(52, min_periods=26).rank(pct=True) (average ties)."""
    v = np.asarray(v, float); out = np.full(len(v), np.nan)
    for i in range(len(v)):
        w = v[max(0, i - win + 1):i + 1]; w = w[np.isfinite(w)]
        if len(w) < minp or not np.isfinite(v[i]): continue
        out[i] = (np.sum(w < v[i]) + (np.sum(w == v[i]) + 1) / 2) / len(w)
    return out

def codes(W):
    """W: weekly DataFrame indexed by report date with oi, lev_l, lev_s, nr_l, nr_s. Returns a DataFrame with the percentiles and
    code = +-1 / +-2 / +-3 (sign = BUY / SELL, number = layer), 0 = no trade."""
    W = W.sort_index(); lev = (W.lev_l - W.lev_s) / W.oi; nr = (W.nr_l - W.nr_s) / W.oi
    lp, npc, ncp = rank_pct(lev.values), rank_pct(nr.values), rank_pct(nr.diff().values)
    f = lambda p, q: np.where(p >= 1 - q, -1, np.where(p <= q, 1, 0))
    t1, t2, t3 = f(lp, Q1), f(npc, Q2), f(ncp, Q3)
    c = np.where(t1 != 0, t1, np.where(t2 != 0, 2 * t2, 3 * t3))
    return pd.DataFrame(dict(lev=lev, nr=nr, levp=lp, nrp=npc, nrcp=ncp, code=c), index=W.index)

def code_for(C, day):
    """the code that applies on broker day `day`: latest report with report date + 6 days <= day. Returns (code, report date) or (0, None)."""
    if C is None or not len(C): return 0, None
    use = C.index + pd.Timedelta(days=6); i = int(use.searchsorted(pd.Timestamp(day), side='right')) - 1
    if i < 0: return 0, None
    return int(C.code.values[i]), C.index[i]

def eur_codes(W):
    """W: weekly EURO FX TFF rows (oi, lev_l, lev_s) by report date -> levp + code +1 (funds long euro: BUY GBP/USD) / -1 / 0 (layer 5 follows them)."""
    W = W.sort_index(); lev = (W.lev_l - W.lev_s) / W.oi; p = rank_pct(lev.values)
    return pd.DataFrame(dict(lev=lev, levp=p, code=np.where(p >= 1 - Q5, 1, np.where(p <= Q5, -1, 0))), index=W.index)

def pct_strict(v, win=52, minp=40):
    """v1.08 research percentile = pandas rolling(52, min_periods=40).apply(lambda w: (w < w[-1]).mean(), raw=True)."""
    v = np.asarray(v, float); out = np.full(len(v), np.nan)
    for i in range(len(v)):
        w = v[max(0, i - win + 1):i + 1]
        if np.isfinite(w).sum() < minp or not np.isfinite(v[i]): continue
        out[i] = float(np.mean(w < v[i]))
    return out

def am_codes(W):
    """v1.08 layer 6: W = weekly EURO FX rows (oi, am_l, am_s) by report date -> amcp + code +1 (asset managers added: BUY GBP/USD) / -1 / 0."""
    W = W.sort_index(); am = (W.am_l - W.am_s) / W.oi; p = pct_strict(am.diff().values)
    return pd.DataFrame(dict(am=am, amcp=p, code=np.where(p >= 1 - Q6, 1, np.where(p <= Q6, -1, 0))), index=W.index)

def or_codes(W):
    """v1.08 layer 7: W = weekly British Pound rows (oi, or_l, or_s) -> orp + code (FADE: top 10% -> -1 SELL, bottom 10% -> +1 BUY)."""
    W = W.sort_index(); orr = (W.or_l - W.or_s) / W.oi; p = pct_strict(orr.values)
    return pd.DataFrame(dict(orr=orr, orp=p, code=np.where(p >= 1 - Q7, -1, np.where(p <= Q7, 1, 0))), index=W.index)

def aud_codes(W):
    """v1.09: W = weekly AUSTRALIAN DOLLAR TFF rows (oi, lev_l, lev_s) -> audcp + code +1 (funds added a lot: BUY GBP/USD) / -1 / 0."""
    W = W.sort_index(); lev = (W.lev_l - W.lev_s) / W.oi; p = pct_strict(lev.diff().values)
    return pd.DataFrame(dict(lev=lev, audcp=p, code=np.where(p >= 1 - Q_AUD, 1, np.where(p <= Q_AUD, -1, 0))), index=W.index)

def aud_flip(code, md, acode):
    """v1.09: on calm days (md calm / calm_gap) a non-zero AUD code that disagrees with our side replaces it. Returns (code, flipped)."""
    if code and acode and md in ('calm', 'calm_gap') and np.sign(acode) != np.sign(code): return int(np.sign(acode)) * abs(int(code)), True
    return int(code), False

def calm_vote(pre_h, pre_l, o10, prev, c3, A):
    """v1.12 calm-day vote (EA CalmVote with Vote_Use_Macro=false). pre_h / pre_l = today's high / low before 10:00 broker,
    o10 = 10:00 open, prev = yesterday's (o, h, l, c), c3 = close 3 weekdays back, A = 14-day range. Returns (sign of B+C+D, (b, c, d))."""
    f = lambda x: x is not None and np.isfinite(x)
    b = c = d = 0
    if f(pre_h) and f(pre_l) and f(o10) and pre_h > pre_l:
        ap = (o10 - pre_l) / (pre_h - pre_l) * 2 - 1; b = -1 if ap >= VOTE_B else 1 if ap <= -VOTE_B else 0
    if prev is not None and all(f(x) for x in prev) and prev[1] > prev[2]:
        pb = (prev[3] - prev[0]) / (prev[1] - prev[2]); c = -1 if pb >= VOTE_C else 1 if pb <= -VOTE_C else 0
    if f(c3) and f(o10) and f(A) and A > 0:
        m3 = (o10 - c3) / A; d = -1 if m3 >= VOTE_D_SELL else 1 if m3 <= VOTE_D_BUY else 0
    return int(np.sign(b + c + d)), (b, c, d)

def vote_flip(code, md, aflip, vote):
    """v1.12: on calm days not already flipped by the AUD rule, a vote against our side replaces it. Returns (code, flipped)."""
    if code and vote and not aflip and md in ('calm', 'calm_gap', 'nonews') and np.sign(vote) != np.sign(code): return int(np.sign(vote)) * abs(int(code)), True   # v1.13: also news-free days
    return int(code), False

NONEWS_LOCK_AT = 0.2                             # v1.13 (25 Nov 2026, MT4 his run 15): news-free normal day -> calm rules, lock at +0.2 x stop

def no_news(events, day):
    """v1.13: True = no High-impact GBP or USD event on `day` in the Forex Factory week calendar (docs/calendar.json);
    False = there is one; None = the calendar does not cover the day (rule off -> v1.12 rules).
    Day key = the event's calendar date in Asia/Tehran time, the same key the MT4 date list was built from (Forex Factory history file)."""
    key = str(pd.Timestamp(day).date()); seen = set(); hit = False
    for e in events or []:
        try: k = str(pd.Timestamp(e['date']).tz_convert('Asia/Tehran').date())
        except Exception: continue
        seen.add(k)
        if k == key and str(e.get('impact', '')).lower().startswith('high') and e.get('country') in ('GBP', 'USD'): hit = True
    if not seen or not (min(seen) <= key <= max(seen)): return None
    return not hit

def eg_side(vals):
    """vals = EUR/GBP at 10:00 broker on the trading days BEFORE today, oldest first. Uses the newest 20 (= pandas rolling(20) z of
    yesterday's value). Returns (+1 BUY / -1 SELL / 0, z)."""
    v = np.asarray(vals, float)[-EG_W:]
    if len(v) < EG_W or not np.isfinite(v).all(): return 0, np.nan
    sd = v.std(ddof=1)
    if not sd > 0: return 0, np.nan
    z = (v[-1] - v.mean()) / sd
    return (1 if z > EG_Z else -1 if z < -EG_Z else 0), float(z)

def decide(gcode, eg, ecode, amcode=0, orcode=0):
    """v1.08 order: GBP layers 1-3, else layer 4 (EUR/GBP), else layer 5 (euro funds), else layer 6 (euro asset managers, desk code 8),
    else layer 7 (GBP other reportables, desk code 9). Returns code +-1..+-5, +-8, +-9 or 0."""
    if gcode: return int(gcode)
    if eg: return 4 * int(eg)
    if ecode: return 5 * int(ecode)
    if amcode: return 8 * int(amcode)
    return 9 * int(orcode)

def range_hist(daily, day):
    """A (14-day average high-low of the days BEFORE each day) for every stored weekday up to and including `day` (oldest first)."""
    d = daily[(daily.index <= pd.Timestamp(day)) & (daily.index.dayofweek < 5)].sort_index()
    r = (d.h - d.l); A = r.rolling(RANGE_DAYS).mean().shift(1)
    if pd.Timestamp(day) not in d.index:                                   # today not stored yet: append today's A from the last 14 days
        A = pd.concat([A, pd.Series([r.iloc[-RANGE_DAYS:].mean() if len(r) >= RANGE_DAYS else np.nan], index=[pd.Timestamp(day)])])
    return A.dropna()

def regime_pct(A_hist):
    """percentile of the newest A among the newest 250 (incl. itself), average ties = pandas rolling(250, min_periods=120).rank(pct=True)."""
    v = np.asarray(A_hist, float)[-REG_W:]
    if len(v) < REG_MIN or not np.isfinite(v[-1]): return np.nan
    return float((np.sum(v < v[-1]) + (np.sum(v == v[-1]) + 1) / 2) / len(v))

def gap_div(g0, g10, e0, e10, A, eA):
    """GBP move 00:00->10:00 in its 14-day range minus EUR move in its own 14-day range."""
    try: return float((g10 - g0) / A - (e10 - e0) / eA)
    except Exception: return np.nan

def mode(code, pct, div):
    """v1.04 trade shape for the day: returns (code, k_stop, t_target, lock, name). code may flip on calm days."""
    lay = abs(int(code))
    if code == 0 or lay > 3 or not np.isfinite(pct): return int(code), STOP_X, TGT_X, False, 'normal'
    if pct >= BUSY_Q: return int(code), BUSY_STOP, BUSY_TGT, False, 'busy'
    if pct < CALM_Q:
        if np.isfinite(div) and abs(div) >= DIV_X: return (-1 if div > 0 else 1) * lay, STOP_X, CALM_TGT, True, 'calm_gap'
        return int(code), STOP_X, CALM_TGT, True, 'calm'
    return int(code), STOP_X, TGT_X, False, 'normal'

def avg_range(daily, day):
    """14-day average daily high-low of the weekdays BEFORE `day` (daily: index broker dates, columns h, l). NaN if fewer than 14 days."""
    d = daily[(daily.index < pd.Timestamp(day)) & (daily.index.dayofweek < 5)]
    if len(d) < RANGE_DAYS: return np.nan
    return float((d.h - d.l).iloc[-RANGE_DAYS:].mean())

def trade(b, day, code, A, now=None, cost=COST, k=STOP_X, tx=TGT_X, lock=False, close_min=CLOSE_MIN, lock_at=LOCK_AT):
    """b = the day's closed minute bars (index broker time, columns o h l c, bid). Returns a trade dict or None.
    status: open / target / stopped / eod (23:45 close) / close_now (day over, no 23:45 bar = catch-up close)."""
    if code == 0 or not np.isfinite(A) or A <= 0 or not len(b): return None
    day = pd.Timestamp(day); t0 = day + pd.Timedelta(minutes=ENTRY_MIN); te = day + pd.Timedelta(minutes=close_min)
    a = int(b.index.searchsorted(t0))
    if a >= len(b) or b.index[a] - t0 > pd.Timedelta(minutes=ENTRY_LATE): return None    # no bar 10:00-10:05 -> no trade (as the EA)
    s = 1 if code > 0 else -1; en = float(b.o.values[a]); sd = k * A
    st, tg = en - s * sd, (en + s * tx * sd if tx > 0 else None)   # v1.05: tx <= 0 = no target
    e = int(b.index.searchsorted(te))                                                      # first bar at/after 23:45 (exit at its open)
    H, L = b.h.values[a:e], b.l.values[a:e]
    lk_px, lk_st = en + s * lock_at * sd, en + s * LOCK_PX
    out = dict(t=b.index[a], dir=s, layer=abs(code), entry=en, sd=sd, A=A, stop=st, stop0=st, target=tg, exit=None, exit_t=None, status='open', pips=None,
               lock=bool(lock), lock_px=lk_px if lock else None, lock_stop=lk_st if lock else None, locked=False, locked_t=None)
    cur = st; hit = None
    for j in range(len(H)):                                                 # same order as the research: stop, target, then the lock (next minute on)
        if (L[j] <= cur) if s > 0 else (H[j] >= cur): hit = ('stopped', cur, j); break
        if tg is not None and ((H[j] >= tg) if s > 0 else (L[j] <= tg)): hit = ('target', tg, j); break
        if lock and not out['locked'] and ((H[j] >= lk_px) if s > 0 else (L[j] <= lk_px)):
            out.update(locked=True, locked_t=b.index[a + j], stop=lk_st); cur = lk_st
    if hit:
        out.update(status=hit[0], exit=hit[1], exit_t=b.index[a + hit[2]])
    elif e < len(b):
        out.update(status='eod', exit=float(b.o.values[e]), exit_t=b.index[e])
    elif now is not None and pd.Timestamp(now) >= day + pd.Timedelta(days=1):                # day over without a 23:45 bar
        out.update(status='close_now', exit=float(b.c.values[-1]), exit_t=b.index[-1])
    if out['exit'] is not None: out['pips'] = (s * (out['exit'] - en) - cost) * 1e4
    return out
