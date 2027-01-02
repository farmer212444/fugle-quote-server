"""TSMC 6-K consolidated statement cross-check. Not an automatic PIT certificate."""
import datetime as dt
from scripts.annual_reconciliation import annual_tables, facts, HISTORY

# Revenue, operating profit, consolidated income, basic EPS and operating cash
# flow. NTD thousands except EPS. Q3 is nine months. FY is twelve months.
# Q3 comparative columns must tie to the previous Q3 mirror as well.
REPORTS = {
    2024: [
        ("2023-11-14","000104617923000023/tsmc2023q3consolidatdfinan.htm",
         [1536206985,661261103,599461316,23.13,847138000],
         [1638359424,796238081,721022033,27.79,1123717284]),
        ("2023-02-24","000156459023002381/tsm-ex991_50.htm",
         [2263891292,1121278851,1016900515,39.20,1610599188])],
    2025: [
        ("2024-11-14","000104617924000126/tsmc2024q3consolidatedfina.htm",
         [2025846521,896340137,797962871,30.80,1205971785],
         [1536206985,661261103,599461316,23.13,847138000]),
        ("2024-02-29","000104617924000020/a-workivaxtsmc2023q4consol.htm",
         [2161735841,921465606,837767517,32.34,1241967347])],
    2026: [
        ("2025-11-14","000104617925000128/a2025q3consolidatedreport-.htm",
         [2762963851,1371189264,1209981447,46.75,1549466838],
         [2025846521,896340137,797962871,30.80,1205971785]),
        ("2025-02-27","000104617925000019/tsmc2024q4consolidatedfina.htm",
         [2894307699,1322053050,1172431759,45.25,1826177068])]
}


def reconcile(year, rows):
    q,fy=REPORTS[year]
    if any(dt.date.fromisoformat(x[0])>=dt.date(year,1,1) for x in (q,fy)):
        raise ValueError("LATE_REFERENCE")
    fields=("revenue_ytd_k","operating_profit_ytd_k","net_income_ytd_k","basic_eps_ytd","operating_cashflow_ytd_k")
    periods=(f"{year-1}-Q3",f"{year-2}-Q4",f"{year-2}-Q3")
    differences=[]
    for i,expected in enumerate((q[2],fy[2],q[3])):
        for row in (rows[i],rows[i+3]):
            if row["code"]!="2330" or row["period"]!=periods[i] or row["market"]!="TWSE":
                raise ValueError("REFERENCE_IDENTITY_MISMATCH")
        for j,key in enumerate(fields):
            if rows[i if j<4 else i+3].get(key)!=expected[j]:
                differences.append([periods[i],key])
    f=facts(*rows,{},None,None,3)
    return dict(year=year, matched=15-len(differences),differences=differences,
                references=[dict(filed=x[0],url="https://www.sec.gov/Archives/edgar/data/1046179/"+x[1]) for x in (q,fy)],
                ttm_eps=round(f["eps_ttm_indicative"],2) if not differences else None,
                ocf_net=f["ocf_to_net_income"] if not differences else None,
                tw_revision_history_verified=False,formal_Aplus_created=0)


def run():
    return [reconcile(y,[t["2330"] for t in annual_tables(y,"TWSE")]) for y in HISTORY]


if __name__=="__main__":
    import json
    print(json.dumps(run()))
