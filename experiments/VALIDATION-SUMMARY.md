# 驗證摘要

## SAS Viya CAS 登入（E011）

| 驗收項目 | 結果與證據 |
|---|---|
| TC-01 鎖版與匯入 | 通過。macOS arm64 專用 venv 使用 CPython 3.12.12 與 SAS 官方原始碼發行的 SWAT 1.17.2。已核對套件來源、版本與匯入位置。 |
| TC-02 離線測試 | 通過。14 項測試涵蓋設定、TLS 邊界、隱藏輸入、session 證據及清理。 |
| TC-03 真實登入 | 2026-12-01 10:43:33（UTC+8）通過。指定服務的 HTTPS `55232` 建立新 CAS session，在同一 session 執行 `builtins.serverStatus()` 並取得 `severity == 0`，清理狀態為 `confirmed`。 |

E011 結論適用於本次實測的端點、CA PEM 和帳密認證方式。先前 HTTPS `443` 回傳 TLS 驗證碼 `20` 的結果保留在歷史紀錄。完整去識別終端輸出與各次診斷見 [E011 驗證紀錄](E011/README.md)。

PR #4 於 2026-12-01 合併至 `main`，合併 commit 為 `a659863`，驗收 tag 為 `swat-cas-login-v0.1.0`。 [PR #4](https://github.com/dawning-data-app/ollama-windows-poc/pull/4)

## SAS Viya Cron POC baseline

| 驗收項目 | 結果與證據 |
|---|---|
| uv 鎖檔與環境 | 通過。`uv lock --check`、`uv sync --locked` 與 `uv run --locked python --version` 均於離線模式完成，Python 版本為 `3.12.12`。 |
| 目錄與文件 | 通過。確認六個 baseline 檔案、文件相對連結，以及 Q1 固定問題的結構化答案與來源範例。 |

Baseline 驗收涵蓋 uv 專案骨架及文件。後續 CAS 設定、連線及表格讀寫的驗收見下節。 [Viya Cron README](../poc/viya-cron/README.md) · [HTTPS 往返範例](../poc/viya-cron/https-contract.md)

PR #5 於 2026-12-01 合併至 `main`，合併提交為 `865bcec`，baseline tag 為 `viya-cron-baseline-v0.1.0`。 [PR #5](https://github.com/dawning-data-app/ollama-windows-poc/pull/5)

## SAS Viya Cron CAS E2E

PR #6 至 #8 已依序合併 CAS 設定、連線 Provider 與表格 Gateway。PR #9 的正式手動入口使用這些介面，在一個 CAS session 驗證登入、暫存表讀寫和清理。 [設定 PR #6](https://github.com/dawning-data-app/ollama-windows-poc/pull/6) · [連線 PR #7](https://github.com/dawning-data-app/ollama-windows-poc/pull/7) · [表格 PR #8](https://github.com/dawning-data-app/ollama-windows-poc/pull/8)

| 驗收項目 | 結果與證據 |
|---|---|
| 離線驗證 | 通過。從 `poc/viya-cron/` 執行鎖定版 `unittest` 回歸套件，52 項測試通過。 |
| 實機首輪 | 2026-12-01 15:51:04（UTC+8）回傳退出碼 `3`。session 建立與清理未確認，`serverStatus`、寫入及讀回均未執行。 |
| 實機重試 | 2026-12-01 15:57:52（UTC+8）通過，退出碼 `0`。透過指定 HTTPS `55232` 端點連線，在同一 session 取得 `serverStatus` 成功結果，於 `CASUSER` 寫入兩筆合成資料，完整讀回比對並確認清理。 |

實機執行版本為 `6089589`，使用 CPython 3.12.12 與 SWAT 1.17.2。重試的 session 暫存表為 `e2e_50c2ec81f76e44adb84f0b9d`。PR #9 於 2026-12-01 合併至 `main`，合併提交為 `7126dae`，驗收 tag 為 `viya-cron-cas-e2e-v0.1.0`。 [手動驗收操作說明](../poc/viya-cron/README.md#手動驗收-cas-登入與暫存表) · [PR #9](https://github.com/dawning-data-app/ollama-windows-poc/pull/9)

Viya Job 與 Windows LLM 的 HTTPS 往返、排程與業務結果回寫仍待端對端驗證。

## SAS Viya Cron CAS 關鍵字搜尋

Windows LLM 的 `Adapter.fetch(name, caslib=...)` 透過既有 `Reader` 讀取單張 CAS 表並原樣回傳 DataFrame。`Searcher.search(df, keyword)` 在呼叫端指定的欄位做不分大小寫的字面比對，回傳命中的完整資料列並保留原欄位、型別、索引與列序。 [讀表 Adapter](../poc/viya-cron/src/viya_cron/windows_llm/adapter.py) · [關鍵字 Searcher](../poc/viya-cron/src/viya_cron/windows_llm/searcher.py)

