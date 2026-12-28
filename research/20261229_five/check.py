"""Read-only review of a dated cohort. No certificate writes or forecast edits."""
from pathlib import Path
import hashlib
import json
import math
import statistics
import sys

HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(root):
    spec = json.loads((HERE / 'inputs.json').read_text())
    universe = {x['code'] for x in spec['filings']}
    require(len(universe) == len(spec['filings']) == 5, 'cohort')
    bars = {code: [] for code in universe}
    statements = {}
    for path, digest in sorted(spec['source_hashes'].items()):
        raw = (root / path).read_bytes()
        require(hashlib.sha256(raw).hexdigest()==digest, path)
        doc = json.loads(raw)
        prices = path.startswith('prices/')
        if not prices:
            require(doc['period']==spec['period'] and doc['market']=='TWSE',path)
        rows = [r for r in (doc if prices else doc['rows'])
                if r['market']=='TWSE' and r['code'] in universe]
        require(len(rows)==5 and {r['code'] for r in rows}==universe, path)
        for r in rows:
            if prices:
                amount = r['turnover_ntd']
                require(r['date']==Path(path).stem and r['date']<=spec['asof_price_date']
                        and type(amount) in (int,float) and math.isfinite(amount) and amount>=0, path)
                bars[r['code']].append((r['date'], amount))
            else:
                require(r['unit']==spec['unit'] and r['year_to_date_values'] is True
                        and r['period']==spec['period'], path)
                statements[r['code'],doc['kind']] = r
    output = []
    for f in spec['filings']:
        code = f['code']
        income, cash = statements[code,'income'], statements[code,'cashflow']
        require((f['operations'],f['net'],f['basic_eps'],f['ocf']) ==
                (income['operating_profit_ytd_k'],income['net_income_ytd_k'],
                 income['basic_eps_ytd'],cash['operating_cashflow_ytd_k']),code)
        require(f['operations']+f['nonoperating']==f['pretax'], code)
        series = bars[code]
        require(len(series)==20 and series[-1][0]==spec['asof_price_date'],code)
        amounts = [v for _,v in series]
        windows = [sum(amounts[i:i+5]) for i in range(16)]
        gain, inv = f['selected_disposal_gain'], f['inventory']
        output.append(dict(code=code,name=income['name'],matched_ytd_fields=4,
            ocf_to_net=f['ocf']/f['net'],current_ratio=f['current_assets']/f['current_liabilities'],
            inventory_excluded_ratio=None if inv is None else (f['current_assets']-inv)/f['current_liabilities'],
            disposal_share=None if gain is None else gain/f['pretax'],
            pretax_ex_selected_gain_k=None if gain is None else f['pretax']-gain,
            first_date=series[0][0],last_date=series[-1][0],median_ntd=statistics.median(amounts),
            rolling_five_session_turnover_ntd=windows))
    return output


def render(rows):
    spec = json.loads((HERE/'inputs.json').read_text())
    lines = ['# 五家公司覆核紀錄｜2026 年第三季', '',
        '資料取自合併財報公開轉載，與資料庫同季累計營業利益、淨利、基本 EPS 和營業現金流共 20 個欄位逐筆比對。兩者可能源自同一申報。這是季度核對，未完成八季原件、附註、重編及首次發布時點查核。', '',
        '|公司|核閱範圍|前三季營業現金流／淨利|流動比率|扣存貨後流動比率|基本／稀釋 EPS|','|---|---|---:|---:|---:|---:|']
    for r,f in zip(rows,spec['filings']):
        ex = r['inventory_excluded_ratio']
        value = '未計' if ex is None else f'{ex:.2f}'
        lines.append(f"|[{r['code']} {r['name']}]({f['url']})|{f['scope']}|{r['ocf_to_net']:.1%}|{r['current_ratio']:.2f}|{value}|{f['basic_eps']:.2f}／{f['diluted_eps']:.2f}|")
    lines += ['', '核閱保留需看未核閱範圍及金額，不能直接推論錯報。扣存貨比率仍含其他流動資產。', '',
        '## 前三季業外及財務安全', '', '|公司|業外淨額（億元）|指定處分利益占稅前淨利|扣除該利益後稅前淨利（億元）|待查事項|','|---|---:|---:|---:|---|']
    for r,f in zip(rows,spec['filings']):
        share = r['disposal_share']
        pair = '未估|未估' if share is None else f"{share:.1%}|{r['pretax_ex_selected_gain_k']/100000:.2f}"
        lines.append(f"|{r['name']}|{f['nonoperating']/100000:.2f}|{pair}|{f['follow_up']}|")
    lines += ['', '僅單獨移除新興的不動產、廠房及設備處分利益和正隆的待出售非流動資產處分利益，未調整稅率、其他業外或股數。未估不代表零。', '',
        '## 五日退出容量試算', '',
        f"取 {rows[0]['first_date']} 至 {rows[0]['last_date']} 的 20 筆日成交額，逐日移動得到 16 段重疊的五日區間。表列最小合計成交額乘以假設參與率，單位為萬元。未計價差、衝擊或成交限制，不能用來保證退出。", '',
        '|公司|單日成交額中位數|最淡五日 2%|最淡五日 5%|','|---|---:|---:|---:|']
    for r in rows:
        low = min(r['rolling_five_session_turnover_ntd'])/10000
        lines.append(f"|{r['name']}|{r['median_ntd']/10000:,.1f}|{low*.02:,.1f}|{low*.05:,.1f}|")
    lines += ['', '四項均保留待核。以上資料只供研究，不更改認證或選股。', '',
        '在 inputs.json 指定的來源版本，執行 `python check.py /path/to/tw-market-data` 可重算。未使用本次才取得的資料回填歷史訊號。','']
    return '\n'.join(lines)


if __name__ == '__main__':
    print(render(verify(Path(sys.argv[1]))),end='')
