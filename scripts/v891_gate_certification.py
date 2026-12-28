#!/usr/bin/env python3
"""V8.9.1 evidence-to-certificate admission + per-issuer completion diagnostics.

This DOES NOT infer PASS from bulk financial mirrors, source URLs, hash receipts,
20 daily close prices, estimated upside, or unreviewed notes. Formal PASS/FAIL
comes only from dated reviewer-attested packs with locally archived matching
original bytes and a source identity review. Issuance is fully automated once
those source+review requirements actually exist. No trades or forecasts change.
"""
import argparse
import collections
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tw_model_v880.evidence import GATES, certify, timestamp, verify_certificate_archives
from tw_model_v880.contracts import OBLIGATIONS
from scripts.v896_original_archive import validate_bundle, original_quarter_coverage
from scripts.tsmc_original_statements import validate_archive as validate_tsmc_originals
from scripts.honhai_original_statements import validate_archive as validate_honhai_originals
from scripts.ensure_research_current import full_result_reasons

MANUAL_REVIEW_GATES = frozenset((
    "matched_peers_and_cycle", "management_promises", "auditor_scope",
    "forecast_bridge", "insider_claims", "point_in_time",
    "out_of_sample_validation", "nonoperating_components",
    "cash_and_working_capital", "dividend_window", "fully_diluted_shares",
    "original_eight_quarter_statements", "tradability",
))
STATUS_RANK = {"NOT_PROBED":0, "SOURCE_MISSING":1, "MIRROR_CAPTURED":2,
               "SOURCE_CAPTURED":3, "REVIEW_PENDING":4,
               "FORMAL_FAIL":5, "FORMAL_PASS":6}
