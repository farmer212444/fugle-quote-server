"""PIT admission and execution accounting; no invented live performance."""
import math,re
from .evidence import timestamp

def admission(snapshot,signal_at):
    cut=timestamp(signal_at);reasons=[]
    if not snapshot.get('universe_membership_verified'):reasons.append('CONTEMPORANEOUS_UNIVERSE_UNVERIFIED')
    for field in ('model_created_at','estimate_created_at'):
        try:
            if timestamp(snapshot[field])>cut:reasons.append('FUTURE_'+field.upper())
        except (KeyError,ValueError,TypeError):reasons.append('MISSING_'+field.upper())
    if not snapshot.get('inputs'):reasons.append('INPUT_PUBLICATION_HISTORY_MISSING')
    for source in snapshot.get('inputs',[]):
        try:
            if not re.fullmatch('[0-9a-f]{64}',source.get('sha256','')):reasons.append('INPUT_HASH_MISSING')
            if timestamp(source['published_at'])>cut:reasons.append('UNPUBLISHED_INPUT')
            if timestamp(source['revision_at'])>cut:reasons.append('RESTATED_DATA_FROM_FUTURE')
        except (KeyError,ValueError,TypeError):reasons.append('INPUT_TIME_MISSING')
    policy=snapshot.get('cost_policy') or {}
    if any(not isinstance(policy.get(k),(int,float)) or not math.isfinite(policy[k]) or not 0<=policy[k]<1 for k in ('buy_fee_rate','sell_fee_rate','sell_tax_rate')):reasons.append('EXPLICIT_COST_POLICY_MISSING')
    return dict(admitted=not reasons,reasons=sorted(set(reasons)))

def event_return(snapshot,bars,signal_at,exit_at,actions):
    check=admission(snapshot,signal_at)
    if not check['admitted']:raise ValueError(str(check['reasons']))
    signal=timestamp(signal_at);end=timestamp(exit_at)
    eligible=sorted([b for b in bars if timestamp(b['open_at'])>signal and timestamp(b['close_at'])<=end],key=lambda b:timestamp(b['open_at']))
    if not eligible:raise ValueError('NO_EXECUTABLE_SESSION')
    first,last=eligible[0],eligible[-1];shares=1.;cash=0.
    for a in sorted(actions,key=lambda a:timestamp(a['effective_at'])):
        if not timestamp(first['open_at'])<timestamp(a['effective_at'])<=timestamp(last['close_at']):continue
        if a['type']=='split':shares*=a['ratio']
        elif a['type']=='cash_dividend':cash+=shares*a['per_share']
        else:raise ValueError('UNHANDLED_CORPORATE_ACTION')
    c=snapshot['cost_policy'];paid=first['open']*(1+c['buy_fee_rate']);received=shares*last['close']*(1-c['sell_fee_rate']-c['sell_tax_rate'])+cash
    return dict(entry_at=first['open_at'],exit_at=last['close_at'],ending_shares=shares,dividend_cash=cash,total_return_pct=(received/paid-1)*100,
      event_return_only_not_portfolio_CAGR=True)


