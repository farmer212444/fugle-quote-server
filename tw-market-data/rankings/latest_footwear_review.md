# 製鞋研究與原件核對

模型 V8.10.8；價格日 2026-12-15；情境日 2027-12-31。

以下為未校準機率的研究假設，價格空間不含未確認配息與交易成本，也不是年化報酬。未授予任何品質門檻 PASS，未取代主模型預測。

| 股票 | 研究 Base EPS | 研究 Base 價 | 價格空間 | 主模型研究 EPS | 狀態 |
|---|---:|---:|---:|---:|---|
| 9802 鈺齊-KY | 待核 | 待核 | 待核 | 4.78 | INPUT_BLOCKED |
| 9910 豐泰 | 待核 | 待核 | 待核 | 3.87 | INPUT_BLOCKED |
| 6768 志強-KY | 待核 | 待核 | 待核 | 4.62 | INPUT_BLOCKED |
| 6890 來億-KY | 待核 | 待核 | 待核 | 10.33 | INPUT_BLOCKED |
| 9904 寶成 | 待核 | 待核 | 待核 | 4.39 | INPUT_BLOCKED |

來億研究業外以 H1 指定附註移除匯兌、評價與處分項目，並在全數轉換股數情境加回 CB 利息後年化；不是公司全年財測。
主模型若採用較新的公司自結，仍不代表已核閱季報；各公司實際採用的財務期與來源類型見 JSON。研究情境不覆寫主模型。
寶成按歸屬母公司之裕元、潤成及剩餘帳面權益施加假設折價，並非已驗證市場 NAV。裕元已含寶勝，母公司淨權益不重扣合併負債。
原件雜湊、核對數字、Bear/Base/Bull 輸入與股數見同名 JSON。只核對指定當期數字，尚未完成八季認證。新財務期或新營收月會使本組假設失效。

- 9802：FOOTWEAR_ASSUMPTION_VINTAGE_EXPIRED_OR_FROM_FUTURE
- 9910：FOOTWEAR_ASSUMPTION_VINTAGE_EXPIRED_OR_FROM_FUTURE
- 6768：FOOTWEAR_ASSUMPTION_VINTAGE_EXPIRED_OR_FROM_FUTURE
- 6890：FOOTWEAR_OFFICIAL_CURRENT_FACT_MISMATCH
- 9904：FOOTWEAR_ASSUMPTION_VINTAGE_EXPIRED_OR_FROM_FUTURE