CODE_RE = re.compile(r"[0-9]{4,6}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
GATE_LABELS = dict(zip(GATES, (
    "八季原始財報與附註", "現金流與營運資金", "業外組成", "完整稀釋股數",
    "匹配同業與景氣", "管理承諾兌現", "會計師核閱範圍", "連續可交易性",
    "目標年度營運推導", "內部人申報", "股利適用時窗", "公告與修訂時間", "樣本外驗證")))
MODEL_REASON_TEXT = {
    "KEY_VALUES_RECONCILED_NOT_FULL_NOTES_AUDIT": "主要數值已勾稽，完整四表及附註待核",
    "LATEST_SELF_REPORT_IS_NOT_REVIEWED_QUARTERLY_STATEMENTS": "最新自結不能取代完整核閱季報",
    "NEGATIVE_OCF_REQUIRES_CYCLE_AND_FUNDING_REVIEW": "負營業現金流須拆解營運資金、擴產與資金來源",
    "MULTI_PERIOD_WORKING_CAPITAL_AND_LIQUIDITY_REVIEW_REQUIRED": "多期營運資金及流動性對帳待核",
    "SOURCE_CHECK_OR_ISSUER_RECONCILIATION_REQUIRED": "原始證據、公司別勾稽與核閱紀錄待補",
    "SINGLE_DAY_QUOTE_IS_NOT_CONTINUOUS_TRADABILITY_CERTIFICATION": "成交額資料不能取代價差與清倉能力驗證",
    "HISTORICAL_SCOPE_AND_NOTES_SIGNOFF_REQUIRED": "歷史核閱範圍與完整附註待核",
    "LATEST_EARNINGS_EVENT_REBASED_ISSUER_2027_OPERATING_BRIDGE_REQUIRED": "納入最新自結後，目標年度營運推導仍須重新核對",
}

def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def write_if_changed(p, s):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and p.read_text(encoding="utf-8") == s:
        return False
    fd, temporary = tempfile.mkstemp(prefix=p.name+".", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(s)
        os.replace(temporary, p)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return True

def strong_iso(s):
    if not isinstance(s, str):
        raise ValueError("EVIDENCE_TIMESTAMP_MISSING")
    return timestamp(s)

def validate_review_pack(pack, path, data_root, cutoff, financial_period):
    """Fail closed: every certificate source must have archived checked bytes."""
    code = pack.get("code")
    if not isinstance(code,str) or not CODE_RE.fullmatch(code) or path.stem != code:
        raise ValueError("REVIEW_PACK_ISSUER_PATH_MISMATCH")
    if pack.get("financial_period") != financial_period:
        raise ValueError("REVIEW_PACK_FINANCIAL_PERIOD_STALE")
    gates = pack.get("gates")
    if not isinstance(gates,dict) or not gates:
        raise ValueError("REVIEW_PACK_EMPTY")
    assembled = {}
    root = Path(data_root).resolve()
    for name, item in gates.items():
        if name not in GATES or not isinstance(item,dict):
            raise ValueError("REVIEW_PACK_UNKNOWN_GATE")
        status=item.get("status")
        if status not in ("PASS","FAIL"):
            raise ValueError("REVIEW_PACK_NOT_AN_EXPLICIT_DECISION")
        if item.get("issuer") != code or item.get("financial_period") != financial_period:
            raise ValueError("REVIEW_GATE_IDENTITY_MISMATCH")
        checked=strong_iso(item.get("checked_at"))
        start=strong_iso(item.get("available_at"))
        expiry=strong_iso(item.get("expires_at"))
        if not start <= checked <= cutoff <= expiry:
            raise ValueError("REVIEW_GATE_TIME_EXPIRED_OR_FUTURE")
        if not isinstance(item.get("method"),str) or len(item["method"].strip())<15:
            raise ValueError("REVIEW_GATE_METHOD_NOT_AUDITABLE")
        if item.get("review_completed") is not True:
            raise ValueError("REVIEW_GATE_NOT_REVIEWED")
        reviewer=item.get("reviewer_id")
        if name in MANUAL_REVIEW_GATES and (not isinstance(reviewer,str) or len(reviewer.strip())<3):
            raise ValueError("REVIEW_GATE_NAMED_REVIEWER_REQUIRED")
        if not isinstance(item.get("review_note"),str) or len(item["review_note"].strip())<15:
            raise ValueError("REVIEW_GATE_SIGNOFF_RATIONALE_REQUIRED")
        if item.get("source_identity_reviewed") is not True:
            raise ValueError("REVIEW_GATE_SOURCE_IDENTITY_NOT_VERIFIED")
        sources=item.get("sources")
        if not isinstance(sources,list) or not sources:
            raise ValueError("REVIEW_GATE_ORIGINAL_SOURCES_REQUIRED")
        cert_sources=[]
        for src in sources:
            if not isinstance(src,dict) or src.get("origin_authenticated") is not True:
                raise ValueError("REVIEW_SOURCE_ORIGIN_NOT_ATTESTED")
            url=src.get("url")
            sha=src.get("sha256")
            file_path=src.get("archive_path")
            if not isinstance(url,str) or not url.startswith("https://"):
                raise ValueError("REVIEW_SOURCE_URL_MISSING")
            if not isinstance(sha,str) or not SHA_RE.fullmatch(sha):
                raise ValueError("REVIEW_SOURCE_HASH_INVALID")
            if not isinstance(file_path,str) or not file_path:
                raise ValueError("REVIEW_SOURCE_ARCHIVED_BYTES_REQUIRED")
            rel=Path(file_path)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("REVIEW_SOURCE_UNSAFE_ARCHIVE_PATH")
            orig=(root/rel).resolve()
            if orig == root or root not in orig.parents or not orig.is_file():
                raise ValueError("REVIEW_SOURCE_ARCHIVE_MISSING_OR_ESCAPES_ROOT")
            if hashlib.sha256(orig.read_bytes()).hexdigest() != sha:
                raise ValueError("REVIEW_SOURCE_ARCHIVE_HASH_MISMATCH")
            if strong_iso(src.get("available_at"))>checked:
                raise ValueError("REVIEW_SOURCE_NOT_PUBLISHED_AT_SIGNOFF")
            cert_sources.append(dict(url=url,sha256=sha,origin_authenticated=True,
                                     archive_path=file_path,available_at=src["available_at"]))
            if name=="out_of_sample_validation" and src.get("role")=="reviewed_net_windows":
                cert_sources[-1]["role"]="reviewed_net_windows"
        assembled[name]=dict(
            issuer=code,financial_period=financial_period,status=status,
            reason=item["review_note"].strip(),method=item["method"].strip(),
            reviewed_by=reviewer,checked_at=item["checked_at"],
            available_at=item["available_at"],expires_at=item["expires_at"],
            sources=cert_sources,
            original_archive_sha256_recomputed=True,
            human_source_identity_review_documented=True,
            **({"stress_verified":True} if name=="fully_diluted_shares" and item.get("stress_verified") is True else {}),
            **({"materiality_assessment_complete":True} if name=="auditor_scope" and item.get("materiality_assessment_complete") is True else {}),
            **({"margin_normalization_review_complete":True} if name=="forecast_bridge" and item.get("margin_normalization_review_complete") is True else {}),
            **({"model_code_sha256":item.get("model_code_sha256"),
                "target_date":item.get("target_date"),
                "reference_price_date":item.get("reference_price_date"),
                "forecast_contract_version":item.get("forecast_contract_version"),
                "forecast_input_sha256":item.get("forecast_input_sha256"),
                "forecast_method_sha256":item.get("forecast_method_sha256")} if name=="forecast_bridge" else {}),
            **({"forecast_denominator_shares":item.get("forecast_denominator_shares")} if name=="fully_diluted_shares" else {}),
            **({"multi_session_liquidity_verified":item.get("multi_session_liquidity_verified"),
                "exit_capacity_verified":item.get("exit_capacity_verified")} if name=="tradability" else {})
        )
    return {"code":code,"financial_period":financial_period,
            "source":"DATED_REVIEWED_ORIGINALS_WITH_LOCALLY_RECOMPUTED_HASHES",
            "independent_legal_attestation":False,"gates":assembled}

def emit_certificates(root, cutoff, period):
    reviews = root/"evidence"/"v880"/"review_packs"
    certificates = root/"evidence"/"v880"/"certificates"
    reports=[]
    for p in sorted(reviews.glob("*.json")):
        out=certificates/(p.stem+".json")
        try:
            pack=load(p)
            if not isinstance(pack,dict):
                raise ValueError("REVIEW_PACK_INVALID_DOCUMENT")
            # Check the envelope once, before admitting gates independently.
            if (not isinstance(pack.get("code"),str) or not CODE_RE.fullmatch(pack["code"])
                    or p.stem!=pack["code"]):
                raise ValueError("REVIEW_PACK_ISSUER_PATH_MISMATCH")
            if pack.get("financial_period")!=period:
                raise ValueError("REVIEW_PACK_FINANCIAL_PERIOD_STALE")
            gates=pack.get("gates")
            if not isinstance(gates,dict) or not gates:
                raise ValueError("REVIEW_PACK_EMPTY")
            accepted={}
            rejected={}
            cert=None
            for name,item in gates.items():
                try:
                    # Same original-source, time and named-review predicates;
                    # one incomplete gate must not discard another valid FAIL
                    # or PASS. Never merge back decisions from the old pack.
                    single=dict(code=pack["code"],financial_period=period,gates={name:item})
                    checked=validate_review_pack(single,p,root,cutoff,period)
                    accepted.update(checked["gates"])
                    cert=checked
                except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
                    rejected[name]=str(exc)
            if cert is None:
                raise ValueError("; ".join(name+":"+reason for name,reason in rejected.items()))
            cert["gates"]=accepted
            changed=write_if_changed(out,json.dumps(cert,ensure_ascii=False,indent=2)+"\n")
            reports.append(dict(code=p.stem,status="CERTIFICATE_PARTIALLY_ADMITTED" if rejected else
                                "CERTIFICATE_EMITTED" if changed else "CERTIFICATE_UNCHANGED",
                                gates=list(accepted),rejected_gates=rejected))
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as e:
            # A newly rejected/superseded pack cannot leave its previous PASS
            # file active. The prior version remains available in Git history.
            revoked=out.exists()
            if revoked:
                out.unlink()
            # Never manufacture a PASS or halt independent companies.
            reports.append(dict(code=p.stem,status="REVIEW_PACK_REJECTED",
                                rejection=str(e),gates=[],previous_certificate_revoked=revoked))
    return reports

def stage_for(gate_name, profile):
    if profile is None:
        return "NOT_PROBED", "No issuer-specific original/reconciliation probe yet"
    fin=profile.get("financial") or {}
    capital=profile.get("capital") or {}
    market=(profile.get("issuer_historical_market_data") or
            profile.get("market_history") or {})
    if gate_name=="original_eight_quarter_statements":
        if fin.get("normalized_income_8q_count")==8 and fin.get("normalized_cashflow_8q_count")==8:
            return "MIRROR_CAPTURED", "8 income and 8 cashflow summary periods; original full notes and issuer filing PIT missing"
        return "SOURCE_MISSING", "8-quarter summary coverage incomplete"
    if gate_name=="tradability":
        if market.get("twenty_day") is not None:
            return "SOURCE_CAPTURED", "20 daily turnovers archived; bid/ask spread and actual executable exit not verified"
        return "SOURCE_MISSING", "20 daily market sessions unavailable for this issuer"
    if gate_name=="fully_diluted_shares":
        if capital.get("unverified_bond_terms"):
            return "REVIEW_PENDING", "Convertible legal conversion/reset terms remain unverified"
        if capital.get("issued_share_master_present"):
            return "SOURCE_CAPTURED", "Issued shares present; no listed CB alone does not validate all potential dilution"
        return "SOURCE_MISSING", "Issued shares or capital original missing"
    if gate_name=="cash_and_working_capital":
        if fin.get("normalized_cashflow_8q_count")==8:
            return "MIRROR_CAPTURED", "Cashflow mirror 8/8; receivable/inventory/capex notes need reconciliation"
        return "SOURCE_MISSING", "Cashflow periods incomplete"
    if gate_name=="point_in_time":
        return "REVIEW_PENDING", "Issuer-specific publication and restatement timestamps not verified"
    if gate_name=="out_of_sample_validation":
        return "REVIEW_PENDING", "No frozen PIT trading and total-return backtest"
    if gate_name=="auditor_scope" and fin.get("latest_primary_key_numbers_checked"):
        return "REVIEW_PENDING", "Issuer numeric origin checked; full auditor scope and important qualifications not reviewed"
    return "REVIEW_PENDING", "Dated issuer source, analytical bridge and evidence signoff outstanding"

def model_decisions(root, research):
    """Use the published engine's effective gates, including issuer overrides.

    Re-certifying raw certificate files bypassed the engine's forecast binding,
    CB denominator, qualified-auditor and new-self-report safeguards.
    """
    reasons=full_result_reasons(root,research)
    if reasons:
        raise ValueError("GATE_MODEL_SNAPSHOT_INVALID:"+",".join(reasons))
    full=json.loads(gzip.decompress((root/"rankings/v880_full_results.json.gz").read_bytes()))
    rows={}
    for row in full["all_model_rows"]:
        key=(row["market"],row["code"])
        if key in rows:
            raise ValueError("GATE_MODEL_DUPLICATE_ISSUER")
        rows[key]=row
    return rows

def build_progress(root):
    root=Path(root)
    rankings=root/"rankings"
    research=load(rankings/"latest_research.json")
    dispatch=load(rankings/"v883_gate_dispatch.json")
    probe=load(rankings/"v884_evidence_progress.json")
    if (research.get("estimate_vintage")!=dispatch.get("vintage") or
        research.get("estimate_vintage")!=probe.get("estimate_vintage") or
        research.get("asof_price_date")!=dispatch.get("price_date") or
        research.get("asof_price_date")!=probe.get("asof_price_date")):
        raise ValueError("GATE_CERTIFICATION_INPUT_VINTAGES_MISMATCH")
    asof=research["estimate_vintage"]
    period=research["financial_last_quarter"]
    rows=model_decisions(root,research)
    profiles={(p["market"],p["code"]):p for p in probe["top_priority_evidence"]}
    # Recompute durable original bytes, not just source URLs or stored hashes.
    # A corrupt existing archive must fail closed rather than silently count
    # a non-existent source or mint a PASS.
    original_bundles={}
    original_quarter_windows={}
    source_rejections=[]
    for code in ("6206","9802"):
        try:
            original_bundles[code]=validate_bundle(root,code)
            if code=="9802":
                original_quarter_windows[code]=original_quarter_coverage(root,code,period)
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
            # A damaged issuer source cannot halt the other companies or count
            # as captured evidence. Formal source predicates remain unchanged.
            original_bundles[code]=dict(issuer=code,records=0,
                statuses=["ORIGINAL_SOURCE_REJECTED"],reason=str(exc),
                original_archive_hashes_verified=False,formal_pass_count=0)
            source_rejections.append(dict(code=code,source="original_bundle",reason=str(exc)))
    try:
        original_bundles['2330']=validate_tsmc_originals(root,period,asof)
        original_quarter_windows['2330']=original_bundles['2330']['coverage']
    except (ValueError,KeyError,TypeError,OSError,AttributeError,RuntimeError) as exc:
        original_bundles['2330']=dict(issuer='2330',records=0,
            statuses=['ORIGINAL_SOURCE_REJECTED'],reason=str(exc),
            original_archive_hashes_verified=False,formal_pass_count=0)
        source_rejections.append(dict(code='2330',source='original_bundle',reason=str(exc)))
    # 2317: source bytes are counted only after rehash, internal period/issuer
    # validation, and SHA-backed manifest validation. A manifest containing only
    # 403 failures is not eight empty original statements and remains unknown.
    honhai_manifest=root/"evidence/v880/originals/2317/full_statements/manifest.json"
    if honhai_manifest.exists():
        try:
            honhai_originals=validate_honhai_originals(root,period,asof)
            if honhai_originals["records"]:
                original_bundles["2317"]=honhai_originals
                original_quarter_windows["2317"]=honhai_originals["coverage"]
        except (ValueError,KeyError,TypeError,OSError,AttributeError,RuntimeError) as exc:
            source_rejections.append(dict(code="2317",source="original_bundle",reason=str(exc)))
    jobs=dispatch.get("all_issuer_jobs",[])
    if len(jobs)!=dispatch.get("tracked_issuer_count") or len(jobs)!=research["data_scope"]["model_rows"]:
        raise ValueError("GATE_CERTIFICATION_LEDGER_INCOMPLETE")
    issuer_reports=[]
    counts=collections.Counter()
    gate_counts={gate:collections.Counter() for gate in GATES}
    covered=set()
    evaluated_count=0
    high_upside=0
    for item in jobs:
        upside=item.get("research_upside_pct")
        code=str(item["code"])
        key=(item["market"],code)
        if key in covered or key not in rows:
            raise ValueError("GATE_DISPATCH_MODEL_UNIVERSE_MISMATCH")
        covered.add(key)
        row=rows[key]
        if upside!=row.get("scenario_upside_pct"):
            raise ValueError("GATE_DISPATCH_MODEL_UPSIDE_MISMATCH")
        if upside is not None and not (isinstance(upside,(float,int)) and not isinstance(upside,bool) and math.isfinite(upside)):
            raise ValueError("NONFINITE_DISPATCH_UPSIDE")
        is_high=upside is not None and upside >= 30.0
        high_upside+=is_high
        profile=profiles.get((item["market"],code))
        effective_gates=row.get("gates",{})
        issuer_period=row.get("financial_period",period)
        evaluated=certify(code,upside,row.get("stress_eps90_pe90_upside_pct"),
                          effective_gates,asof,issuer_period,policy=research.get("policy"))
        has_decision=isinstance(row.get("certification"),dict)
        if has_decision:
            evaluated_count+=1
            if evaluated!=row["certification"]:
                raise ValueError("GATE_MODEL_DECISION_MISMATCH:"+code)
        # Recheck each decided gate's archived originals at report time. Do not
        # let a newly corrupted source preserve an earlier PASS in this audit.
        invalid_sources={}
        for name in evaluated["gates_passed"]+evaluated["gates_failed"]:
            try:
                verify_certificate_archives(dict(code=code,gates={name:effective_gates[name]}),root)
            except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
                invalid_sources[name]=str(exc)
                source_rejections.append(dict(code=code,gate=name,source="certificate_original",reason=str(exc)))
        if invalid_sources:
            effective_gates={name:value for name,value in effective_gates.items() if name not in invalid_sources}
            evaluated=certify(code,upside,row.get("stress_eps90_pe90_upside_pct"),
                              effective_gates,asof,issuer_period,policy=research.get("policy"))
        stage={}
        for gate in GATES:
            decision=("PASS" if gate in evaluated["gates_passed"] else "FAIL"
                      if gate in evaluated["gates_failed"] else "PENDING" if has_decision else "NOT_EVALUATED")
            gate_counts[gate][decision]+=1
            if gate in evaluated["gates_passed"]:
                state,reason="FORMAL_PASS","Dated original reviewed certificate passes the model's metadata gate"
            elif gate in evaluated["gates_failed"]:
                state,reason="FORMAL_FAIL","Dated reviewed certificate explicitly FAIL"
            else:
                state,reason=stage_for(gate,profile)
                archives=original_bundles.get(code) or {}
                kinds=archives.get("document_kinds") or {}
                if (gate=="original_eight_quarter_statements" and
                        kinds.get("quarterly",0)>0 and
                        state in ("MIRROR_CAPTURED","SOURCE_MISSING","NOT_PROBED")):
                    state="SOURCE_CAPTURED"
                    coverage=original_quarter_windows.get(code)
                    if coverage is None:
                        reason=(str(kinds["quarterly"])+" issuer original quarterly PDFs SHA-archived; "
                                "quarter-by-quarter coverage, notes, review and PIT are not certified")
                    else:
                        reason=(str(len(coverage["found_quarters"]))+"/"+str(len(coverage["required_quarters"]))
                                +" period-specific original PDFs SHA-archived, missing "+
                                (",".join(coverage["missing_quarters"]) or "none")+"; issuer PDF internal identity, "
                                "full notes, auditor scope and MOPS publication PIT unreviewed")
                        if code=='2330':
                            reason=(str(len(coverage['found_quarters']))+'/8 issuer-directory-linked original PDFs SHA-archived through '
                                +coverage['source_window_end']+'; native cover/contents identified for '
                                +str(len(coverage['native_cover_identity_verified_quarters']))+'/8; scanned pages, '
                                'full financial contents, auditor scope and MOPS publication PIT remain unreviewed')
                if (gate=="management_promises" and kinds.get("presentation",0)>0
                        and state=="REVIEW_PENDING"):
                    state="SOURCE_CAPTURED"
                    reason=(str(kinds["presentation"])+" issuer-hosted IR presentation PDFs "
                            "permanently archived with verified bytes; management guidance "
                            "and subsequent delivery have not yet been reviewed")
                if gate in invalid_sources:
                    state,reason="SOURCE_MISSING",invalid_sources[gate]
            scope,required,expiry=OBLIGATIONS[gate]
            stage[gate]={"stage":state,"reason":reason,"decision":decision,
                         "model_reason":row.get("gates",{}).get(gate,{}).get("reason",row.get("status")),
                         "scope":scope,"required_evidence":required,"invalidates_on":expiry,
                         "formal_pass":gate in evaluated["gates_passed"]}
            if is_high:counts[gate+"__"+state]+=1
        if is_high and (evaluated["gates_passed"] or evaluated["gates_failed"]):
            counts["high_upside_with_decided_gates"]+=1
        if is_high and not evaluated["formal_Aplus"]:
            counts["high_upside_formal_pending"]+=1
        if evaluated["formal_Aplus"]:counts["formal_Aplus_total"]+=1
        if (is_high or profile is not None or code in ("2330","6206","9802")):
            issuer_reports.append(dict(code=code,name=item.get("name"),market=item.get("market"),
                 research_upside_pct=round(upside,2) if upside is not None else None,
                 financial_period=issuer_period,reviewed_financial_period=row.get("reviewed_financial_period",period),
                 model_evaluated=has_decision,model_status=row.get("status"),
                 pre_certification_status=evaluated["status"],
                 formally_passed_gates=evaluated["gates_passed"],
                 formally_failed_gates=evaluated["gates_failed"],
                 still_pending_gates=evaluated["gates_pending"],
                 formal_Aplus=evaluated["formal_Aplus"],formal_Aplusplus=evaluated["formal_Aplusplus"],
                 gate_stage=stage,
                 durable_original_archive=original_bundles.get(code,{})))
    if covered!=set(rows):
        raise ValueError("GATE_DISPATCH_MODEL_UNIVERSE_MISMATCH")
    issuer_reports.sort(key=lambda x:(not x["formal_Aplus"],
        -x["research_upside_pct"] if x["research_upside_pct"] is not None else math.inf,x["code"]))
    # Distinguish an operationally green model run from missing formal
    # review inputs. File presence never implies a validated PASS.
    submitted_packs=len(list((root/"evidence/v880/review_packs").glob("*.json")))
    certificate_files=len(list((root/"evidence/v880/certificates").glob("*.json")))
    if counts["formal_Aplus_total"]:
        blocker="FORMAL_APLUS_CERTIFIED"
    elif not submitted_packs:
        blocker="BLOCKED_NO_REVIEWED_PACKS"
    elif not certificate_files:
        blocker="BLOCKED_NO_ADMITTED_CERTIFICATES"
    else:
        blocker="NO_FORMAL_APLUS_CERTIFIED"
    status={
        "formal_aplus_blocker_state":blocker,
        "review_pack_inventory":{"submitted_files":submitted_packs,
                                 "certificate_files":certificate_files,
                                 "file_presence_is_not_formal_pass":True},
        "model":research["model"],"estimate_vintage":asof,
        "asof_price_date":research["asof_price_date"],"financial_period":period,
        "research_candidates":dispatch["eligible_research_count"],
        "high_upside_research_candidates":high_upside,
        "tracked_issuer_count":len(rows),"model_evaluated_issuer_count":evaluated_count,
        "not_evaluated_issuer_count":len(rows)-evaluated_count,
        "gate_summary":{name:dict(scope=OBLIGATIONS[name][0],label=GATE_LABELS[name],
             **{state:gate_counts[name][state] for state in ("PASS","FAIL","PENDING","NOT_EVALUATED")}) for name in GATES},
        "issuer_diagnostics":issuer_reports,
        "stage_counts_for_upside_ge30":dict(sorted(counts.items())),
        "formally_certified_Aplus_in_report":counts["formal_Aplus_total"],
        "durable_original_archive_receipts":original_bundles,
        "source_quarter_coverage_diagnostic":original_quarter_windows,
        "source_rejections":source_rejections,
        "decisions_from_hashed_effective_model_gates":True,
        "requires_model_refresh_after_source_rejection":bool(source_rejections),
        "durable_original_capture_does_not_certify_a_gate":True,
        "issuer_report_limitations":[
            "Source-collected, original PDF bytes durably archived, numeric-mirror-complete, source-identity-reviewed and signed PASS are distinct stages.",
            f"Current reference-price date {research['asof_price_date']} does not certify original issuer point-in-time disclosure for older financial periods.",
            "Potential upside is conditional research, not a certified trading return.",
            "Reviewed packs are automatically admitted only after all archived bytes, hash, issuer identity, method and dated source predicates verify.",
            "A GitHub reviewer_id is an accountable review record, not an independent cryptographic human signature.",
            "An individual gate can be eligible for PASS while other 12 remain PENDING; A+ requires all original model gates."
        ]}
    if (status["formally_certified_Aplus_in_report"]!=research["formal_Aplus_count"]
            and not source_rejections):
        raise ValueError("CURRENT_CERTIFICATION_REPORT_DISAGREES_WITH_MAIN_MODEL")
    return status

def render_md(r, admitted):
    rows=r["issuer_diagnostics"]
    out=["# V8.9.1 A+ 13項證據認證與障礙追蹤","",
      f"模型：{r['model']}；估值：{r['estimate_vintage']}；股價基準：{r['asof_price_date']}。",
      f"研究估值候選：{r['research_candidates']}，潛在漲幅≥30%：{r['high_upside_research_candidates']}；正式A+：**{r['formally_certified_Aplus_in_report']}**。","",
      "本報告區分「來源齊全／數值鏡像／核閱待辦／有效PASS／有效FAIL」，不以蒐集收據冒充正式通過。","",
      f"認證阻塞狀態：**{r['formal_aplus_blocker_state']}**；"
      f"已提交核閱包 {r['review_pack_inventory']['submitted_files']} 份、"
      f"憑證檔案 {r['review_pack_inventory']['certificate_files']} 份。"
      "檔案存在並不代表已核准的PASS。","",
      f"追蹤母體 {r['tracked_issuer_count']} 家；模型已逐項判定 {r['model_evaluated_issuer_count']} 家；"
      f"尚未進入判定 {r['not_evaluated_issuer_count']} 家（來源或估值缺件，不冒充品質FAIL）。","",
      "## 13項實際卡關","",
      "以下採用同一份雜湊封存的主模型判定，保留自結、CB、預測契約與核閱範圍的實際擋關原因。","",
      "|品質門檻|通過|失敗|待驗|未進入判定|仍需完成的查核|",
      "|---|---:|---:|---:|---:|---|"]
    for gate in GATES:
        summary=r['gate_summary'][gate]
        out.append(f"|{summary['label']}|{summary['PASS']}|{summary['FAIL']}|{summary['PENDING']}|"
                   f"{summary['NOT_EVALUATED']}|{OBLIGATIONS[gate][1]}|")
    out += ["", "樣本外驗證是策略層級的共同缺口；重跑同一天不增加獨立報酬樣本。", "",
      "## 個股工作進度（前30檔及指定關注）","",
      "|股票|模型漲幅|正式通過|正式失敗|待驗|目前已有的資料|",
      "|---|---:|---:|---:|---:|---|"]
    keep=rows[:30]+[x for x in rows[30:] if x["code"] in ("2330","6206","9802")]
    for x in keep:
        stages=x["gate_stage"]
        observable=[]
        if stages["original_eight_quarter_statements"]["stage"]=="MIRROR_CAPTURED":
            observable.append("8季財報鏡像")
        elif stages["original_eight_quarter_statements"]["stage"]=="SOURCE_CAPTURED":
            coverage=r['source_quarter_coverage_diagnostic'].get(x['code'])
            if coverage:
                observable.append(f"{len(coverage['found_quarters'])}/{len(coverage['required_quarters'])}季原始PDF（全文待核）")
            else:
                observable.append("原始財報PDF已封存（逐季待核）")
        originals=x.get('durable_original_archive',{})
        presentations=originals.get('document_kinds',{}).get('presentation',0)
        if presentations:
            observable.append(f"{presentations}份法說原件")
        if stages["tradability"]["stage"]=="SOURCE_CAPTURED":
            observable.append("20日成交額")
        if "Convertible legal" in stages["fully_diluted_shares"]["reason"]:
            observable.append("CB條款待核")
        if not observable:observable.append("原始證據待補")
        upside='無可比估值' if x['research_upside_pct'] is None else f"{x['research_upside_pct']:+.1f}%"
        out.append(f"|{x['code']} {x['name'] or ''}|{upside}|{len(x['formally_passed_gates'])}/13|{len(x['formally_failed_gates'])}|{len(x['still_pending_gates'])}|{'、'.join(observable)}|")
    tsmc=r['source_quarter_coverage_diagnostic'].get('2330')
    if tsmc:
        out+=['',f"2330原件視窗為{tsmc['required_quarters'][0]}至{tsmc['source_window_end']}；"
            f"封面／目錄原生文字已辨識{len(tsmc['native_cover_identity_verified_quarters'])}/8季。"
            '掃描頁、完整附註、會計師範圍及公告PIT尚待覆核；2026-Q3簡明附件不能替代完整季報。']
    focus={x['code']:x for x in rows if x['code'] in ('6206','9802')}
    if focus:
        out += ['', '## 飛捷與鈺齊：主模型實際擋關原因', '',
                '|門檻|6206 飛捷|9802 鈺齊-KY|', '|---|---|---|']
        for name in GATES:
            raw_reasons=[focus.get(code,{}).get('gate_stage',{}).get(name,{}).get('model_reason','未評估')
                         for code in ('6206','9802')]
            reasons=[MODEL_REASON_TEXT.get(reason,reason) for reason in raw_reasons]
            out.append(f"|{GATE_LABELS[name]}|{reasons[0]}|{reasons[1]}|")
        for code,row in focus.items():
            out.append(f"\n{code}估值資料期 {row['financial_period']}；財報／現金流資料基期 {row['reviewed_financial_period']}（完整核閱門檻另行待驗）。")
    out.extend(["","## 外部核閱／證書發行紀錄",""])
    if admitted:
        for entry in admitted:
            out.append(f"- {entry['code']}：{entry['status']}"+("，原因："+entry["rejection"] if entry.get("rejection") else ""))
            for name,reason in entry.get('rejected_gates',{}).items():
                out.append(f"  - {GATE_LABELS.get(name,name)}：{reason}")
    else:out.append("未發現已完成有原始檔案位元組與核閱簽認的 review_packs；本輪不能自動產生正式PASS。")
    if r['source_rejections']:
        out += ['', '## 已隔離的來源錯誤', '',
                '下列公司需修復來源並重跑主模型；其他公司繼續查核。']
        out += [f"- {entry['code']}：{entry['reason']}" for entry in r['source_rejections']]
    out+=["","## 安全邊界",""]
    out+=["- "+a for a in r["issuer_report_limitations"]]
    return "\n".join(out)+"\n"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="tw-market-data")
    p.add_argument("--issue-only",action="store_true",
                   help="Before research, admit reviewed source packs without needing current research.")
    args=p.parse_args()
    root=Path(args.data_dir)
    # Certificate expiration and reviewer PIT constraints must be independently
    # checked again by the model at its exact subsequent estimate timestamp.
    asof=dt.datetime.now(dt.timezone.utc)
    latest_manifest=root/"rankings"/"latest_research.json"
    if args.issue_only:
        research=load(latest_manifest)
        reports=emit_certificates(root,asof,research["financial_last_quarter"])
        print(json.dumps(dict(mode="ADMISSION_ONLY",issued=reports),ensure_ascii=False))
        return
    research=load(latest_manifest)
    admitted=emit_certificates(root,asof,research["financial_last_quarter"])
    status=build_progress(root)
    status["review_pack_admissions"]=admitted
    changed1=write_if_changed(root/"rankings"/"v891_gate_progress.json",
                              json.dumps(status,ensure_ascii=False,indent=2)+"\n")
    changed2=write_if_changed(root/"rankings"/"v891_gate_progress.md",
                              render_md(status,admitted))
    print(json.dumps(dict(model=status["model"],upside_ge30=status["high_upside_research_candidates"],
                          certified_Aplus=status["formally_certified_Aplus_in_report"],
                          reviewed_packs=len(admitted),
                          formal_aplus_blocker_state=status["formal_aplus_blocker_state"],
                          changed=(changed1 or changed2)),
                     ensure_ascii=False))

if __name__=="__main__":
    main()