def _reviewed_windows(row, root, asof):
    """Read reviewed outcomes directly from a certificate's archived source."""
    import datetime as dt
    import hashlib, json
    from pathlib import Path
    from .evidence import certify, verify_certificate_archives
    code, period = row['code'], row['financial_period']
    gates = {k: row['gates'][k] for k in ('point_in_time', 'out_of_sample_validation')}
    verify_certificate_archives(dict(code=code, gates=gates), root)
    decision = certify(code, None, None, gates, asof, period)
    if not set(gates).issubset(decision['gates_passed']):
        raise ValueError('PIT_DECISION_NOT_CURRENT')
    gate = gates['out_of_sample_validation']
    sources = [s for s in gate['sources'] if s.get('role') == 'reviewed_net_windows']
    if len(sources) != 1:
        raise ValueError('ONE_REVIEWED_RETURN_ARCHIVE_REQUIRED')
    source = sources[0]
    raw = (Path(root) / source['archive_path']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != source['sha256']:
        raise ValueError('RETURN_ARCHIVE_CHANGED')
    doc = json.loads(raw)
    method = row['forecast_binding']['forecast_method_sha256']
    if (doc['schema'] != 'REVIEWED_PIT_WINDOWS_V1' or doc['issuer'] != code
            or doc['financial_period'] != period or not re.fullmatch('[0-9a-f]{64}', method)
            or doc['forecast_method_sha256'] != method or doc['benchmark'] != '0050'
            or doc['holding_sessions'] != 252 or not all(doc[k] is True for k in (
                'frozen_before_signal','historical_universe_verified','fees_tax_slippage_included',
                'corporate_actions_verified','complete_outcomes_including_losses'))):
        raise ValueError('RETURN_SCOPE_OR_METHOD_MISMATCH')
    cutoff = timestamp(source['available_at'])
    previous = None
    returns = []
    for window in doc['windows']:
        start, end = timestamp(window['signal_at']), timestamp(window['exit_at'])
        if not start < end <= cutoff or (previous and start <= previous):
            raise ValueError('FUTURE_OR_OVERLAPPING_WINDOW')
        # At most one exchange session per Taiwan calendar date.
        taipei = dt.timezone(dt.timedelta(hours=8))
        if (end.astimezone(taipei).date()-start.astimezone(taipei).date()).days < 252:
            raise ValueError('INSUFFICIENT_ELAPSED_DATES_FOR_252_SESSIONS')
        previous = end
        pair = (window['net_return'], window['benchmark_net_return'])
        if any(type(x) not in (int,float) or not math.isfinite(x) or x < -1 for x in pair):
            raise ValueError('INVALID_NET_RETURN')
        returns.append(pair)
    if not returns:
        raise ValueError('EMPTY_REVIEWED_RETURN_ARCHIVE')
    return dict(code=code, windows=len(returns), wins_vs_0050=sum(x>y for x,y in returns),
                mean_net_return=math.fsum(x for x,y in returns)/len(returns),
                mean_0050_net_return=math.fsum(y for x,y in returns)/len(returns),
                archive_sha256=source['sha256'])


def live_backtest_status(rows, *, root=None, asof=None):
    """Scope matches the comparable universe. Never extrapolate issuer results."""
    candidates = [r for r in rows if isinstance(r,dict) and r.get('rankable') is True]
    required = {'point_in_time','out_of_sample_validation'}
    reviewed, errors, failed = [], [], []
    for row in candidates:
        cert = row.get('certification') or {}
        if required.intersection(cert.get('gates_failed', [])):
            failed.append(row['code'])
            continue
        if (not required.issubset(cert.get('gates_passed', []))
                or required.intersection(cert.get('gates_pending', []))):
            continue
        try:
            reviewed.append(_reviewed_windows(row, root, asof))
        except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError) as exc:
            errors.append(dict(code=row.get('code'), reason=str(exc)[:120]))
    complete = bool(reviewed) and len({x['code'] for x in reviewed}) == len(candidates)
    status = ('REVIEWED_ISSUER_WINDOWS' if complete else 'PARTIAL_REVIEWED_WINDOWS' if reviewed
              else 'PIT_REVIEW_REQUIRED' if errors or failed else 'BLOCKED_MISSING_PIT_HISTORY')
    return dict(status=status, comparable_issuers=len(candidates), reviewed_issuers=len(reviewed),
                failed_issuer_codes=failed, rejected_archives=errors,
                scope='ISSUER_WINDOWS_ONLY_NOT_PORTFOLIO', reviewed_windows=reviewed,
                performance={'by_issuer':reviewed} if complete else None, estimated_hit_rate=None,
                missing=[] if complete else ['Current PIT and out-of-sample decisions with reviewed net windows'],
                accounting_holdout_is_stock_return_backtest=False)
