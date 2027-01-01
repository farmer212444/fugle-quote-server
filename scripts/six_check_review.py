"""Five fixed-screen names, six issuer checks, one separate strategy review."""
import math

if __package__:
    from .lean_value_inputs import MIN_ADV20, MIN_CASH_CONVERSION
else:
    from lean_value_inputs import MIN_ADV20, MIN_CASH_CONVERSION

LIMIT = 5
NAMES = ("財報可信度", "獲利品質", "現金流", "財務安全", "估值價差", "流動性")
LABEL = {"PASS":"通過", "PENDING":"待核", "FAIL":"未過"}


def numeric(v):
    return type(v) in (float,int) and math.isfinite(v)


def minimum(value, limit):
    if not numeric(value):
        return "PENDING"
    return "PASS" if value >= limit else "FAIL"


def check_issuer(row, audit, threshold):
    """Only consume effective decisions after the model has reopened stale gates."""
    cert = row.get("certification") or {}
    passed, failed, pending = (set(cert.get("gates_"+k) or []) for k in ("passed","failed","pending"))
    def evidence(*keys):
        if failed.intersection(keys):
            return "FAIL"
        return "PASS" if passed.issuperset(keys) and not pending.intersection(keys) else "PENDING"

    facts = audit.get("lean_facts") or {}
    net, ocf = facts.get("net_income_ttm_k"), facts.get("ocf_ttm_k")
    ratio = ocf/net if numeric(net) and net>0 and numeric(ocf) else None
    stored = facts.get("ocf_to_net_income")
    if not numeric(stored) or not numeric(ratio) or not math.isclose(stored,ratio,rel_tol=1e-9):
        ratio = None
    adv = facts.get("adv20_ntd")
    close = row.get("reference_close")
    base = row.get("base") or {}
    price = base.get("target_price")
    upside = (price/close-1)*100 if numeric(close) and close>0 and numeric(price) else None
    reported = row.get("scenario_upside_pct")
    if (not numeric(upside) or not numeric(reported) or
            not math.isclose(upside,reported,abs_tol=1e-7)):
        upside = None
    else:
        upside = reported
    volume = minimum(adv,MIN_ADV20)
    exit_check = evidence("tradability")
    liquid = ("FAIL" if "FAIL" in (volume,exit_check) else
              "PASS" if volume==exit_check=="PASS" else "PENDING")
    states = [
        evidence("original_eight_quarter_statements","auditor_scope"),
        evidence("nonoperating_components"),
        minimum(ratio,MIN_CASH_CONVERSION),
        evidence("fully_diluted_shares","cash_and_working_capital"),
        minimum(upside,threshold),
        liquid,
    ]
    insider = row.get("insider_sell_overlay") or {}
    exceptions = []
    if row.get("recommendation_blocked") is not False or (row.get("governance_review") or {}).get("blocks_recommendation"):
        exceptions.append("GOVERNANCE")
    if insider.get("tier")=="HIGH_REVIEW" or insider.get("needs_manual_review"):
        exceptions.append("INSIDER_REVIEW")
    if failed:
        exceptions.extend(sorted(failed))
    if audit.get("lean_exclusions") != []:
        exceptions.append("SCREEN_INCONSISTENT")
    if (not numeric(close) or close<=0 or facts.get("reference_close")!=close
            or not numeric(adv) or adv!=audit.get("adv20_ntd")):
        exceptions.append("QUOTE_OR_TURNOVER_UNVERIFIED")
    if row.get("rankable") is not True or row.get("exclusion_reasons"):
        exceptions.append("NOT_RANKABLE")
    notes = list(row.get("warning_flags") or [])
    if "management_promises" not in passed:
        notes.append("MANAGEMENT_DELIVERY_UNVERIFIED")
    if not insider.get("holder_identity_certified") or not insider.get("year_to_date_complete"):
        notes.append("INSIDER_IDENTITY_OR_COVERAGE_UNVERIFIED")
    if evidence("matched_peers_and_cycle","forecast_bridge")!="PASS":
        notes.append("VALUATION_ASSUMPTIONS_REQUIRE_REVIEW")
    # The existing signed decisions are reused. A missing field is never a pass.
    actions = ("核對原始財報、附註及會計師核閱範圍", "拆出匯兌、處分與減損，重算經常性獲利",
               "核對近四季現金流及合併淨利", "核對短債、營運資金、可轉債及稀釋股數",
               "重算情境價和收盤價差", "檢查買賣價差、部位參與率及退出天數")
    return dict(outstanding=[actions[i] for i,s in enumerate(states) if s!="PASS"],
                code=row["code"],market=row["market"],name=row.get("name"),
                checks=dict(zip(NAMES,states)), passed=states.count("PASS"),
                candidate=all(s=="PASS" for s in states) and not exceptions,
                exceptions=exceptions,warnings=notes,ocf_to_net_income=ratio,
                price_upside_pct=upside,adv20_ntd=adv,volume_check=volume,exit_check=exit_check,
                bear_upside_pct=(row.get("bear") or {}).get("price_upside_pct"),
                dividend_in_price_upside=False,legacy_formal_Aplus=row.get("formal_Aplus") is True)