| 驗收項目 | 結果與證據 |
|---|---|
| 讀表與搜尋契約 | 通過。6 項離線案例使用 `Reader` 替身與合成表，涵蓋單次讀取、錯誤傳遞、指定欄位的字面比對、重複列與索引、空表及無效輸入。 [測試程式](../poc/viya-cron/tests/test_windows_llm.py) |
| 離線回歸 | 通過。分支提交 `b4e399b` 通過 47 項測試。合併提交 `8828439` 重新執行後通過 58 項，涵蓋 CAS E2E 的離線案例。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線驗收。後續的真實 CAS 查詢見 [單表唯讀 CAS MCP 驗收](#sas-viya-cron-單表唯讀-cas-mcp)。

PR #10 於 2026-12-01 合併至 `main`，合併提交為 `8828439`，驗收 tag 為 `viya-cron-cas-search-v0.1.0`。 [PR #10](https://github.com/dawning-data-app/ollama-windows-poc/pull/10)

## SAS Viya Cron 固定題庫

`QUESTION_PROMPTS` 依 `Q1` 至 `Q6` 匯出六筆 `QuestionPrompt`。每筆包含唯一的 `question_id` 與業務題文 `text`。Q1 取自限定 2026 年 1 月的 HTTPS 請求範例，Q2 以 2026 年 7–8 月為查詢範圍，Q3–Q6 取自原題庫。 [Viya Job 匯入說明](../poc/viya-cron/README.md#viya-job-固定題庫) · [原題庫與補驗紀錄](../docs/taipei-arena-csv-evaluation.md#題庫)

| 驗收項目 | 結果與證據 |
|---|---|
| 題庫契約 | 通過。3 項離線測試涵蓋匯入、題號唯一性與順序、非空題文，以及 Q1、Q2 的限定月份全文。六題均與採用的來源逐題比對。 [測試程式](../poc/viya-cron/tests/test_question_prompts.py) |
| 離線回歸 | 通過。功能提交 `282d150` 通過 55 項測試。合併提交 `4b847d3` 重新執行後通過 61 項，包含 CAS 關鍵字搜尋的 6 項離線案例。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線驗收。Viya Job 的 HTTPS 作答、排程與結果回寫仍待端對端驗證。

PR #11 於 2026-12-01 合併至 `main`，合併提交為 `4b847d3`，驗收 tag 為 `viya-cron-question-prompts-v0.1.0`。 [PR #11](https://github.com/dawning-data-app/ollama-windows-poc/pull/11)

## SAS Viya Cron 單張 CAS 表查詢

`CASTableProbe` 顯式繼承 `TableProbe`。Windows LLM 的 Python 呼叫端透過 `probe(caslib=..., table_name=..., keyword=...)` 查詢指定表，取得 `CASTableProbeResult` 的 `caslib`、`table_name` 與 `matched_rows`。呼叫端管理 CAS session，並在建立 `Searcher` 時選定欄位。 [使用範例](../poc/viya-cron/README.md#windows-llm-單張-cas-表查詢)

| 驗收項目 | 結果與證據 |
|---|---|
| 單表查詢契約 | 通過。5 項離線測試涵蓋顯式繼承，並用 `Reader` 替身與合成表驗證單次讀取、不同來源的結果配對、完整命中列、空結果結構及例外傳遞。讀取失敗時跳過搜尋。 [測試程式](../poc/viya-cron/tests/test_windows_llm.py) |
| 離線回歸 | 通過。功能提交 `679e7b9` 的 66 項測試通過。合併提交 `4f55490` 使用既有鎖定環境重跑，66 項全數通過。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線驗收。

PR #12 於 2026-12-01 合併至 `main` 並關閉，合併提交為 `4f55490`，驗收 tag 為 `viya-cron-cas-probe-v0.1.0`。 [PR #12](https://github.com/dawning-data-app/ollama-windows-poc/pull/12)

## SAS Viya Cron 單表唯讀 CAS MCP

PR #13 的 Windows 實機驗收版本只公開 `search_cas_table(keyword)`。服務查詢啟動設定指定的一張核准表，回傳表來源與完整命中列，`list_tables` 留待後續 topic。PR #19 隨後加入完整讀表工具。 [操作說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server) · [完整讀表驗收](#sas-viya-cron-q2q6-經唯讀-mcp-作答)

| 驗收項目 | 結果與證據 |
|---|---|
| Windows 實機 | 通過。使用鎖定依賴啟動 MCP，OpenCode 顯示 `viya-cas` 已連線。使用 CPython `3.12.12`、SWAT `1.17.2` 與官方 MCP SDK `1.30.0`。 |
| 真實 CAS | 通過。官方 Python MCP client 完成初始化並只列出 `search_cas_table`。命中 1 筆、五個欄位均符合已知答案。零筆案例保留表來源並回傳空陣列。 |
| OpenCode 作答 | 通過。2026-12-02 13:49:54 與 14:23:59（UTC+8）分輪核對命中與零筆案例。兩輪皆核對表來源與最終回答，零筆回答清楚說明查詢成功但查無資料。使用 OpenCode `1.19.5`、同機 Ollama `0.40.16`、`qwen3.5:9b`，`reasoningEffort` 為 `none`。 |
| 離線回歸與清理 | 功能提交 `e69c85a` 的 72 項及合併提交 `8f07d6e` 的 85 項全數通過。替身測試確認發生錯誤時會嘗試結束並關閉已取得的 session。實機驗收後 MCP 程序已停止，CAS 端是否有殘留 session 未獨立查證。 |

實機執行提交為 `e69c85a`。`d88a8a0` 僅新增遮蔽版驗收紀錄，內含分輪時間與判定，已遮蔽內部表名、關鍵字及資料值。 [公開驗收紀錄](../docs/windows-cas-mcp-acceptance.json)

PR #13 於 2026-12-02 14:56:06（UTC+8）合併至 `main` 並關閉，合併提交為 `8f07d6e`，驗收 tag 為 `viya-cron-cas-mcp-v0.1.0`。 [PR #13](https://github.com/dawning-data-app/ollama-windows-poc/pull/13)

## SAS Viya Cron Q1 作答

`AnswerPipeline.run("Q1")` 呼叫 `Q1Handler`，讀取固定表一次，核對 `2026Energy演唱會` 的完整名稱及租期是否涵蓋 2026 年 1 月任一天。合成資料驗收取得用心音樂國際有限公司、娛樂、`2026-01-05` 至 `2026-01-11`，並核對同次查詢的 caslib、表名及列 ID。 [Q1 Python 使用範例](../poc/viya-cron/README.md#windows-llm-的-q1-作答)

| 驗收項目 | 結果與證據 |
|---|---|
| Q1 作答契約 | 通過。13 項離線測試以合成資料驗證四種結果、月份邊界、表與列來源、查詢或資料錯誤，以及無效或尚未實作題號的零查表行為。狀態及原因使用 `str, Enum`，測試確認字串值與 JSON 輸出。 [測試程式](../poc/viya-cron/tests/test_answer_pipeline.py) |
| 離線回歸 | 通過。功能分支最後提交 `368abb6` 的 79 項測試通過。合併提交 `bbe3231` 使用既有鎖定環境重跑，79 項全數通過。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線驗收。Q1 的 MCP 接線已通過本機驗收，Viya Job Writer 的暫存表往返已另行實機驗收。正式 Windows／CAS 業務表、Viya Job 的 HTTPS 往返、排程與業務結果回寫仍待端對端驗證。 [Q1 MCP 驗收](#sas-viya-cron-q1-經唯讀-mcp-作答) · [Writer 驗收](#sas-viya-cron-viya-job-writer)

PR #14 於 2026-12-02 11:27:38（UTC+8）合併至 `main` 並關閉，合併提交為 `bbe3231`，驗收 tag 為 `viya-cron-q1-answer-v0.1.0`。 [PR #14](https://github.com/dawning-data-app/ollama-windows-poc/pull/14)

## SAS Viya Cron 整體目標流程圖

圖上從每小時排程追蹤固定題號、Windows 作答與唯讀查表，再回到 Viya Job 核對、回寫及使用者查閱。圖件記錄 PR #15 合併時的狀態。固定題庫與 Q1 Python 作答標為已實作並完成離線驗收，當時唯讀 CAS MCP 標為分支實作。Viya Job 與 Windows 的 HTTPS 往返、Q1 接 MCP、排程、答案核對及業務回寫皆標為規劃中。PR #13 隨後合併並收錄唯讀 CAS MCP 的實機驗收。 [整體目標流程圖](../docs/diagrams/arena-viya-cron-flow.html) · [同版 SVG](../docs/diagrams/arena-viya-cron-flow.svg) · [CAS MCP PR #13](https://github.com/dawning-data-app/ollama-windows-poc/pull/13)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 流程語意 | 通過。從排程追到查閱，核對各段責任與方向。「無法判定」停在入表政策待定，核對失敗與寫入失敗各有記錄原因的分支，確認寫入成功後才接到結果查閱。 |
| Archify 與桌面檢查 | Showcase 9 項全數通過，零錯誤、零警告。1440×900、1600×1000、1920×1080、2048×1320 均通過版面檢查，並目視核對明暗主題。 |
| HTML 與 SVG | 通過。從已驗收 HTML 匯出 SVG，核對 12 個節點、13 條接線與標籤一致，並確認合併提交中兩個圖檔的 SHA-256 與驗收收據一致。 |

PR #15 於 2026-12-02 14:40:29（UTC+8）合併至 `main` 並關閉，合併提交為 `cdd94c9`，圖件 tag 為 `viya-cron-target-flow-v0.1.0`。 [PR #15](https://github.com/dawning-data-app/ollama-windows-poc/pull/15)

## SAS Viya Cron 唯讀 MCP 來源欄名

`search_cas_table(keyword)` 的成功回應包含 `caslib`、`table_name`、`columns` 與 `matched_rows`。`columns` 取自同次查詢的候選表，依來源順序列出唯一字串欄名。命中列的鍵集合與欄名一致。零筆命中時回傳表來源和欄名，`matched_rows` 為空陣列。比對完整回應鍵集合的呼叫端須納入 `columns`。 [公開契約](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
|---|---|
| 本機 MCP 回應 | 通過。透過實際 loopback Streamable HTTP 與 CAS 替身，核對工具綱要將 `columns` 宣告為必要的字串陣列。命中與零筆都回傳完整欄名，各驗證一次 `table.fetch` 及 session 清理。 |
| 離線回歸 | 通過。功能提交 `7c1dafd` 與合併提交 `1e9e8c6` 均執行鎖定版完整離線測試，各 85 項通過，涵蓋 Bearer 授權、錯誤遮蔽與清理。 [測試程式](../poc/viya-cron/tests/test_mcp_server.py) |

既有 Windows、真實 CAS 與 OpenCode 實機驗收，以及 Q1 Python 使用欄位證據的本機驗收，各有紀錄。 [單表唯讀 CAS MCP 驗收](#sas-viya-cron-單表唯讀-cas-mcp) · [Q1 MCP 驗收](#sas-viya-cron-q1-經唯讀-mcp-作答)

PR #16 於 2026-12-02 15:39:56（UTC+8）合併至 `main` 並關閉，合併提交為 `1e9e8c6`，驗收 tag 為 `viya-cron-mcp-column-evidence-v0.1.0`。 [PR #16](https://github.com/dawning-data-app/ollama-windows-poc/pull/16)

## SAS Viya Cron Q1 經唯讀 MCP 作答

`AnswerPipeline.run("Q1")` 可透過注入的 `MCPTableProbe`，經同機 Streamable HTTP 呼叫 `search_cas_table`，查詢固定核准表。探針核對表來源、欄名與候選列後交給既有 Q1 判定。成功結果保留廠商、活動類型、原始 `YYYY-MM-DD` 起訖日及同次表、列來源。 [Python 組裝範例](../poc/viya-cron/README.md#q1-透過本機唯讀-mcp-作答)

| 驗收項目 | 結果與證據 |
|---|---|
| Q1 本機端到端 | 通過。11 項新案例從 Python 入口走實際 loopback MCP 和合成 CAS 替身，驗證 1 月首尾、原始日期、列 ID、單次工具呼叫與讀表、多筆和題號分派。 |
| 零筆與失敗 | 通過。欄位齊全的零筆回 `NoMatch`。來源欄位不足或舊版零筆回 `invalid_source_data`，附可信表來源。來源不符、列鍵矛盾、授權或逾時回 `query_failed`，並驗證 CAS 讀取完成後會清理 session。 |
| 離線回歸 | 通過。功能提交 `9c7bc71` 與合併提交 `24d7af7` 均在鎖定環境執行完整離線測試，各 96 項通過。 [測試程式](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。正式 Windows／CAS 欄位、日期及列 ID 對照待實機驗收。

PR #17 於 2026-12-02 16:17:12（UTC+8）合併至 `main` 並關閉，合併提交為 `24d7af7`，驗收 tag 為 `viya-cron-q1-mcp-answer-v0.1.0`。 [PR #17](https://github.com/dawning-data-app/ollama-windows-poc/pull/17)

## SAS Viya Cron Viya Job Writer

Writer 將已核對的題號、答案及多筆 CAS 來源寫成 `question_id`、`answer_text`、`sources_json` 三欄的一列。寫入前以 `rstrip()` 去除答案尾端空白，保留開頭空白與內部換行，並在同一個 CAS session 讀回全表精確比對。 [Writer 操作說明](../poc/viya-cron/README.md#viya-job-writer)

| 驗收項目 | 結果與證據 |
|---|---|
| Mac 實機診斷 | `cb983d5` 在 `CASUSER` 的單行與多行繁中案例精確往返。含首尾空白的案例讀回時少最後一個空格，session 清理成功。鎖定版 SWAT 1.17.2 的 REST 讀取會對 CAS 的 `char` 和 `varchar` 呼叫 `rstrip()`。 |
| Mac 實機重驗 | 2026-12-02 17:47:52（UTC+8）通過。以 CPython 3.12.12、SWAT 1.17.2 執行 `db6ef54`，在 `CASUSER` 重跑原本失敗的案例。讀回與去除尾端空白後的答案完全一致，保留開頭空白、兩個內部換行，以及來源 JSON 中的字串 `"005"` 和數值 `5`。同一個 session 清理成功。 |
| 離線回歸 | 通過。功能提交 `db6ef54` 的 91 項與合併提交 `c62121e` 的 102 項鎖版離線測試全數通過。Writer 測試涵蓋字元保留、來源 JSON 精確比對、寫入和讀回的失敗路徑。 [測試程式](../poc/viya-cron/tests/test_viya_job_writer.py) |

實機驗收使用合成來源及 session 暫存表。實際業務表是否提供穩定的文字 `row_id`，以及接上 HTTPS 與排程的業務回寫，仍待驗證。 [Q1 重跑範例](../poc/viya-cron/README.md#手動驗收-q1-暫存表)

PR #18 於 2026-12-02 18:08:51（UTC+8）合併至 `main` 並關閉，合併提交為 `c62121e`，驗收 tag 為 `viya-cron-writer-v0.1.0`。 [PR #18](https://github.com/dawning-data-app/ollama-windows-poc/pull/18)

## SAS Viya Cron Q2–Q6 經唯讀 MCP 作答

`AnswerPipeline.run()` 依固定題號分派。Q1 沿用 `search_cas_table(keyword)`。Q2–Q6 各呼叫一次無參數的 `read_cas_table()`，取得啟動時指定的核准表、全部列及實際觀察到的作答欄位。各 Handler 依題文篩選和計算，再附上表來源及可核對的列證據。 [Python 組裝範例](../poc/viya-cron/README.md#windows-llm-的-q2q6-作答)

| 驗收項目 | 結果與證據 |
|---|---|
| 六題本機端到端 | 通過。使用實際 loopback MCP 與合成 CAS provider 核對 Q1 的列來源、Q2 兩段各 7 天與 3 天、Q3 共 56 筆且 10 月 8 筆最多、Q4 於 8/9 與 8/10 各有兩筆重疊、Q5 於 7 月有兩段無紀錄區間共 11 天。Q6 核對固定資料集涵蓋 2026 年 1–10 月，11/14–11/15 的租用紀錄及可租性均為未知。 [六題整合測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 完整讀表與失敗處理 | 通過。核對兩項 MCP 工具、Bearer、拒絕額外參數、單次邏輯讀取、欄位投影、零筆回應的欄位證據及 session 清理。另驗證零筆、多廠商、最高月份平手、資料無效與讀取失敗。 [MCP 測試](../poc/viya-cron/tests/test_mcp_server.py) · [Handler 測試](../poc/viya-cron/tests/test_question_handlers.py) |
| 離線回歸 | 通過。功能提交 `804ebda` 的 106 項與合併提交 `6188a75` 的 112 項鎖版離線測試全數通過。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。正式 Windows／CAS 的欄位映射和業務表仍待實機驗證。

PR #19 於 2026-12-04 10:59:27（UTC+8）合併至 `main` 並關閉，合併提交為 `6188a75`，驗收 tag 為 `viya-cron-q2-q6-mcp-answer-v0.1.0`。 [PR #19](https://github.com/dawning-data-app/ollama-windows-poc/pull/19)

## SAS Viya Cron Windows MCP 啟動入口搬遷

Windows PowerShell 啟動命令改用 `viya_cron.windows_llm.presentation.mcp_server`。Git 確認服務檔案內容完整搬移，README 的現行啟動命令與兩處測試匯入同步切換。OpenCode 沿用 `http://127.0.0.1:8766/mcp` 和 Bearer token，透過原有兩項唯讀工具查詢核准的 CAS 表。 [Windows MCP 啟動說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
|---|---|
| 新模組入口 | 通過。在合併提交 `a30ab04` 執行 `python -m viya_cron.windows_llm.presentation.mcp_server --help`，退出碼為 `0`，顯示全部六個既有啟動參數，無須 CAS 憑證。 |
| Loopback MCP 與作答 | 通過。以 CAS 替身驗證 `search_cas_table` 和 `read_cas_table` 的資料與來源。兩項工具在缺少或帶入錯誤的 Bearer token 時均回 `401`，且未建立 CAS session。Q1–Q6 作答回歸通過。 [服務測試](../poc/viya-cron/tests/test_mcp_server.py) · [作答測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 完整離線回歸 | 通過。功能提交 `d2f9503` 與合併提交 `a30ab04` 各通過 112 項鎖定環境測試。 |

本次驗收使用 macOS 的鎖定環境及 CAS 替身。新入口在 Windows 實機的啟動、OpenCode 與真實 CAS 連線，以及 repo 外捷徑和排程腳本的啟動命令，留待部署確認。 [既有 Windows 實機驗收](#sas-viya-cron-單表唯讀-cas-mcp)

PR #21 於 2026-12-04 13:22:11（UTC+8）合併至 `main` 並關閉，合併提交為 `a30ab04`，驗收 tag 為 `viya-cron-windows-mcp-entrypoint-v0.1.0`。 [PR #21](https://github.com/dawning-data-app/ollama-windows-poc/pull/21)

## SAS Viya Cron OpenCode Agent 繁中作答

PR #22 的初版接收既有 `AnswerResult` 與對應題文。當時 `OpenCodeAgent` 使用注入的 `httpx.Client` 呼叫 OpenCode v1.19.5 Server API，管理本次作答的 session。Python 呼叫端負責關閉 HTTP client 並保留結構化來源。 `httpx==0.29.0` 從既有鎖定版本列為直接依賴。 [組裝及驗收說明](../poc/viya-cron/README.md#windows-llm-的-opencode-繁中作答)

| 驗收項目 | 結果與證據 |
|---|---|
| 鎖檔與離線回歸 | 通過。功能提交 `c53039a` 與合併提交 `0a2a6fd` 各通過 118 項鎖定環境測試。`uv lock --offline --check` 通過，既有套件版本及雜湊維持原值。 |
| HTTP 契約與清理 | 通過。以 HTTPX MockTransport 核對六種答案資料與四種結果狀態、HTTP 回應驗證、逾時後先中止再刪除的順序，以及成功和失敗後 client 仍可由呼叫端使用。 [Agent 測試](../poc/viya-cron/tests/test_opencode_agent.py) |
| OpenCode 與 Ollama 實機作答 | 通過。於 macOS 使用本機 OpenCode `1.19.5` 及 Ollama `qwen3.5:9b`，以合成 `AnswerResult` 驗證 Q1 的廠商、活動類型與租期，Q5 的 7/2–7/4、7/10–7/11 共 5 天及可租性未知，和 Q6 的 2026 年 1–10 月涵蓋期間及超出期間的未知狀態。核對三題完成後，驗收服務的 session 清單為空。 |

OpenCode 實機作答證據取自功能提交 `c53039a`。Windows 與正式 CAS 的整合仍待驗證。

PR #22 於 2026-12-04 13:36:58（UTC+8）合併至 `main` 並關閉，合併提交為 `0a2a6fd`，驗收 tag 為 `viya-cron-opencode-agent-v0.1.0`。 [PR #22](https://github.com/dawning-data-app/ollama-windows-poc/pull/22)

## SAS Viya Cron Windows LLM ContextBudget

`ContextBudget` 保存呼叫端提供的六個非負整數。`available_tokens` 從模型視窗扣除系統提示、題文、保留輸出、執行期開銷與安全邊際，結果最低為 `0`。用完或超出視窗都表示已無額度可加入 context。單段原文已有獨立 Tokenizer。整筆請求的 context 預算與 Policy 接線留待後續。 [預算物件](../poc/viya-cron/src/viya_cron/windows_llm/token_capacity/context_budget.py) · [Tokenizer 驗收](#sas-viya-cron-windows-llm-獨立-tokenizer)

| 驗收項目 | 結果與證據 |
|---|---|
| 預算物件契約 | 通過。3 項離線測試涵蓋指定路徑匯入、欄位不可重新指派、五項扣抵、恰好用完、超額與全零。扣抵總額為 `681` 時，視窗 `1024`、`681`、`680` 分別回傳 `343`、`0`、`0`。 [測試程式](../poc/viya-cron/tests/test_context_budget.py) |
| 離線回歸 | 通過。功能提交 `5b26006` 與合併提交 `82d38c2` 各通過 121 項鎖定環境測試。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。

PR #24 於 2026-12-04 14:08:49（UTC+8）合併至 `main` 並關閉，合併提交為 `82d38c2`，驗收 tag 為 `viya-cron-context-budget-v0.1.0`。 [PR #24](https://github.com/dawning-data-app/ollama-windows-poc/pull/24)

## SAS Viya Cron Windows LLM Q1 HTTP 契約

同步 `POST /v1/answers` 接收 `{"question_id":"Q1"}` 並以專用 Bearer token 驗證。路由透過 FastAPI 依賴注入呼叫一次 `QuestionProcessor.run("Q1")`，成功回應包含原題號和繁中自然語言結論。 [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
|---|---|
| HTTP 契約 | 通過。以 `app.dependency_overrides` 注入替身，核對精確的兩個成功欄位、繁中原文、單次分派、Bearer 先於 JSON 驗證，以及無效請求與 processor 失敗的 `401`、`422`、`500` 回應。 |
| Uvicorn loopback | 通過。於 `127.0.0.1` 暫用埠送出未授權及有效的 Q1 請求，分別取得 `401` 和 `200`，整輪只呼叫替身一次。 [HTTP 測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與離線回歸 | 通過。功能提交 `dc5dabe` 的 120 項、解衝突提交 `b54bdd2` 的 126 項、合併提交 `9135dc0` 的 129 項離線測試全數通過。合併提交的 `uv lock --offline --check` 通過。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。驗收使用本機替身，實際作答器、Viya 跨主機 HTTPS、排程及業務回寫仍待接線驗證。

PR #20 於 2026-12-04 14:16:22（UTC+8）合併至 `main` 並關閉，合併提交為 `9135dc0`，驗收 tag 為 `viya-cron-windows-llm-http-api-v0.1.0`。 [PR #20](https://github.com/dawning-data-app/ollama-windows-poc/pull/20)

## SAS Viya Cron Windows LLM Token 容量判定

`TokenCapacityPolicy.evaluate` 比較呼叫端依同一模型與計算基準提供的剩餘與所需 token 數。剩餘量達到需求時回傳 `TokenCapacityDecision.FITS`，容量不足時回傳 `DOES_NOT_FIT`。呼叫端可將容量 Enum 傳給 `MatchRowsStrategy` 分流命中列。 [Policy 原始碼](../poc/viya-cron/src/viya_cron/windows_llm/token_capacity/policy.py)

| 驗收項目 | 結果與證據 |
|---|---|
| 容量與輸入契約 | 通過。合併提交的 4 項 Policy 單元測試涵蓋高於、低於、恰好等於需求、零值、Enum 值，以及兩個參數各自的無效型別和負值。無效型別引發 `TypeError`，負整數引發 `ValueError`。 [測試程式](../poc/viya-cron/tests/test_token_capacity.py) |
| 離線回歸 | 通過。功能提交 `ef4c978` 的 122 項與合併提交 `3c70bdf` 的 133 項鎖定環境測試全數通過。 |
| Codex Code Review | 已審查功能提交 `ef4c978`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/23#issuecomment-7403134465) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。

PR #23 於 2026-12-04 14:19:35（UTC+8）合併至 `main` 並關閉，合併提交為 `3c70bdf`，驗收 tag 為 `viya-cron-token-capacity-v0.1.0`。 [PR #23](https://github.com/dawning-data-app/ollama-windows-poc/pull/23)

## SAS Viya Cron OpenCode Agent 直接注入與單次作答

呼叫端用 HTTPX client 與模型組裝 `OpenCodeClient`，再透過 `OpenCodeAgent(client=client)` 注入。公開匯入路徑沿用。Agent 組裝題文與 `AnswerResult`，由 `OpenCodeClient.answer_once()` 管理單次作答的 session。 [組裝說明](../poc/viya-cron/README.md#從-pipeline-生成繁中回答) · [Client 原始碼](../poc/viya-cron/src/viya_cron/windows_llm/opencode_agent/client.py)

| 驗收項目 | 結果與證據 |
|---|---|
| 注入與作答契約 | 通過。全新 Python 程序核對舊公開匯入，Client 替身核對 Agent 只呼叫一次 `answer_once()` 並傳入預期資料。HTTPX MockTransport 核對 Q1–Q6、四種結果狀態與 HTTPX client 仍由呼叫端持有。 [Agent 測試](../poc/viya-cron/tests/test_opencode_agent.py) |
| Session 清理與錯誤 | 通過。建立逾時時保留原始原因，只送出建立請求。作答逾時時先中止再刪除。成功回答要等刪除確認。生成與清理同時失敗時，公開例外保留主要錯誤、原始原因與依序附加的清理註記。 |
| 鎖檔與離線回歸 | 通過。解衝突後的 feature 快照與合併提交 `ce212f8` 各通過 137 項離線測試，合併快照的 `uv lock --offline --check` 也通過。 |
| Codex Code Review | 已審查 PR 最終提交 `cffed30`，回報無發現事項。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/25#issuecomment-7403587966) |

本次驗收使用 macOS 的鎖定環境與 HTTPX 替身。OpenCode 與 Ollama 實機作答證據見 [PR #22 的驗收紀錄](#sas-viya-cron-opencode-agent-繁中作答)。

PR #25 於 2026-12-04 14:40:23（UTC+8）合併至 `main` 並關閉，合併提交為 `ce212f8`，驗收 tag 為 `viya-cron-opencode-agent-v0.2.0`。 [PR #25](https://github.com/dawning-data-app/ollama-windows-poc/pull/25)

## SAS Viya Cron Windows LLM 獨立 Tokenizer

`QwenTokenizer` 實作 `Tokenizer` Protocol。初始化時載入呼叫端提供的本機 Qwen3.5-9B
`tokenizer.json`，以 `count_tokens(text: str) -> int` 計算單段原文。整筆 OpenCode one-hit
請求的 context 預算留待後續接線。 [使用說明](../poc/viya-cron/README.md#windows-llm-的獨立-tokenizer)

| 驗收項目 | 結果與證據 |
|---|---|
| 文字計數與載入契約 | 通過。3 項 fixture 測試涵蓋空字串、已知計數、空白、關閉自動特殊 token、重複計數，以及缺檔與無效檔例外。 [測試程式](../poc/viya-cron/tests/test_tokenizer.py) |
| Qwen 官方檔 | 通過。離線核對修訂 `21eca8a083a2121a92fba681f4a7c72cf20ff1a7` 的檔案 SHA-256。空字串、繁中、英文、中英混合及空白換行的計數分別為 `0`、`8`、`7`、`17`、`2`，均與同一官方檔的參考 encoder 一致。 |
| 鎖檔與離線回歸 | 通過。功能提交 `d67a6ed` 通過 136 項離線測試，合併提交 `517aea2` 的 `uv lock --offline --check` 及 140 項離線測試全數通過。 |
| Codex Code Review | 已審查功能提交 `d67a6ed`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/26#issuecomment-7404219033) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線回歸。官方檔驗收使用 macOS 的本機檔案，Windows Ollama 完整請求用量仍未比對。

PR #26 於 2026-12-04 15:06:25（UTC+8）合併至 `main` 並關閉，合併提交為 `517aea2`，驗收 tag 為 `viya-cron-windows-llm-tokenizer-v0.1.0`。 [PR #26](https://github.com/dawning-data-app/ollama-windows-poc/pull/26)

## SAS Viya Cron Windows LLM HTTP API 依賴與資源生命週期

`presentation.http_api` 已改為同名 Python 套件，保留原公開匯入與無參數 `create_app()`。呼叫端可在建立 app 時提供 OpenCode 與 MCP 的設定值物件，讓四個 FastAPI provider 讀取各自設定並管理資源。`POST /v1/answers` 沿用原 processor stub 與 Bearer 契約。 [HTTP API 依賴工作契約](../poc/viya-cron/README.md#http-api-依賴的-python-implementation-工作契約)

| 驗收項目 | 結果與證據 |
|---|---|
| OpenCode 連線池與 Agent 注入 | 通過。同一 app 的不同請求共用 lifespan 建立的同步 HTTP client，shutdown 關閉一次。不同 app 或重新啟動各有 client。獨立覆寫 `get_opencode_agent` 可驗證下層依賴無須解析。 |
| MCP 請求資源 | 通過。每次請求使用 MCP VO 的 URL、Bearer token 和逾時設定，初始化成功後才提供 session。正常結束、初始化失敗或逾時及 consumer 失敗均驗證資源釋放。 |
| MCP RPC 回應逾時 | 通過。審查發現初始化後的 RPC 缺少 SDK 回應時限。修正提交 `1b06a2b` 將 `MCPConfig.timeout` 傳給 `ClientSession`，以實際 SDK 和記憶體串流驗證工具呼叫逾時回報 408 錯誤碼與 transport 釋放。該討論已解決。 [審查討論](https://github.com/dawning-data-app/ollama-windows-poc/pull/27#discussion_r4796833011) |
| 鎖檔與離線回歸 | 通過。合併提交 `71e3e6f` 的 `uv lock --offline --check` 與 147 項離線測試全部通過，含原 Q1 HTTP 回應及 Uvicorn loopback。 [測試程式](../poc/viya-cron/tests/test_windows_llm_http_api.py) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。實機 OpenCode、正式 CAS 與真實 Q1 processor 接線留待另外驗收。

PR #27 於 2026-12-04 15:43:54（UTC+8）合併至 `main` 並關閉，合併提交為 `71e3e6f`，驗收 tag 為 `viya-cron-windows-llm-http-api-v0.2.0`。 [PR #27](https://github.com/dawning-data-app/ollama-windows-poc/pull/27)

## SAS Viya Cron CAS 命中列 JSONL 暫存

`MatchRowsStrategy` 接收呼叫端提供的 `TokenCapacityDecision`。`FITS` 交回原 `MatchRows`。`DOES_NOT_FIT` 透過注入的 `ArtifactStore` 將整批寫成一份 UTF-8 JSONL。`ArtifactRef` 包含本機絕對路徑與命中列數。 [工作契約](../poc/viya-cron/README.md#cas-命中列-jsonl-暫存的-python-implementation-工作契約) · [Strategy 原始碼](../poc/viya-cron/src/viya_cron/windows_llm/token_capacity/strategy.py)

| 驗收項目 | 結果與證據 |
|---|---|
| 容量分流與批次 | 通過。容量足夠時保留原 DataFrame，且 Store 未被呼叫。容量不足時，合成的 100 列逐筆寫入同一份 JSONL 的 100 行，引用的列數與實際內容一致。 [Strategy 測試](../poc/viya-cron/tests/test_match_rows_strategy.py) |
| CAS JSON 編碼與檔案生命週期 | 通過。核對 UTF-8 繁中、欄位內換行、列順序、日期、缺值、空資料與不合法欄名。寫入關檔後可在同一個 `with` 內重新開檔並等待延遲讀取。正常及例外退出均驗證清理，並核對重疊使用、部分寫入失敗與清理例外的優先順序。 [Store 測試](../poc/viya-cron/tests/test_artifact_store.py) |
| 鎖檔與離線回歸 | 通過。功能提交 `d346f64` 與合併提交 `5cfdd2b` 各通過 159 項離線測試。合併快照的 `uv lock --offline --check` 也通過。 |
| Codex Code Review | 已審查功能提交 `d346f64`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/28#issuecomment-7406042941) |

本次使用 macOS、CPython `3.12.12` 與合成資料。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。Agent 交付與 Windows 實機驗收留待後續。

PR #28 於 2026-12-04 16:36:37（UTC+8）合併至 `main` 並關閉，合併提交為 `5cfdd2b`，驗收 tag 為 `viya-cron-match-rows-artifact-v0.1.0`。 [PR #28](https://github.com/dawning-data-app/ollama-windows-poc/pull/28)

## SAS Viya Cron Windows LLM HTTP API 必填組裝

`bootstrap_app` 在呼叫時從 `VIYA_WINDOWS_LLM_API_TOKEN` 讀取入站 token，連同呼叫端提供的 OpenCode 和 MCP 設定傳給 `create_app`。工廠集中驗證三個必填參數。MCP 出站認證使用 `mcp_config.token`。 [HTTP API 組裝工作契約](../poc/viya-cron/README.md#http-api-組裝的-python-implementation-工作契約)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 組裝、設定與憑證 | 通過。測試涵蓋環境讀取時機、缺少及無效參數、OpenCode 設定驗證，並以不同的合成 token 檢查入站與出站分流。 |
| HTTP 契約與資源生命週期 | 通過。以 Uvicorn loopback 驗證 Q1 Bearer 認證及回應，並核對 provider 覆寫、OpenCode pool 的 lifespan，以及 MCP session 的請求級清理。 [HTTP 測試程式](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與離線回歸 | 通過。合併提交 `af5e814` 的 `uv lock --offline --check`、22 項 HTTP 定向測試及 166 項完整離線回歸全數通過。 |
| Codex Code Review | 已審查功能提交 `833b492`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/29#issuecomment-7406192542) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線回歸。實機 OpenCode、正式 CAS 與真實 Q1 processor 接線留待另外驗收。

PR #29 於 2026-12-04 16:40:41（UTC+8）合併至 `main` 並關閉，合併提交為 `af5e814`，驗收 tag 為 `viya-cron-windows-llm-http-api-v0.3.0`。 [PR #29](https://github.com/dawning-data-app/ollama-windows-poc/pull/29) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-windows-llm-http-api-v0.3.0)

## SAS Viya Cron OpenCode Agent 非同步作答與清理

`Agent.generate()` 與 `OpenCodeClient.answer_once()` 遷移為 async。Python 呼叫端注入 `httpx.AsyncClient` 並以 `await` 呼叫。FastAPI lifespan 建立和關閉 app 共用的 HTTP client，每次作答各自管理遠端 session。App 組裝沿用 PR #29 的必填設定與 bootstrap 契約。 [組裝說明](../poc/viya-cron/README.md#從-pipeline-生成繁中回答)

| 驗收項目 | 結果與證據 |
| --- | --- |
| Async 作答契約 | 通過。以合成 `AnswerResult` 和 HTTPX MockTransport 核對 Q1–Q6 的事實輸入、公開匯入路徑、回答驗證與錯誤轉譯。成功回答等到遠端確認刪除才回傳。 [Agent 測試](../poc/viya-cron/tests/test_opencode_agent.py) |
| 逾時、取消與清理 | 通過。已有 session ID 的生成逾時或取消會依序嘗試中止與刪除，兩個操作各限 5 秒。核對重複取消、清理失敗與缺少有效 ID 的診斷，以及原始錯誤或取消的傳遞。 [Agent 測試](../poc/viya-cron/tests/test_opencode_agent.py) |
| 並行隔離與 HTTP 回歸 | 通過。重疊請求共用同一 app client，各自持有 OpenCode 作答 session。取消其中一個請求後，另一個仍可完成。核對 shutdown 關閉一次、依賴覆寫、Bearer 驗證及既有 Q1 回應契約。 [HTTP 測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `b861cd4` 與實際合併提交 `e74828b` 各通過 171 項離線測試。合併提交的 `uv lock --offline --check` 也通過。 |
| Codex Code Review | 已審查 PR 最終提交 `b861cd4`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/30#issuecomment-7406651738) |

本次驗收使用 macOS、CPython `3.12.12`、合成資料及受控 OpenCode 回覆。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。Q1 HTTP 路由仍使用 processor stub，真實作答接線等候 MCP 提供依表名查詢的介面。正式 CAS 與 Q1 端到端驗收留待後續。

PR #30 於 2026-12-04 17:01:04（UTC+8）合併至 `main` 並關閉，合併提交為 `e74828b`，驗收 tag 為 `viya-cron-opencode-agent-v0.3.0`。 [PR #30](https://github.com/dawning-data-app/ollama-windows-poc/pull/30) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-opencode-agent-v0.3.0)

## SAS Viya Cron Windows LLM HTTP API 責任拆分

`router.py` 負責 `POST /v1/answers`、請求及回應模型與 processor 分派。`middleware.py` 在 JSON 解析前檢查 Bearer。`app.py` 組裝 FastAPI、掛載 router 和 middleware，並以 lifespan 管理 OpenCode 共用的非同步 HTTP client。套件入口保留既有公開匯入及 `get_question_processor` 覆寫，MCP session 仍由原依賴逐請求管理。 [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| HTTP 契約與 Uvicorn loopback | 通過。合併提交 `b1b56b2` 的 23 項 HTTP 測試涵蓋未授權請求先回 `401`、合法憑證與無效內容回 `422`、processor 失敗回 `500`，以及注入替身後的繁中結論與單次分派。拆分前後產出的 OpenAPI JSON 一致。 [HTTP 測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔、資源生命週期與離線回歸 | 通過。合併提交的 `uv lock --offline --check` 通過。PR 最終提交 `af53eb5` 與合併提交 `b1b56b2` 各通過 171 項完整離線測試，涵蓋 OpenCode app 級連線池和 MCP 請求級清理。 |
| Codex Code Review | 已審查 PR 最終提交 `af53eb5`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/31#issuecomment-7407572211) |

合併驗收使用 macOS、CPython `3.12.12` 及本機替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。Q1 HTTP 路由仍使用 processor stub，真實作答接線及正式 CAS 端到端驗收留待後續。

PR #31 於 2026-12-04 17:38:39（UTC+8）合併至 `main` 並關閉，合併提交為 `b1b56b2`，驗收 tag 為 `viya-cron-windows-llm-http-api-v0.3.1`。 [PR #31](https://github.com/dawning-data-app/ollama-windows-poc/pull/31) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-windows-llm-http-api-v0.3.1)

## SAS Viya Cron OpenCode ContextBuilder

`ContextBuilder[PartT]` 接收 `str | ArtifactRef`。呼叫端以 `rows_json` 計數，將原始 `MatchRows` 和容量判定交給 Strategy。容量足夠時，`OpenCodeContextBuilder` 保留同一份字串作為 text part 的 `text`。容量不足時，Builder 將既有暫存檔引用組成 file part。 [工作契約與呼叫範例](../poc/viya-cron/README.md#opencode-contextbuilder-的-python-implementation-工作契約) · [Builder 原始碼](../poc/viya-cron/src/viya_cron/windows_llm/opencode_agent/context_builder.py)

| 驗收項目 | 結果與證據 |
| --- | --- |
| Text part 與容量判定 | 通過。以可記錄的 Tokenizer 替身及實際 Policy、Strategy 核對計數輸入與 text part 來自同一份字串，涵蓋繁中、空白、換行與 JSON 跳脫。 [Builder 測試](../poc/viya-cron/tests/test_context_builder.py) |
| File part 與暫存檔生命週期 | 通過。核對 `type`、`mime`、`filename`、`url`，含繁中及空白路徑的 `file://` URI，並驗證 JSONL 在 `prepare()` 範圍內可讀，正常及例外退出時均清理。 |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `c49b1cf` 與合併提交 `a40d5f3` 各通過 174 項離線測試。合併提交的 `uv lock --offline --check` 也通過。 |
| Codex Code Review | 已審查 PR 最終提交 `c49b1cf`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/32#issuecomment-7407818038) |

合併驗收使用 macOS、CPython `3.12.12` 和合成資料。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑驗收。此次驗收止於 Builder 的 part，Agent 組裝、Client 傳送及 OpenCode 實機讀檔留待後續。

PR #32 於 2026-12-04 17:47:37（UTC+8）合併至 `main` 並關閉，合併提交為 `a40d5f3`，驗收 tag 為 `viya-cron-context-builder-v0.1.0`。 [PR #32](https://github.com/dawning-data-app/ollama-windows-poc/pull/32) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-context-builder-v0.1.0)

## SAS Viya Cron CAS 命中列 JSON 交付

呼叫端以 `MatchRowsJsonEncoder.encode(rows)` 產生單行 JSON，用同一份字串計數，再由 `TokenCapacityPolicy` 判定容量。`JsonMatchRowsStrategy` 接收原文、原始列數與判定。容量足夠時交回同一個 `str`，超限時由顯式繼承 `ArtifactStore[JsonArtifactBatch]` 的 `JsonArtifactStore` 寫入相同的 UTF-8 位元組，關檔後交回 `ArtifactRef`。既有 JSONL 路徑仍接收 `MatchRows`。 [工作契約與範例](../poc/viya-cron/README.md#cas-命中列-json-交付的-python-implementation-工作契約)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 編碼、原文與容量分流 | 通過。涵蓋欄名驗證、空批次與零欄位列、列順序、繁中和欄位內換行還原。測試核對呼叫端每批只編碼及計數一次，並在低於、等於及超出預算時，比對同一個字串物件或相同的 UTF-8 位元組。 [定向測試](../poc/viya-cron/tests/test_json_match_rows_strategy.py) |
| 暫存檔生命週期與 JSONL 相容性 | 通過。核對顯式 Store 契約、絕對路徑及原始列數、關檔後交付、同一使用範圍內的延遲讀取、重疊批次隔離，以及正常和例外退出時的清理。既有逐列 JSONL 契約通過離線回歸。 [JSON Store](../poc/viya-cron/src/viya_cron/windows_llm/artifact_store/json.py) · [JSONL Store 測試](../poc/viya-cron/tests/test_artifact_store.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `8a1cbd1` 通過 14 項定向測試及 185 項完整離線測試。合併提交 `d18c37e` 通過 `uv lock --offline --check`、14 項定向測試及 188 項完整離線測試。 |
| Codex Code Review | 已審查 PR 最終提交 `8a1cbd1`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/33#issuecomment-7408403813) |

合併驗收使用 macOS arm64、CPython `3.12.12` 與合成資料。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。驗收止於 `str | ArtifactRef` 的交付，正式 CAS、Windows 實機及 Agent／Client 接線留待後續驗收。

PR #33 於 2026-12-04 18:17:00（UTC+8）合併至 `main` 並關閉，合併提交為 `d18c37e`，驗收 tag 為 `viya-cron-match-rows-json-v0.1.0`。 [PR #33](https://github.com/dawning-data-app/ollama-windows-poc/pull/33) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-match-rows-json-v0.1.0)

## SAS Viya Cron Windows LLM HTTP Client

Viya 呼叫端先建立並管理同步 `httpx.Client`，再與 `WindowsLLMClientConfig` 一起注入 `WindowsLLMClient`。Client 使用設定的逾時，同步送出只包含 `question_id` 的 `POST /v1/answers`。PR #35 合併時，成功回應保留原題號、繁中結論及必填的 Viya 端 `AnswerState`，合法值為 `Answered`、`NoMatch`、`Indeterminate`、`Failed`。PR #48 後續將成功回應收斂為三態。 [呼叫範例與契約](../poc/viya-cron/README.md#viya-呼叫端的-python-implementation-工作契約) · [三態作答契約驗收](#sas-viya-cron-q1-與批次三態作答契約)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 本機 Q1 HTTP 往返 | 通過。以 Uvicorn 和 Q1 processor 替身驗證單次分派，核對實際應用層 Headers 僅有 Bearer `Authorization` 與 JSON `Content-Type`。錯誤 token 回 `401` 且零分派，錯誤題號回 `422`，processor 未接線回 `500`。 |
| 回應與傳輸錯誤 | 通過。HTTP 替身驗證四種作答狀態。缺欄、`null`、未知值，以及無效 JSON、題號不符或空白結論均回報 `WindowsLLMClientError`。另核對呼叫端可重用注入的連線，以及逾時、連線錯誤與重新導向的處理。 [Client 測試](../poc/viya-cron/tests/test_viya_job_windows_llm_client.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `3f62c78` 與合併提交 `5e9bab1` 各通過 197 項離線測試。合併快照包含 9 項 Client 與 Config 測試，`uv lock --offline --check` 也通過。 |
| Codex Code Review | 已審查 PR 最終提交 `3f62c78`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/35#issuecomment-7469831236) |

合併驗收使用 macOS arm64、CPython `3.12.12` 與本機替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。當時的 loopback 測試由替身提供 `answer_state`。正式 FastAPI 回應欄位後續由 PR #37 接上。跨主機部署端的 Header allowlist、CAS 回寫及 SAS Viya 排程留待後續驗收。 [Q1 非同步 HTTP 作答驗收](#sas-viya-cron-windows-llm-q1-非同步-http-作答)

PR #35 於 2026-12-07 10:28:15（UTC+8）合併至 `main` 並關閉，合併提交為 `5e9bab1`，驗收 tag 為 `viya-cron-http-client-v0.1.0`。 [PR #35](https://github.com/dawning-data-app/ollama-windows-poc/pull/35) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-http-client-v0.1.0)

## SAS Viya Cron 具名唯讀 CAS MCP

`search_cas_table(keyword, table_name)` 要求非空白的關鍵字及表名，並在單一 `caslib` 查詢啟動設定核准的表。同步 `MCPTableProbe` 傳出表名並核對回應來源。搜尋成功仍回傳 `caslib`、`table_name`、`columns` 與 `matched_rows`，零筆保留表來源與欄名。零參數 `read_cas_table()` 沿用啟動時指定的固定表。 [MCP 操作說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 具名查詢與拒絕 | 通過。同一個 loopback MCP Server 使用兩張合成核准表，以相同關鍵字驗證不同命中列、正確表來源、具名零筆的欄名，以及同步 Probe 實際送出的參數。漏傳、無效及未核准表名都回 MCP 工具錯誤，且開啟零個 CAS session。 [服務測試](../poc/viya-cron/tests/test_mcp_server.py) · [整合測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 搜尋逾時與 CAS 清理 | 通過。以 `9427d5c` 的 Server 重現首個 session 關閉前全讀就開啟第二個 session。修正後，搜尋與全讀共用 HTTP lifespan 管理的單一工作執行緒。測試確認首筆 `close()` 完成後全讀才開啟 session，兩筆查詢與清理皆在同一執行緒完成，HTTP 服務停止後該執行緒也已停止。 [補測提交](https://github.com/dawning-data-app/ollama-windows-poc/commit/85af07561251cd8459db891f519261cb271e9a6a) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `85af075` 與實際合併提交 `2a9315e` 各通過 `uv lock --offline --check` 及 200 項完整離線測試。 |
| Codex Code Review | 已審查 PR 最終提交 `85af075`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/36#issuecomment-7471084082) |

合併驗收使用 macOS arm64、CPython `3.12.12` 與合成 CAS 資料。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。Q1 非同步接線已另以本機具名 MCP Server 驗收。正式 CAS 與 Windows 實機留待後續。 [Q1 非同步 HTTP 作答驗收](#sas-viya-cron-windows-llm-q1-非同步-http-作答)

PR #36 於 2026-12-07 11:46:27（UTC+8）合併至 `main` 並關閉，合併提交為 `2a9315e`，驗收 tag 為 `viya-cron-cas-mcp-named-search-v0.1.0`。 [PR #36](https://github.com/dawning-data-app/ollama-windows-poc/pull/36) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-mcp-named-search-v0.1.0)

## SAS Viya Cron Windows LLM Q1 非同步 HTTP 作答

Viya Client 透過同步 `POST /v1/answers` 送出 Q1。FastAPI 等待共用的 `QuestionProcessor.run(question_id)`，由正式 DI 註冊的 Q1 服務透過具名 MCP 查表、執行既有判定並等待 OpenCode 產文與 session 清理。同次成功回應包含 `question_id`、`conclusion` 與 `answer_state`。Q1 的狀態為 `Answered`、`NoMatch` 或 `Indeterminate`。 [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| Viya Client 與具名 MCP 往返 | 通過。Viya Client 經 Uvicorn 呼叫正式 HTTP 路由，再走實際 loopback MCP Server 查詢非預設的核准表。用合成 CAS 資料與 OpenCode 替身核對三種成功狀態、繁中結論、表與列來源，以及 OpenCode 失敗時的 `500`。 [往返測試](../poc/viya-cron/tests/test_viya_job_windows_llm_client.py) |
| 驗證與題號分派 | 通過。核對無效 Bearer 回 `401`、無效請求與未註冊題號回 `422`，並驗證下游零呼叫。同一路由注入 Q2 作答替身時可回 `200` 與三欄答案。 [HTTP 測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `c873bbe` 與合併提交 `4552ea6` 各通過 62 項定向測試及 206 項完整離線測試，合併提交亦通過 `uv lock --offline --check`。 |
| Codex Code Review | 具名 MCP 相容性問題已透過同步 #36 與新增實際傳輸回歸處理，對最終提交 `c873bbe` 的重審無新發現。 [審查紀錄](https://github.com/dawning-data-app/ollama-windows-poc/pull/37#issuecomment-7473156216) |

合併驗收使用 macOS arm64、CPython `3.12.12`。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。實際 OpenCode 模型產文、正式 CAS 資料及跨主機往返仍待驗收。

PR #37 於 2026-12-07 14:02:55（UTC+8）合併至 `main` 並關閉，合併提交為 `4552ea6`，驗收 tag 為 `viya-cron-windows-llm-http-api-v0.4.0`。 [PR #37](https://github.com/dawning-data-app/ollama-windows-poc/pull/37) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-windows-llm-http-api-v0.4.0)

## SAS Viya Cron CAS 批次結果發布

`Gateway` 顯式實作獨立的 `Promoter` 契約。`--publish-table` 模式一次寫入六筆合成資料，讀回核對後送出一次 promote。寫入 session 確認結束後，才開啟獨立 session，驗證 global scope 並依 `question_id` 核對整批資料。原 `Writer.write()` 仍用於 session 表。 [發布契約與實機步驟](../poc/viya-cron/README.md#手動驗收-cas-批次發布)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 批次寫入與跨 session 順序 | 離線通過。CAS 替身驗證單次上傳、完整比對後才 promote、寫入 session 結束後才開啟第二個 session，以及 global scope、繁中原值和等價 UTC 時刻。 [CLI 測試](../poc/viya-cron/tests/test_cas_table_e2e.py) |
| 衝突與發布未確認 | 離線通過。涵蓋事前同名、promote 競態同名、CAS 明確拒絕、回覆遺失、跨 session 核對失敗及清理失敗。鎖定版 SWAT 的四欄 `varchar` 匯入與 CSV 內容也已核對。 [Gateway 測試](../poc/viya-cron/tests/test_table.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `60623f2` 通過 216 項完整離線測試。合併提交 `3402930` 通過 `uv lock --offline --check`、48 項定向測試及 222 項完整離線測試。 |
| Codex Code Review | 對 PR 最終提交 `60623f2` 的審查已完成，無發現。 [審查紀錄](https://github.com/dawning-data-app/ollama-windows-poc/pull/39#issuecomment-7473370899) |

合併驗收使用 macOS arm64、CPython `3.12.12` 及合成資料。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。實機驗收仍待指定核准的 global caslib 與本輪專用表名。完成證據須包含寫入 session 結束後，獨立 session 能核對 global 表的六筆資料。

PR #39 於 2026-12-07 14:06:38（UTC+8）合併至 `main` 並關閉，合併提交為 `3402930`，驗收 tag 為 `viya-cron-cas-batch-publish-v0.1.0`。 [PR #39](https://github.com/dawning-data-app/ollama-windows-poc/pull/39) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-batch-publish-v0.1.0)

## SAS Viya Cron 同步六題批次交付

`run_batch(client, writer)` 由 `BatchRunner` 依固定順序逐題處理 Q1–Q6。`QuestionRunner` 沿用 `WindowsLLMClient` 的同步 HTTP 呼叫與回應驗證，`AnswerStateMapper` 將合法狀態轉為繁中。PR #38 合併時，`Failed` 會產生結果列。PR #48 後續改為記錄單題錯誤並略過該列。六題完成後，合法列共用交付前取得的 UTC `written_at`，經 `BatchWriter` 交付一次。 [操作說明及本機範例](../poc/viya-cron/README.md#viya-job-同步六題批次) · [三態作答契約驗收](#sas-viya-cron-q1-與批次三態作答契約)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 六題順序與整批交付 | 通過。HTTP 替身核對 Q1–Q6 依序各呼叫一次。寫入替身收到一批六列，核對原題號、結論、四種繁中狀態與共用 UTC 時間。合併快照執行 README 範例得到 `accepted`。 [批次測試](../poc/viya-cron/tests/test_viya_job_batch_runner.py) |
| 單題錯誤與交付狀態 | 通過。涵蓋 HTTP 錯誤、逾時、傳輸及回應驗證失敗，錯誤題保留診斷並繼續處理。零筆合法列時回報 `skipped`，寫入替身拒絕整批時回報 `failed`，兩種情境均保留六題摘要。 |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `0a8ca39` 通過 5 項定向測試及 202 項完整離線測試。實際合併提交 `176d86d` 通過 `uv lock --offline --check`、5 項定向測試及 227 項完整離線測試。 |
| Codex Code Review | 已審查 PR 最終提交 `0a8ca39`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/38#issuecomment-7473582039) |

合併驗收使用 macOS arm64、CPython `3.12.12` 與本機替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。PR #41 後續完成 Runner 與 CAS 批次發布的本機整合驗收。實際 Windows 六題接線與排程部署仍待驗收。 [批次發布整合驗收](#sas-viya-cron-viya-job-批次結果發布至-cas)

PR #38 於 2026-12-07 14:14:29（UTC+8）合併至 `main` 並關閉，合併提交為 `176d86d`，驗收 tag 為 `viya-cron-batch-runner-v0.1.0`。 [PR #38](https://github.com/dawning-data-app/ollama-windows-poc/pull/38) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-batch-runner-v0.1.0)

## SAS Viya Cron 唯讀 CAS MCP Server 套件化

唯讀 MCP 從 `presentation/mcp_server.py` 搬入 `presentation/mcp_server/`，分開 CLI、服務設定、依賴組裝與 FastMCP 服務。既有 `create_server()` 匯入及 `python -m viya_cron.windows_llm.presentation.mcp_server` 啟動方式維持相容。具名 `search_cas_table(keyword, table_name)` 與零參數 `read_cas_table()` 沿用 PR #36 的回應及 CAS session 順序。 [MCP 操作說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
| --- | --- |
| CLI、設定與組裝 | 通過。比較 PR #36 的 `2a9315e` 與合併提交 `a540f9b`，`--help` 及缺少必填旗標時的 stdout、stderr 和退出碼完全一致。定向測試核對原設定錯誤順序、表名逐字比對、注入的 provider、Bearer 驗證及組裝時零 CAS session。 [服務測試](../poc/viya-cron/tests/test_mcp_server.py) |
| MCP loopback 與清理 | 通過。以合成資料核對兩張核准表、零筆仍回表來源及欄名、固定表全讀，以及無效 Bearer 回 `401` 且零 CAS session。搜尋逾時後，第一筆關閉 session 才開始全讀。HTTP 服務關閉後，共用 worker 也已結束。 [整合測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py#L465) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `b3e39c0` 與合併提交 `a540f9b` 均通過 `uv lock --offline --check` 及 28 項 MCP 定向測試。完整離線回歸分別通過 204 項與 231 項。 |
| Codex Code Review | 已完成對 PR 最終提交 `b3e39c0` 的審查，無發現。 [審查紀錄](https://github.com/dawning-data-app/ollama-windows-poc/pull/40#issuecomment-7474971929) |

合併驗收使用 macOS arm64、CPython `3.12.12` 與本機替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。真實 CAS 與 Windows 部署留待後續驗收。

PR #40 於 2026-12-07 15:30:36（UTC+8）合併至 `main` 並關閉，合併提交為 `a540f9b`，驗收 tag 為 `viya-cron-cas-mcp-server-v0.1.0`。 [PR #40](https://github.com/dawning-data-app/ollama-windows-poc/pull/40) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-mcp-server-v0.1.0)

## SAS Viya Cron Viya Job 批次結果發布至 CAS

`run_batch(client, writer)` 可注入 `CASBatchWriter`，將本輪合法列一次寫入 session 暫存表，核對後才 promote。寫入 session 確認結束後，才由獨立 session 核對 global scope、題號、結論、繁中作答狀態與 UTC `written_at`。核對及清理成功後回報 `accepted`。手動驗收 CLI 的 `--publish-table` 模式共用發布流程並保留其輸出契約。 [批次 Writer](../poc/viya-cron/src/viya_cron/viya_job/cas_batch_writer.py) · [共用發布流程](../poc/viya-cron/src/viya_cron/integration/table/batch_publish.py)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 整批交付與獨立讀回 | 離線通過。六題全合法時發布六筆，一題回應無效時發布其餘五筆。核對合法的「作答失敗」仍交付、結論尾端空白處理及等價 UTC 時刻。全無合法列時回報 `skipped`，CAS 呼叫為零。 [整合測試](../poc/viya-cron/tests/test_viya_job_cas_batch_publish.py) |
| 部分寫入、同名與未確認發布 | 離線通過。替身讓前四筆留在暫存表，第 5 筆失敗後 promote 為零次。清理後另一個 session 查無該批 global 表。既有同名表保留，發布結果未確認時回報 `failed` 並保留六題摘要。成功與失敗後均還原 SWAT 選項。 [整合測試](../poc/viya-cron/tests/test_viya_job_cas_batch_publish.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `2889060` 通過鎖檔檢查與 234 項完整離線測試。合併提交 `ce4a41f` 通過 `uv lock --offline --check`、7 項批次發布整合測試、21 項手動 CLI 回歸及 238 項完整離線測試。 |
| Codex Code Review | 已審查 PR 最終提交 `2889060`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/41#issuecomment-7476216548) |

驗收使用 macOS arm64、CPython `3.12.12` 與本機 HTTP、CAS session 替身。在 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。CAS 實機驗收待管理者指定核准的 caslib 與本輪專用表名。正式 Windows 六題往返與排程部署另行驗收。

PR #41 於 2026-12-07 16:26:40（UTC+8）合併至 `main` 並關閉，合併提交為 `ce4a41f`，驗收 tag 為 `viya-cron-job-cas-publish-v0.1.0`。 [PR #41](https://github.com/dawning-data-app/ollama-windows-poc/pull/41) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-job-cas-publish-v0.1.0)

## SAS Viya Cron Q2–Q6 CAS 月表具名唯讀

唯讀 MCP 以 `MCPServerConfig.caslib` 與 CAS 帳號權限限定資料範圍。`read_cas_table(table_name)` 回傳原始欄名與資料列，`cas_table_exists(table_name)` 回傳存在性。兩個工具均使用 Server 設定的資料館。移除了固定全讀表、搜尋表清單、搜尋欄位設定及 `search_cas_table`。Q2–Q6 在作答端依題意決定月份、表名、租用欄位與覆蓋，答案保留實際表名及當次讀取列序。 [MCP 操作說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
| --- | --- |
| MCP 工具與資料館邊界 | 通過。Loopback 核對兩個具名工具、完整原始欄列、空表欄位、表存在性、Bearer 驗證及 CAS session 清理。請求帶入其他 `caslib` 或欄位選擇時，在開啟 CAS session 前拒絕。 [MCP 服務測試](../poc/viya-cron/tests/test_mcp_server.py) |
| Q2–Q6 月表作答 | 合成資料通過。Q2 核對 7、8 月各讀一次及合計 10 天。Q3 核對 1–10 月共 56 筆，10 月最多、共 8 筆。Q4 核對 8/9 和 8/10 各兩筆重疊。Q5 核對兩段共 11 天無租用紀錄。Q6 於 11 月缺表時全讀零張表，回報租用紀錄及可租性未知。有 11 月來源時只全讀該月。 [月表往返測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| Q1 相容性 | #43 的合併快照仍有兩條 Q1 路徑依賴已移除的 `search_cas_table`。當時本機往返均回報 `Indeterminate / query_failed`，CAS session 開啟次數為零。PR #45 後續恢復非同步 HTTP 作答並退役同步舊接線。 [後續 Q1 驗收](#sas-viya-cron-q1-具名唯讀-mcp-作答) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `0e8fca8` 通過 237 項完整離線測試。合併提交 `c16d73d` 通過 `uv lock --offline --check`、31 項 MCP 定向測試及 244 項完整離線測試。 |
| Codex Code Review | 已完成對 PR 最終提交 `0e8fca8` 的審查，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/43#issuecomment-7477471995) |

合併驗收使用 macOS arm64、CPython `3.12.12`、本機 MCP loopback 與 CAS 替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。正式 SAS Viya 的月表可見性、帳號讀取權限、實體欄名與日期型別仍待唯讀驗收。

PR #43 於 2026-12-07 17:24:46（UTC+8）合併至 `main` 並關閉，合併提交為 `c16d73d`，驗收 tag 為 `viya-cron-q2-q6-mcp-answer-v0.2.0`。 [PR #43](https://github.com/dawning-data-app/ollama-windows-poc/pull/43) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-q2-q6-mcp-answer-v0.2.0)

## SAS Viya Cron 具名唯讀 CAS MCP 省略 caslib

PR #42 以 #43 的具名工具為基底。`read_cas_table(table_name)` 成功回應只含 `table_name`、`columns`、`rows`，`cas_table_exists(table_name)` 成功回應只含 `table_name`、`exists`。Server 依啟動設定讀取固定 `caslib`，消費端依表名核對回應並使用本機設定記錄查詢來源。MCP Server 與消費端配對更新。 [MCP 操作說明](../poc/viya-cron/README.md#windows-唯讀-cas-mcp-server)

| 驗收項目 | 結果與證據 |
| --- | --- |
| MCP 成功回應與固定查詢範圍 | 通過。正式 MCP SDK 經本機 loopback 核對兩個工具的輸出 schema、結構化回應及文字 JSON。全表讀取涵蓋有資料與零筆，存在性涵蓋找到與找不到。CAS 替身核對查詢使用固定資料館，非法引數在開啟 CAS session 前拒絕。 [MCP 服務測試](../poc/viya-cron/tests/test_mcp_server.py) |
| 消費端與 Q2–Q6 月表 | 通過。覆蓋具名回應表名不符時拒絕、保留本機 `caslib` 檢查，以及 Q2–Q6 依需求讀取月表的回歸。 [月表往返測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `3d19502` 與合併提交 `80a7393` 均通過 `uv lock --offline --check` 和 245 項完整離線測試。 |
| Codex Code Review | 已完成對 PR 最終提交 `3d19502` 的審查，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/42#issuecomment-7478451611) |

合併驗收使用 macOS arm64、CPython `3.12.12`、本機 MCP loopback 及 CAS 替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。合併前的真實 CAS 與本機 OpenCode 實測使用舊版搜尋工具。新版具名工具的真實 CAS 往返仍待驗收。Q1 遷移及 OpenCode 產文調整分別由 PR #45 與 #44 接續。 [Q1 驗收](#sas-viya-cron-q1-具名唯讀-mcp-作答)

PR #42 於 2026-12-07 18:02:52（UTC+8）合併至 `main` 並關閉，合併提交為 `80a7393`，驗收 tag 為 `viya-cron-cas-mcp-omit-caslib-v0.1.0`。 [PR #42](https://github.com/dawning-data-app/ollama-windows-poc/pull/42) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-mcp-omit-caslib-v0.1.0)

## SAS Viya Cron OpenCode 結構化作答

OpenCode Server 由 `viya-cron-answer.md` 載入固定作答規則，Python Client 傳入題文、查詢判定與 JSON Schema，從 `info.structured` 驗證 `answered` 或 `no_answer` 並清理 session。Q1 的 `answer_state` 由查詢判定提供，所以 Agent 能用 `answered` 回傳「查無資料」或「無法判定」的結論。 [Agent 契約與輸入範例](../poc/viya-cron/config/.opencode/agents/viya-cron-answer.md) · [Q1 HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 鎖檔與離線回歸 | 通過。合併提交 `cd106d0` 通過 `uv lock --offline --check` 與 247 項完整離線測試。涵蓋回傳驗證、Q1 HTTP 錯誤映射、逾時與取消清理及 session 隔離。 |
| 本機 OpenCode 與 Ollama | PR 最終提交 `ed2a1a7` 及合併提交 `cd106d0` 的五組合成 inline 案例均通過。涵蓋 Q1 有租用資料、查無資料與查詢失敗，及 Q6 涵蓋期間、Q4 重疊紀錄。使用 macOS arm64、OpenCode `1.19.5` 與本機 Ollama `qwen3.5:9b`。五組均取得 `answered` 與繁中結論，驗收後 session 數為零。 |
| File part 與輸入契約 | 第五組 JSON 與 file part 格式已比對 Client、Schema 及 ContextBuilder。Client 接線、檔案讀取完整性及 file part 實機驗證留待後續。合併後的 `AnswerReason` 含 `source_missing`，Agent Markdown 的原因表尚未列入。 |
| Codex Code Review | 已完成對 PR 最終提交 `ed2a1a7` 的審查，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/44#issuecomment-7478535879) |

實機案例使用合成資料，從 Python Client 驗證 OpenCode 作答。PR #45 後續完成 Q1 對新版具名 CAS MCP 的離線驗收。真實 CAS 往返仍待驗收。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線回歸。 [本機啟動與 Q1 驗收](../poc/viya-cron/README.md#驗證-q1-結構化作答) · [Q1 具名讀表驗收](#sas-viya-cron-q1-具名唯讀-mcp-作答)

PR #44 於 2026-12-07 18:06:19（UTC+8）合併至 `main` 並關閉，合併提交為 `cd106d0`，驗收 tag 為 `viya-cron-opencode-agent-v0.4.0`。 [PR #44](https://github.com/dawning-data-app/ollama-windows-poc/pull/44) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-opencode-agent-v0.4.0)

## SAS Viya Cron Q1 具名唯讀 MCP 作答

Viya Job 經 `POST /v1/answers` 送出 Q1。非同步服務以 `read_cas_table(table_name)` 讀取 `TAIPEI_ARENA_202601_V2`，再把資料列與 `TableAnswerSource` 交由 `Q1Handler` 判定。Handler 核對活動全名及租期是否與 2026 年 1 月重疊，保留原始起訖日。內部來源含表名及命中列的原始 `row_id`。HTTP 維持 `question_id`、`conclusion`、`answer_state`。 [Q1 操作說明](../poc/viya-cron/README.md#q1-透過本機唯讀-mcp-作答) · [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| HTTP／MCP loopback | 通過。正式 HTTP 路由與 MCP Server 使用合成 CAS 資料及 OpenCode 替身。單次 Q1 請求只傳 `table_name`，觸發一次 `table.fetch` 和一次 `Q1Handler.handle()`。判定結果為用心音樂國際有限公司、娛樂、2026-01-05 至 2026-01-11，並可核對表名與原始列 ID。 [往返測試](../poc/viya-cron/tests/test_viya_job_windows_llm_client.py) |
| 判定與既有呼叫端 | 通過。核對活動全名、跨月日期邊界、零筆、多筆及無效資料。涵蓋 Q2–Q6 單表及月表組裝、HTTP 驗證與 OpenCode 結構化結論的回歸。 [Q1 判定測試](../poc/viya-cron/tests/test_answer_pipeline.py) · [Q2–Q6 測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) · [HTTP 測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `83f74c8` 及合併提交 `42bd020` 均通過鎖檔檢查、237 項完整離線測試與差異空白檢查。 |
| Codex Code Review | 已審查 PR 最終提交 `83f74c8`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/45#issuecomment-7544070157) |

合併驗收使用 macOS arm64、CPython `3.12.12`、本機 loopback 與替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。該次使用合成 CAS 資料。PR #46 後續在 Mac 補驗真實 CAS 月表、租期格式與列來源。 [Q1 CAS 實機驗收](#sas-viya-cron-q1-cas-實機驗收)

PR #45 於 2026-12-09 15:42:49（UTC+8）合併至 `main`，隨後關閉。合併提交為 `42bd020`，驗收 tag 為 `viya-cron-q1-mcp-answer-v0.2.0`。 [PR #45](https://github.com/dawning-data-app/ollama-windows-poc/pull/45) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-q1-mcp-answer-v0.2.0)

## SAS Viya Cron Q1 與批次三態作答契約

Q1 的 `POST /v1/answers` 與 Viya Cron 使用相同的三個成功回應欄位。`question_id` 原樣回傳，`conclusion` 為非空白字串，`answer_state` 為 `Answered`、`NoMatch` 或 `Indeterminate`。有相關資料但證據不足時回 `Indeterminate`。查表或來源驗證失敗時，在呼叫 OpenCode 前回 HTTP 500 `internal_error`。 [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 三態跨端交付 | 通過。以正式 FastAPI 路由、Viya Client 與 `run_batch` 核對三態、CAS 中文映射及有效結果列。PR #48 驗收時 Q2–Q6 尚未註冊，回 HTTP 422，後續由 PR #47 接線。 [跨端測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 單題錯誤與批次寫入 | 通過。Q1 來源失敗回遮蔽的 500 且零 Agent 呼叫。整批無有效列時回 `skipped`。替身回 HTTP 200 `Failed` 時，Cron 記錄 `QuestionFailure` 並略過該列，其餘有效列仍可寫入。 [批次測試](../poc/viya-cron/tests/test_viya_job_batch_runner.py) |
| 鎖檔與離線回歸 | 通過。PR 最終提交 `58905c7` 通過 241 項完整離線測試。合併提交 `ec43853` 重跑鎖檔檢查、241 項完整離線測試及差異空白檢查。 |
| Codex Code Review | 已審查 PR 最終提交 `58905c7`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/48#issuecomment-7546512436) |

本次合併驗收使用 macOS arm64、CPython `3.12.12`、合成資料與本機替身。從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。真實 Windows、Viya Job 與 CAS 往返未納入本次驗收。

PR #48 於 2026-12-09 17:32:13（UTC+8）合併至 `main` 並關閉。合併提交為 `ec43853`，驗收 tag 為 `viya-cron-answer-contract-v0.1.0`。 [PR #48](https://github.com/dawning-data-app/ollama-windows-poc/pull/48) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-answer-contract-v0.1.0)

## SAS Viya Cron Q1 CAS 實機驗收

Q1 透過具名唯讀 MCP 讀取 `TAIPEI_ARENA_202601_V2`。`Q1Handler` 讀取 `活動名稱`、`廠商`、`活動類型`、`租用起始日`、`租用結束日` 五欄，將數值 `YYYYMMDD` 租期轉成 `YYYY-MM-DD`，並按當次讀取的列序產生 `2026-01:列序`。既有六欄來源保留原始文字 `row_id`。通用 MCP 工具保留原始欄位和值，合併版沿用 PR #48 的三態及 HTTP 500 行為。 [Q1 操作說明](../poc/viya-cron/README.md#q1-透過本機唯讀-mcp-作答) · [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| Mac 單題實機往返 | 通過。與修正提交 `9d37df3` 一致的程式差異，在 macOS 本機只送出一筆 Q1，經真實 CAS、OpenCode `1.19.5` 與 Ollama `qwen3.5:9b` 得到 `200 / Q1 / Answered`。答案為用心音樂國際有限公司、娛樂、2026-01-05 至 2026-01-11。 [PR 驗收說明](https://github.com/dawning-data-app/ollama-windows-poc/pull/46#issuecomment-7547365933) |
| 同輪來源與清理 | 通過。MCP 只讀固定表一次，回傳 5 筆且唯一命中。Q1 將 `20260105.0` 與 `20260111.0` 轉成 ISO 日期，來源列識別為 `2026-01:2`。CAS 與 OpenCode session 均確認清理。 |
| CAS session 診斷 | 先前曾在建立 CAS session 時回報查詢失敗。成功重驗時使用同一組設定與身份，直接 CAS 和 MCP 都能建立 session 並確認固定表可見。先前失敗未重現，原因未確認。 |
| 合併快照鎖檔與離線回歸 | 通過。合併提交 `4b512df` 使用 macOS arm64、CPython `3.12.12`，通過 `uv lock --offline --check` 與差異空白檢查。離線回歸 242 項通過，1 項 Windows 實機測試按預期跳過。 |
| Windows 與 Viya Job | 實機未驗證。Windows 新增預設跳過的 `unittest`，須明確啟用才連同機服務。Mac 驗收由本機 HTTP 呼叫端發送單題。 [Windows 驗收入口](../poc/viya-cron/tests/test_q1_windows_e2e.py) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑離線回歸。

PR #46 於 2026-12-09 18:13:43（UTC+8）合併至 `main` 並關閉。合併提交為 `4b512df`，驗收 tag 為 `viya-cron-q1-cas-e2e-v0.1.0`。 [PR #46](https://github.com/dawning-data-app/ollama-windows-poc/pull/46) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-q1-cas-e2e-v0.1.0)

## SAS Viya Cron Q2–Q6 非同步 HTTP 作答

Viya Job 沿用 `POST /v1/answers` 呼叫 Q2–Q6。Windows LLM 透過 async MCP 逐月查詢，呼叫 `cas_table_exists` 和 `read_cas_table` 時只傳 `table_name`。服務核對回傳表名，保留當次讀取列序，以既有規則判定後交給 OpenCode 產文。HTTP 沿用 `question_id`、`conclusion`、`answer_state`。MCP Server 和直接 CAS 介面仍用 `caslib` 定位資料館。 [HTTP 契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md)

| 驗收項目 | 結果與證據 |
| --- | --- |
| Q2–Q5 月表作答 | 正式 HTTP 路由搭配 loopback MCP、合成 CAS 和 OpenCode 替身通過。Q2 讀 7、8 月，租期合計 10 天。Q3 讀 1–10 月，共 56 筆，10 月最多、共 8 筆。Q4 驗證 8/9、8/10 各兩筆重疊。Q5 驗證兩段共 11 天無租用紀錄，可租性仍待確認。 [月表往返測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| Q6 清冊與來源 | 通過。查詢 1–11 月表存在性，11 月缺表時零次全讀，回 `Indeterminate / insufficient_coverage`。11 月存在時再確認一次，只全讀該月。涵蓋清冊缺口、兩次確認間缺表、空表及當次列序。 [清冊與空表測試](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 同步 MCP 退役及相容性 | 已移除同步探針。刪檔前後的引用掃描確認現行匯入、呼叫及操作範例均已遷移。直接 CAS `caslib`、非 MCP 探針注入、Q1 三態及批次略過單題失敗行為通過回歸。 [直接 CAS 測試](../poc/viya-cron/tests/test_windows_llm.py) · [跨端批次測試](../poc/viya-cron/tests/test_windows_llm_http_api.py) |
| 鎖檔與完整回歸 | 合併提交 `5ca0c5c` 在 macOS arm64、CPython `3.12.12` 通過 `uv lock --offline --check` 及差異空白檢查。共 241 項測試，240 項通過，1 項 Q1 Windows 實機測試因未在 Windows 服務主機執行而跳過。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。Windows 與 Viya Job 主機的實機往返仍待驗收。MacBook 往返與 Viya Client 逾時結果見下節。 [MacBook 實機基準](#sas-viya-cron-q1q6-macbook-cas-實機基準)

PR #47 於 2026-12-09 18:21:27（UTC+8）合併至 `main` 並關閉。合併提交為 `5ca0c5c`，驗收 tag 為 `viya-cron-q2-q6-http-answer-v0.1.0`。 [PR #47](https://github.com/dawning-data-app/ollama-windows-poc/pull/47) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-q2-q6-http-answer-v0.1.0)

## SAS Viya Cron Q1–Q6 MacBook CAS 實機基準

2026-12-10 在 MacBook 以 `0e5dda0` 驗收，沿用 PR #46 的本機 loopback 架構與當時的日期相容轉換。使用既有 Viya Client 逐題呼叫 `POST /v1/answers`，經唯讀 MCP 查詢真實 CAS，並以 OpenCode `1.19.5`、Ollama `0.31.1` 與 `qwen3.5:9b` 產文。Viya Client 逾時為 30 秒，單次 MCP 工具呼叫時限為 5 秒。本節實測版本早於 PR #49。 [Mac 單題驗收先例](#sas-viya-cron-q1-cas-實機驗收) · [固定題庫參考答案](../docs/taipei-arena-csv-evaluation.md)

| 題號 | Viya Client 結果與耗時 | 判定與來源 |
| --- | --- | --- |
| Q1 | `200 / Answered`，26.763 秒 | 用心音樂國際有限公司，娛樂，2026-01-05 至 2026-01-11。固定表 `TAIPEI_ARENA_202601_V2` 全讀一次，命中列 `2026-01:2`。 |
| Q2 | `200 / Answered`，18.482 秒 | 中華民國羽球協會。7/25–7/31 七天、8/1–8/3 三天，共十天。來源為 7、8 月表的 `2026-07:4`、`2026-08:1`。 |
| Q3 | 逾時，30.007 秒 | 服務端完成 1–10 月統計，涵蓋十張表共 56 筆。娛樂 33、集會 11、體育 9、藝文 3，10 月最多，共 8 筆。20 次 MCP 呼叫累計 45.424 秒。 |
| Q4 | `200 / Answered`，12.558 秒 | 8/9、8/10 各有兩筆重疊，均為許富凱與八三夭的活動。來源為 8 月表的 `2026-08:2`、`2026-08:3`。 |
| Q5 | `200 / Answered`，14.043 秒 | 7/6–7/12、7/21–7/24 共 11 天無租用紀錄，可租性待確認。來源為 7 月表的 `2026-07:1` 至 `2026-07:4`。 |
| Q6 | 逾時，30.050 秒 | 1–10 月表存在，`TAIPEI_ARENA_202611` 缺表。11 次存在性查詢累計 21.765 秒，全讀零次。服務端判定 `Indeterminate / insufficient_coverage`，11/14–11/15 的租用紀錄及可租性均未知。 |

Q3 與 Q6 均在 Client 逾時後完成產文，Client 未收到 HTTP 回應或結論。六題的 40 個 CAS session、1 個預檢 CAS session 及 6 個 OpenCode session 均確認清理，結束時 OpenCode session 清冊為空。

同日使用相同設定單獨重跑 Q3 一次。Client 再次於 30.003 秒逾時，未收到 HTTP 回應或結論。MCP 共呼叫 12 次，累計 32.522 秒，完成 6 次存在性查詢及 5 張表的全讀。讀取 `TAIPEI_ARENA_202606` 在 5.002 秒觸及 MCP 時限。服務端在 55.634 秒完成處理，判定為 `Indeterminate / query_failed`，未產出整輪統計。12 個查詢 CAS session、1 個預檢 CAS session 及 1 個 OpenCode session 均確認清理，結束時 OpenCode session 清冊為空。

實測 Q1 的 MCP 回應仍以數值交付兩個租用日期欄位。日期遷移待真實 CAS 經 MCP 證實兩欄均回傳 `YYYY-MM-DD` 後另開 topic。Q3、Q6 的逾時另行追蹤，調整後先以現行 Client 時限重驗兩題，再用同一候選版本驗收六題。

Codex 已審查 PR 最終提交 `83a15f9`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/50#issuecomment-7577162254)

PR #50 於 2026-12-10 14:25:14（UTC+8）合併至 `main` 並關閉。合併提交為 `7716704`，驗收紀錄 tag 為 `viya-cron-q1-q6-mac-cas-e2e-v0.1.0`。 [PR #50](https://github.com/dawning-data-app/ollama-windows-poc/pull/50) · [驗收紀錄 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-q1-q6-mac-cas-e2e-v0.1.0)

## SAS Viya Cron CAS MCP 通用資料標準化

`read_cas_table` 保留同次 Fetch 的原始區塊與欄位證據。SWAT Mapper 將資料交給框架無關的標準化流程，依 Policy 確認語意、來源編碼與缺值。原生日期以 `YYYY-MM-DD` 回傳，datetime 保留奈秒與已知 offset。Infinity、已確認日期欄位的無效 YYYYMMDD 或其他不支援的值會使整次讀取回既有 `ToolError`。工具輸入、`table_name`、`columns` 與 `rows` 沿用既有契約。 [MCP 資料值契約](../poc/viya-cron/README.md#read_cas_table-資料值契約)

| 驗收項目 | 結果與證據 |
| --- | --- |
| SWAT 來源與精度 | 通過。以鎖定版 SWAT REST fixture 及純 Python 測試核對同字面的數字與字串、缺值證據、跨區塊 int64、奈秒與 offset。只有可信編碼規則會將八位數日期轉為 ISO date。 [標準化測試](../poc/viya-cron/tests/test_mcp_normalization.py) |
| Gateway、MCP 和非同步作答 | 通過。核對原始 Fetch 區塊、零列欄名、工具 schema、結構化回應與文字 JSON 一致，以及讀取失敗後的 session 清理。現行 Q1–Q6 非同步作答路徑通過回歸。 [Gateway 測試](../poc/viya-cron/tests/test_table.py) · [MCP loopback 測試](../poc/viya-cron/tests/test_mcp_server.py) · [作答回歸](../poc/viya-cron/tests/test_mcp_answer_pipeline.py) |
| 鎖檔與離線回歸 | 合併提交 `7fae412` 通過 `uv lock --offline --check` 與差異空白檢查。macOS arm64、CPython `3.12.12` 的完整離線回歸共 251 項，250 項通過，1 項 Windows 實機測試按預期跳過。 |
| Codex Code Review | 已審查 PR 最終提交 `6f96409`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/49#issuecomment-7576779321) |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v` 可重跑。此版對 `TAIPEI_ARENA_202601_V2` 保留租用日期的原始數值。啟用 YYYYMMDD 覆寫前須核對原始 CAS 欄位證據並驗證實機往返。 [既有 Q1 實機基線](#sas-viya-cron-q1-cas-實機驗收)

PR #49 於 2026-12-10 14:02:05（UTC+8）合併至 `main` 並關閉。合併提交為 `7fae412`，驗收 tag 為 `viya-cron-cas-mcp-normalization-v0.1.0`。 [PR #49](https://github.com/dawning-data-app/ollama-windows-poc/pull/49) · [驗收 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-mcp-normalization-v0.1.0)

## SAS Viya Cron CAS MCP 逐表唯讀驗收

PR #51 新增顯式啟用的 MCP 驗收測試。清冊包含 Q1 固定表 `TAIPEI_ARENA_202601_V2`、1 月月表 `TAIPEI_ARENA_202601_V2_UTF8_BOM` 及 2–11 月月表。每張表先呼叫 `cas_table_exists`，確認存在時才呼叫一次 `read_cas_table`。工具分別記錄查詢耗時、回傳欄位與筆數、起訖日期的 JSON 型別與缺值，以及異常階段。結果存為 `results.md` 與 `evidence.json`。 [正式來源表驗收說明](../poc/viya-cron/README.md#手動驗收-q1q6-的正式-cas-來源表) · [驗收測試](../poc/viya-cron/tests/test_cas_mcp_table_verification.py)

| 驗收項目 | 結果與證據 |
| --- | --- |
| 逐表查核與報告 | 四項合成案例通過。核對 12 表順序與工具呼叫次數、缺表及錯誤後續跑、空表、欄位相容性、日期 JSON 型別與缺值，以及報告去敏。 |
| 鎖檔與離線回歸 | 合併提交 `5b78d74` 在 macOS arm64、CPython `3.12.12` 通過 `uv lock --offline --check`。完整離線回歸共 256 項，254 項通過，兩項實機測試按設定跳過。 |
| Codex Code Review | 已審查 PR 最終提交 `3f569a4`，回報未發現重大問題。 [審查結果](https://github.com/dawning-data-app/ollama-windows-poc/pull/51#issuecomment-7577544123) |
| 正式 MCP／CAS | 12 張候選表的實機結果待在核准的 MCP 服務主機驗收。 |

PR #51 於 2026-12-10 14:34:49（UTC+8）合併至 `main` 並關閉。合併提交 `5b78d74` 標記為 `viya-cron-cas-mcp-table-verification-v0.1.0`。 [PR #51](https://github.com/dawning-data-app/ollama-windows-poc/pull/51) · [驗收工具 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-mcp-table-verification-v0.1.0)

## SAS Viya Cron Q1–Q6 CAS 日期修正後驗收

2026-12-11 在 macOS 以 `e4a162d` 驗收上游日期修正後的來源表。沿用本機 loopback 上的 Viya Client 和 Windows LLM 作答服務，透過唯讀 MCP 查詢真實 CAS，使用 OpenCode `1.19.5`、Ollama `0.31.1` 與 `qwen3.5:9b`。Client、MCP 單次呼叫與 OpenCode 的時限分別為 30、5、120 秒。先驗 Q1，再以同版逐題續驗 Q2–Q6。 [HTTP 作答契約](../poc/viya-cron/src/viya_cron/windows_llm/presentation/http-contract.md) · [MacBook 實機基準](#sas-viya-cron-q1q6-macbook-cas-實機基準)

### 日期表示

| 證據層 | Q1 起訖日期 |
| --- | --- |
| CAS 欄位與同次 Fetch | 固定表 `TAIPEI_ARENA_202601_V2`。兩欄的 `ColumnInfo` type 為 `double`、format 為 `YYMMDD`。同次 Fetch 的 schema 為 `double / YYMMDD10.`，命中第 2 列的原值為 SAS 日數 `24111`、`24117`。 |
| SWAT | `SASDataFrame.colinfo` 保留 `double / YYMMDD10.`，命中列的兩個 Python 值均為 `datetime.date`。 |
| MCP 與作答 | MCP 回 JSON 字串 `"2026-01-05"`、`"2026-01-11"`，與服務端判定及 Client 繁中結論一致。Q2–Q5 同次讀到的月表日期均為 ISO 字串。 |

### 30 秒 Client 驗收

| 題號 | Client 結果 | 同次來源核對與判定 |
| --- | --- | --- |
| Q1 | `200 / Answered`，24.519 秒 | 通過。命中固定表第 2 列，廠商、活動類型與租期相符。 |
| Q2 | 逾時，30.035 秒 | 未通過。7、8 月兩張表均可讀。服務端於 31.265 秒完成判定，7/25–7/31 七天、8/1–8/3 三天，共十天。Client 未收到答案。 |
| Q3 | 逾時，30.008 秒 | 未通過。服務端於 47.844 秒完成判定，1–10 月共 56 筆。娛樂 33、集會 11、體育 9、藝文 3，10 月以 8 筆居首。Client 未收到答案。 |
| Q4 | `200 / Answered`，12.797 秒 | 通過。8/9、8/10 各有兩筆租用紀錄重疊，日期、筆數及活動名稱與同次 8 月表相符。 |
| Q5 | `200 / Answered`，15.280 秒 | 通過。7/6–7/12、7/21–7/24 共 11 天無租用紀錄，可租性待確認。 |
| Q6 | `200 / Indeterminate`，28.615 秒 | 通過。同次確認 1–10 月表存在、11 月缺表，服務端判定 `insufficient_coverage`。Client 收到結論，11/14–11/15 的租用紀錄與可租性均未知。 |

整輪為 4／6，未通過。Q2 的 4 次 MCP 呼叫累計 8.209 秒，OpenCode 段 23.008 秒。Q3 的 20 次 MCP 呼叫累計 39.718 秒，其中 CAS session 開啟累計 28.196 秒。Q6 的 11 次存在性查詢累計 21.219 秒，零次全讀。Q1 與其欄位預檢的 2 個 CAS session 及 1 個 OpenCode session 均確認清理。Q2–Q6 的 39 個 CAS session 及 5 個 OpenCode session 亦確認清理。

### 60 秒本機診斷與清理停點

另以本機 Client 60 秒設定診斷，MCP 單次維持 5 秒。Q2 在 21.821 秒收到 `200 / Indeterminate`，服務端原因為 `query_failed`。7 月表的首次存在性查詢在 0.385 秒回錯，CAS 連線建立失敗，未觸及 MCP 或 Client 時限。OpenCode session 已確認清理，CAS session 清理未確認，Q3 未送出。

後續預檢曾在建立 CAS session 時收到 HTTP `401`。再次預檢可建立 session 並執行唯讀查詢，但結束時收到 `ConnectionError`，清理未確認。最後查核的清冊與詳情均可讀，帳號下有一個可見 session，其最近動作時間與預檢接近，仍缺少可比對的識別證據，動作歷史查詢回 HTTP `403`。保留該 session，收尾查核未再送題。60 秒診斷未完成，正式驗收維持原判定。

PR #52 於 2026-12-14 15:27:53（UTC+8）合併至 `main` 並關閉。合併提交為 `ab76e3e`，驗收紀錄 tag 為 `viya-cron-cas-date-e2e-v0.1.0`。 [PR #52](https://github.com/dawning-data-app/ollama-windows-poc/pull/52) · [驗收紀錄 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-date-e2e-v0.1.0)

## Local Excel POC

| 實驗 | 已確認的結果與限制 |
|---|---|
| [E001](E001/README.md)、[E002](E002/README.md) | 官方 extension 的 session 邊界與檔案引用已觀察到，既有 backend 的側邊欄相容性已驗證。 |
| [E003](E003/README.md)、[E004](E004/README.md) | 首輪 Mac 隔離實驗無法判定，第二輪通過有限的隔離工具鏈驗證。完整 GUI E2E 仍待驗。 |
| [E005](E005/README.md)–[E009](E009/README.md) | 保留各輪自主 Excel 候選的失敗、限時未完成與未執行案例。E009 的 thinking 工具鏈前提成功，Mac 完整 Excel 驗收仍未達成。 |
| [E010](E010/README.md) | Windows 固定工具、程序樹和若干前置檢查已驗證。缺少核准的 OS 隔離政策，正式案例未執行，整體無法判定。 |
