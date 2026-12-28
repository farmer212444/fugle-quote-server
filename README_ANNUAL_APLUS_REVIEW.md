# 固定年度策略：可執行的 A+ 審查路線（2026-12-27 預先鎖定）

本次根據使用者授權建立新年度驗證路線。**不是降級舊有統計推論門檻，也不是產生正式 A+。** 先利用既有資料商的歷史回測，搭配已封存的第一個真實前瞻年度，形成可交付人工審查的充分候選證據；舊制 60 個不重疊樣本外期間保留作為更嚴格的統計推論，不能將歷史重播冒稱為真的樣本外實績。即使新門檻達成，仍必須獨立審核資料與個股證據，才可另行核准正式認證；本程式不簽發 A+ 或交易指令。

## 固定規則（不重新研發因子、不選參）

沿用 return_model_search_lean_v2：近四季 PE 正且不高於 15、同期間累計營收／營益／EPS 不下降、近四季營益正、營業現金流不少於淨利 80%、近 20 個有完整交易紀錄的交易日成交額中位數至少 1,200 萬，排除已知治理／重大內部人賣出／資本結構與非經常性項目風險，金融股另行評估。按已公布盈餘殖利率選 15 檔等權、同產業最多 3 檔，不足留現金。持有 252 個交易日，按原成本與可成交限制同口徑對比 0050 含息扣成本報酬。現有個股 13 項正式門檻與 30% 價格情境門檻不變。

## 最短可執行的證據路徑

1. **歷史重播（研究證據）** 固定採用決策時最近五個完整曆年（2021 至 2025），不得挑年或事後滾動。按各年台股首個交易日收盤後訊號，下一交易日開盤按成交限制進場，年底最後交易日收盤退出。0050 需同步計算。年度長度隨休市日變動，與前瞻 252 日不同，成績分列。計算首期因子所需的前期比較數僅供暖機，缺件需標記，不補造績效。
2. **歷史門檻**：至少 80% 窗口（5 期須 4 期）贏過同期間 0050；正常及雙倍非稅成本下的累計對數超額收益均正，且各自剔除其最佳單期後仍正；進場前市況按既有 63 日、±3% 分類必須有 UP 與 DOWN；每一期最大回撤均不差於 0050；無全損。為預先約定的保守描述性門檻，不宣稱統計顯著、勝率或獨立樣本。
3. **前瞻確認（實際結果）**：已有封存機制，固定第一個真正可用的 252 日組合；不得舍棄前期虧損／遺漏資料／已到期未驗證的窗口。其同區間正常與成本壓測報酬皆須贏 0050，回撤不差於 0050，無全損。
4. **獨立審查**：歷史與前瞻門檻達成仍只是提交人工審查條件。個股需逐檔通過原 13 項財報、會計、稀釋、同業週期、現金流、營運推估、治理、可成交性、來源與時點等證據；不核發自動 A+，不更動既有正式認證結果。

## 直接採用成熟資料商