def initial_screen(item):
    """Triage only. Turnover is not a verified liquidation plan."""
    checks = item["checks"]
    return (not item["exceptions"] and "FAIL" not in checks.values()
            and checks.get("現金流") == checks.get("估值價差") == item["volume_check"] == "PASS")


def evaluate(report, full, review):
    lane = review.get("research_only") or {}
    strategy = review.get("strategy_review_status")
    result = dict(schema="SIX_CHECK_REVIEW_V1",asof_price_date=report.get("asof_price_date"),
                  estimate_vintage=report.get("estimate_vintage"),strategy_status=strategy,
                  status="WAITING_FOR_MATCHED_SCREEN", rows=[],initial_screen_codes=[],candidates=[],ready_for_formal_review=[],
                  formal_Aplus_created=0,automatic_deployment=False)
    if (lane.get("status")!="RESEARCH_ONLY" or review.get("source_errors")
            or any(not report.get(k) or report[k]!=full.get(k)
                   for k in ("model","estimate_vintage","asof_price_date"))
            or (full.get("price_freshness") or {}).get("equity_source_may_be_stale") is not False):
        return result
    threshold = (full.get("policy") or {}).get("Aplus_price_upside_pct")
    if not numeric(threshold) or threshold < 30:
        return result
    def key(r):
        return r["market"],r["code"]
    rows, audit = full.get("all_model_rows") or [],report.get("lean_screen_audit") or []
    idx, src = {key(r):r for r in rows},{key(r):r for r in audit}
    focus = [key(r) for r in lane["candidates"][:LIMIT]]
    if (len(idx)!=len(rows) or len(src)!=len(audit) or len(set(focus))!=len(focus)
            or not set(focus)<=idx.keys() or not set(focus)<=src.keys()
            or any(idx[k].get("price_date")!=report["asof_price_date"] for k in focus)):
        return dict(result,status="UNMATCHED_OR_DUPLICATE_ISSUER")
    # Keep the registered portfolio order. No re-ranking after observing outcomes.
    items = [check_issuer(idx[k],src[k],threshold) for k in focus]
    qualified = [x["code"] for x in items if x["candidate"]]
    ready = strategy=="BOTH_DIAGNOSTIC_HURDLES_MET_MANUAL_REVIEW_ONLY"
    return dict(result,status="REVIEW_ONLY",rows=items,candidates=qualified,
                initial_screen_codes=[x["code"] for x in items if initial_screen(x)],
                deferred=max(0,len(lane["candidates"])-LIMIT),
                checks={s:sum(list(x["checks"].values()).count(s) for x in items) for s in LABEL},
                ready_for_formal_review=qualified if ready else [])


def markdown(data):
    lines=["# A+ 六項優先覆核","",f"收盤日 {data['asof_price_date']}　｜　策略狀態 {data['strategy_status']}",
           "", "三項初篩（現金流、估值價差、成交額）通過且無已知攔截項目的研究名單",
           "、".join(data["initial_screen_codes"]) or ("無" if data["rows"] else "待核"),
           "", "固定策略順序，至多五家。六項通過才列候選，正式認證另需策略驗證及獨立覆核。","",
           "|公司|"+"|".join(NAMES)+"|候選|","|---|"+"---|"*7]
    for r in data["rows"]:
        name=str(r["name"]).replace("|","／").replace("\n"," ")
        lines.append(f"|{r['code']} {name}|"+"|".join(LABEL[v] for v in r["checks"].values())+
                     ("|是|" if r["candidate"] else "|否|"))
    if not data["rows"]:
        lines.append("\n本期沒有可列示資料，狀態為 "+data["status"])
    lines += ["","|公司|近四季營業現金流／淨利|基本情境價差|20 日成交額中位數（萬元）|退出能力|",
              "|---|---:|---:|---:|---|"]
    def fmt(v,m):
        return f"{v*m:,.1f}" if numeric(v) else "待核"
    for r in data["rows"]:
        lines.append(f"|{r['code']}|{fmt(r['ocf_to_net_income'],100)}%|{fmt(r['price_upside_pct'],1)}%|"+
                     f"{fmt(r['adv20_ntd'],.0001)}|{LABEL[r['exit_check']]}|")
    lines += ["","價差未含股息及交易成本，通過只表示達到價格門檻。成交額達標仍須核對價差、參與率及退出能力。",
              "待核項目保留未知。重大風險阻擋候選，個股風險和警示見同批年度報告的 six_check_review。",""]
    if data["rows"]:
        lines += ["## 待辦項目",""]
        for r in data["rows"]:
            steps = r["outstanding"] + r["exceptions"]
            lines.append("- "+r["code"]+"　"+("、".join(steps) if steps else "六項通過，等待策略層審查"))
    return "\n".join(lines)