- FinLab（官方 [資料流](https://studio.finlab.finance/docs/architecture/data_flow)、[sim 回測](https://studio.finlab.finance/docs/details/backtest)、[財報對齊](https://studio.finlab.finance/docs/details/backtest_decorator)）：以 data.get 及既有 sim 工具完成固定回測，先驗證財報公告與版本、歷史上市櫃全集、下市與停止交易、事件及成本處理。不可僅因工具使用公告截止日或還原股價就假定完整 PIT。
- TEJ（官方 [PIT 月營收與生存者偏誤說明](https://www.tejwin.com/qa/)）：若 FinLab 不能提供原始公布時點／修訂版本／歷史風險欄，可使用具相應權限的 TEJ PIT 資料及其既有工具。
- 兩家皆尚未取得授權帳戶／資料匯出，禁止自行買訂閱、抓授權資料、提交 API token 或原始數據。不得把今天的風險名單回填到歷史，也不可靜默忽略歷史風險篩選。事前資訊、財報版本、下市資料／公司行動、成分與成交量、完整日曆與成本須獨立驗證。無法重現的閘門使回測只能算部分因子診斷。

## 執行與審查

日常由既有研究報告產生單獨的年度狀態（無行情、無回測輸入或仍為舊 240 組報告時不捏造數據）。
 
```sh
python -m unittest -v tests.test_annual_validation_review
python scripts/annual_validation_review.py --data-root tw-market-data
```

歷史摘要採 LEAN_ANNUAL_PROVIDER_SUMMARY_V2，包含 provider、strategy（沿用 EXPECTED，僅 holding_sessions 改為字串 CALENDAR_YEAR）及 windows（依 2021 至 2025 年順序共 5 筆）。舊版不可混用。每筆欄位如下。
- signal_at、exit_at（含時區 ISO-8601，台北時間收盤為 13:30）、trading_dates（該年完整官方交易日清單，YYYY-MM-DD，含訊號日）、holding_sessions（整數，日數扣掉首日）。檢核日期順序、首末週與筆數（220 至 262 日為防止明顯殘缺的初檢），仍需獨立核對官方日曆及資料完整性。
- market_regime（UP/DOWN/SIDEWAYS）
- net_return、benchmark_net_return、stress_net_return、stress_benchmark_net_return（小數，含息、扣成本）
- model_max_drawdown、benchmark_max_drawdown（非負小數）

```sh
python scripts/annual_validation_review.py --data-root tw-market-data --historical-summary /local/provider_summary.json
```

該模式只輸出本地診斷，不能自動認證來源或發布衍生資料。合法資料商專案、原始報告、證據清單、日曆、每期完整持倉與交割資料須獨立受審；摘要數字本身不代表認證。需保留原始規則和每期回測選股／報酬證據，不因缺窗或供應商限制修改勝率分母。若新策略不通過，不重新用相同歷史結果挑參來湊 A+。

日常機器結果僅為研究審查進度；舊 60 窗推論與個股正式認證仍獨立。預先鎖定規則的唯一目標是以成熟現成歷史資料完成可實際審核的證據，不是承諾 2027 年獲利。

## 個股回測結果與前 20 家覆核清單

主流程在估值後讀取本期有效的個股認證。只有公告時點和樣本外驗證兩項都經覆核通過時，才讀取該公司已簽認的報酬檔。認證資料仍走既有的 `evidence/v880/review_packs` 審查、檔案雜湊與來源查驗流程。單獨放入下載檔、供應商摘要或年度成績不能通過這兩項判定。沒有調整 13 項門檻及價格條件。

在 `out_of_sample_validation.sources` 內，將唯一一份經人工審核的逐期淨報酬 JSON 標記為 `role=reviewed_net_windows`。檔案採以下欄位。

- `schema=REVIEWED_PIT_WINDOWS_V1`、`issuer`、`financial_period` 和本期估值的 `forecast_method_sha256`。
- `benchmark=0050`、`holding_sessions=252`。人工須查核實際交易日及可成交紀錄。程式檢查最短日曆跨度，不能單靠日曆跨度證明交易日完整。
- 審查人確認後提供 `frozen_before_signal`、`historical_universe_verified`、`fees_tax_slippage_included`、`corporate_actions_verified`、`complete_outcomes_including_losses`。任一項未確認就不納入統計。
- `windows` 依序列出所有不重疊期間。每期提供含時區的 `signal_at` 和 `exit_at`，以及小數形式的 `net_return` 與 `benchmark_net_return`。最後退出時間不得晚於該檔案可得日。核對原件、完整性和費用仍需人工審核。

在 `rankings/v880_validation.json` 的 `backtest` 檢查逐檔結果及拒收原因。未全數涵蓋可比較公司時，`performance` 保持空值。即使全部涵蓋也只列個股算術平均和相對 0050 勝出期數，不推算投資組合勝率。個股正式分級另按有效證書決定，新增欄位只影響統計報告。

執行 `python scripts/annual_validation_review.py --data-root tw-market-data` 後，在 `rankings/annual_validation_review_latest.json` 的 `issuer_worklist` 查看全部價格達標公司及前 20 家逐關缺件。依既有阻擋項目、內部人警示、通過數、已收集來源數、預估價差與代號排序。已阻擋或無待審項目者不進前 20 家。跨版本或清單不一致時不發出工作清單。這個順序只分配查核工作。
