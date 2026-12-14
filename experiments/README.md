# 實驗索引

每個實驗的 README 記錄驗收條件、實測結果與適用限制。跨實驗的結論見[驗證摘要](VALIDATION-SUMMARY.md)。

## Local Excel POC

| 實驗 | 驗證範圍 |
|---|---|
| [E001](E001/README.md) | 官方 extension 的 session 邊界與檔案引用 |
| [E002](E002/README.md) | 現成側邊欄前端與既有 backend 相容性 |
| [E003](E003/README.md) | Mac 工具執行的檔案隔離 |
| [E004](E004/README.md) | 隔離 runtime 的第二輪有限驗證 |
| [E005](E005/README.md) | 以資料探索與輸出證據約束自主 Excel 分析 |
| [E006](E006/README.md) | 短式流程的三個 fresh MVP |
| [E007](E007/README.md) | 單一測試視窗的環境基線與固定短流程 |
| [E008](E008/README.md) | 條件式探索與錯誤停止指令 |
| [E009](E009/README.md) | 固定 Qwen 的 thinking 工具鏈與條件式 Excel MVP |
| [E010](E010/README.md) | 原生 Windows 工具鏈與 OS 隔離 MVP |

## SAS Viya CAS

[E011](E011/README.md) 已通過指定 CAS 的真實登入驗收。Mac arm64 上的 SWAT 1.17.2 使用核准 CA PEM 透過 HTTPS `55232` 建立新 session、取得 `serverStatus` 的 `severity == 0`，並確認清理。實驗已合併至 `main`，標記為 `swat-cas-login-v0.1.0`。 [PR #4](https://github.com/dawning-data-app/ollama-windows-poc/pull/4)

## SAS Viya Cron POC

uv baseline 已通過離線驗收，包含固定 Python `3.12.12` 的 uv 專案骨架與 HTTPS 往返範例。PR #5 已合併至 `main`，合併提交為 `865bcec`，標記為 `viya-cron-baseline-v0.1.0`。 [PR #5](https://github.com/dawning-data-app/ollama-windows-poc/pull/5)

PR #6 至 #8 依序合併 CAS 設定、連線 Provider 與表格 Gateway。PR #9 的手動入口已在 `CASUSER` 實機驗證同一個 session 的登入、合成暫存表讀寫比對與清理。PR #9 已合併至 `main`，合併提交為 `7126dae`，標記為 `viya-cron-cas-e2e-v0.1.0`。 [Viya Cron 操作說明](../poc/viya-cron/README.md) · [CAS E2E 驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-e2e) · [PR #9](https://github.com/dawning-data-app/ollama-windows-poc/pull/9)

PR #10 已將 Windows LLM 的單張 CAS 表讀取與指定欄位關鍵字搜尋合併至 `main`。合併快照的 58 項離線測試通過，包含 6 項讀表與搜尋案例。合併提交為 `8828439`，標記為 `viya-cron-cas-search-v0.1.0`。 [CAS 關鍵字搜尋驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-關鍵字搜尋) · [PR #10](https://github.com/dawning-data-app/ollama-windows-poc/pull/10)

PR #11 已將 Viya Job 可匯入的 Q1–Q6 固定題庫合併至 `main`。六題各有一個 `question_id`，Q1 限定 1 月，Q2 限定 7–8 月。合併快照的 61 項離線測試通過。合併提交為 `4b847d3`，標記為 `viya-cron-question-prompts-v0.1.0`。 [固定題庫驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-固定題庫) · [PR #11](https://github.com/dawning-data-app/ollama-windows-poc/pull/11)

PR #12 已將 Windows LLM 的單張 CAS 表查詢合併至 `main`。一次呼叫 `CASTableProbe.probe(...)` 可取得指定表的來源與完整命中列，零筆命中仍保留來源。合併快照的 66 項離線測試通過。合併提交為 `4f55490`，標記為 `viya-cron-cas-probe-v0.1.0`。 [單張 CAS 表查詢驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-單張-cas-表查詢) · [PR #12](https://github.com/dawning-data-app/ollama-windows-poc/pull/12)

PR #13 已將單表唯讀 CAS MCP 合併至 `main`。Windows 啟動、真實 CAS 及 OpenCode 的命中與零筆案例均通過，合併提交 `8f07d6e` 的 85 項離線回歸也全數通過。標記為 `viya-cron-cas-mcp-v0.1.0`。 [唯讀 CAS MCP 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-單表唯讀-cas-mcp) · [PR #13](https://github.com/dawning-data-app/ollama-windows-poc/pull/13)

PR #14 已將 Windows LLM 的 Q1 Python 作答合併至 `main`。Q1 查詢固定表一次，核對活動全名與 2026 年 1 月租期，回傳答案及表、列來源。合併快照的 79 項離線測試通過。合併提交為 `bbe3231`，標記為 `viya-cron-q1-answer-v0.1.0`。 [Q1 作答驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1-作答) · [PR #14](https://github.com/dawning-data-app/ollama-windows-poc/pull/14)

PR #15 已將 Viya Cron 整體目標流程圖的 HTML 與 SVG 合併至 `main`。圖上以 Q1 示範從固定題號分派、唯讀查表到答案核對與結果查閱，並標註各段實作狀態。Archify Showcase 9 項檢查與四個桌面尺寸驗收全數通過。合併提交為 `cdd94c9`，標記為 `viya-cron-target-flow-v0.1.0`。 [流程圖驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-整體目標流程圖) · [PR #15](https://github.com/dawning-data-app/ollama-windows-poc/pull/15)

PR #16 已將唯讀 MCP 的來源欄名合併至 `main`。`search_cas_table(keyword)` 的成功回應包含同次查詢的 `columns`，零筆也保留表來源與欄名。合併提交 `1e9e8c6` 重跑 85 項離線測試全數通過，標記為 `viya-cron-mcp-column-evidence-v0.1.0`。 [欄名驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-唯讀-mcp-來源欄名) · [PR #16](https://github.com/dawning-data-app/ollama-windows-poc/pull/16)

PR #17 已將 Q1 Python 接入本機唯讀 MCP 並合併至 `main`。`AnswerPipeline.run("Q1")` 可經 MCP 查詢固定核准表，回傳原始租期與可核對的表、列來源。合併提交 `24d7af7` 重跑 96 項離線測試全數通過，標記為 `viya-cron-q1-mcp-answer-v0.1.0`。 [Q1 MCP 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1-經唯讀-mcp-作答) · [PR #17](https://github.com/dawning-data-app/ollama-windows-poc/pull/17)

PR #18 已將 Viya Job Writer 合併至 `main`。Mac 實機在 `CASUSER` 驗證同一個 session 的暫存表寫入、精確讀回與清理。合併提交 `c62121e` 的 102 項離線測試全數通過，標記為 `viya-cron-writer-v0.1.0`。 [Writer 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-viya-job-writer) · [PR #18](https://github.com/dawning-data-app/ollama-windows-poc/pull/18)

PR #19 已將 Q2–Q6 Handler、`AnswerPipeline` 接線與核准單表的唯讀 `read_cas_table()` 合併至 `main`。合成 CAS 資料經本機 MCP 驗證六題作答，合併提交 `6188a75` 的 112 項離線測試全數通過，標記為 `viya-cron-q2-q6-mcp-answer-v0.1.0`。 [Q2–Q6 MCP 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q2q6-經唯讀-mcp-作答) · [PR #19](https://github.com/dawning-data-app/ollama-windows-poc/pull/19)

PR #21 已將 Windows 唯讀 MCP 的啟動入口搬至 `viya_cron.windows_llm.presentation.mcp_server`。合併提交 `a30ab04` 的新入口 `--help` 與 112 項離線測試全數通過，標記為 `viya-cron-windows-mcp-entrypoint-v0.1.0`。 [入口搬遷驗證摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-mcp-啟動入口搬遷) · [PR #21](https://github.com/dawning-data-app/ollama-windows-poc/pull/21)

PR #22 已將 Viya Cron 的 Python `Agent` 與 `OpenCodeAgent` 合併至 `main`。本機 OpenCode 與 Ollama 通過合成 Q1、Q5、Q6 的繁中作答和 session 清理驗收。合併提交 `0a2a6fd` 的 118 項鎖定環境離線測試全數通過，標記為 `viya-cron-opencode-agent-v0.1.0`。 [OpenCode Agent 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-opencode-agent-繁中作答) · [PR #22](https://github.com/dawning-data-app/ollama-windows-poc/pull/22)

PR #24 已將 Windows LLM 的 `ContextBudget` 合併至 `main`。它依呼叫端提供的模型視窗與五項 token 扣抵計算可再加入的 context 額度。合併提交 `82d38c2` 的 121 項離線測試全數通過，標記為 `viya-cron-context-budget-v0.1.0`。 [ContextBudget 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-contextbudget) · [PR #24](https://github.com/dawning-data-app/ollama-windows-poc/pull/24)

PR #20 已將 Windows LLM 的同步 `POST /v1/answers` 合併至 `main`。本機 Uvicorn 以替身驗證 Q1 只分派一次，成功回傳原題號及繁中結論。合併提交 `9135dc0` 的 129 項離線測試全數通過，標記為 `viya-cron-windows-llm-http-api-v0.1.0`。 [HTTP 契約驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-q1-http-契約) · [PR #20](https://github.com/dawning-data-app/ollama-windows-poc/pull/20)

PR #23 已將 Windows LLM Token 容量 Policy 合併至 `main`。呼叫端提供剩餘量與本次需求量，Policy 回傳 `FITS` 或 `DOES_NOT_FIT`。合併提交 `3c70bdf` 的 133 項離線測試全數通過，標記為 `viya-cron-token-capacity-v0.1.0`。 [Token 容量驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-token-容量判定) · [PR #23](https://github.com/dawning-data-app/ollama-windows-poc/pull/23)

PR #25 已將 OpenCode Agent 直接注入與單次作答 session 管理合併至 `main`。呼叫端先建立 `OpenCodeClient`，再注入 Agent。Client 透過 `answer_once()` 完成作答與清理，Agent 組裝作答資料並轉譯公開錯誤。合併提交 `ce212f8` 的 137 項離線測試全數通過，標記為 `viya-cron-opencode-agent-v0.2.0`。 [單次作答驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-opencode-agent-直接注入與單次作答) · [PR #25](https://github.com/dawning-data-app/ollama-windows-poc/pull/25)

PR #26 已將 Windows LLM 的獨立 Tokenizer 合併至 `main`。呼叫端提供本機 Qwen3.5-9B 官方詞表，由 `count_tokens(text: str) -> int` 計算單段原文。合併提交 `517aea2` 的 140 項離線測試及 5 組官方詞表計數樣本均通過，標記為 `viya-cron-windows-llm-tokenizer-v0.1.0`。 [Tokenizer 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-獨立-tokenizer) · [PR #26](https://github.com/dawning-data-app/ollama-windows-poc/pull/26)

PR #27 已將 Windows LLM HTTP API 套件化並合併至 `main`。新增四個 FastAPI provider。OpenCode 共用 app lifespan 的 HTTP 連線池，MCP session 依請求管理。既有 Q1 路由沿用 processor stub。合併提交 `71e3e6f` 的 147 項離線測試全數通過，標記為 `viya-cron-windows-llm-http-api-v0.2.0`。 [HTTP 依賴驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-http-api-依賴與資源生命週期) · [PR #27](https://github.com/dawning-data-app/ollama-windows-poc/pull/27)

PR #28 已將 CAS 命中列的容量分流與 JSONL 暫存合併至 `main`。容量足夠時交回原 `MatchRows`，不足時將整批命中列寫入一份 JSONL，並在 `ArtifactRef` 的使用範圍結束時清理。合併提交 `5cfdd2b` 的鎖檔檢查與 159 項離線測試全數通過，標記為 `viya-cron-match-rows-artifact-v0.1.0`。 [JSONL 暫存驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-命中列-jsonl-暫存) · [PR #28](https://github.com/dawning-data-app/ollama-windows-poc/pull/28)

PR #29 已將 Windows LLM HTTP API 的必填組裝合併至 `main`。`bootstrap_app` 讀取入站 token，將它與 OpenCode、MCP 設定交給 `create_app` 驗證。合併提交 `af5e814` 的鎖檔檢查、22 項 HTTP 定向測試及 166 項完整離線回歸均通過，標記為 `viya-cron-windows-llm-http-api-v0.3.0`。 [HTTP 組裝驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-http-api-必填組裝) · [PR #29](https://github.com/dawning-data-app/ollama-windows-poc/pull/29)

PR #30 已將 OpenCode 作答與 session 清理遷移至 async 並合併至 `main`。FastAPI 管理共用的 `httpx.AsyncClient`，單次作答在回傳前確認遠端 session 已刪除。合併提交 `e74828b` 的鎖檔檢查與 171 項離線測試均通過，標記為 `viya-cron-opencode-agent-v0.3.0`。Q1 HTTP 路由仍使用 processor stub，依表名查詢的 MCP 契約留待後續。 [OpenCode async 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-opencode-agent-非同步作答與清理) · [PR #30](https://github.com/dawning-data-app/ollama-windows-poc/pull/30)

PR #31 已將 Windows LLM HTTP API 的答案路由、Bearer 驗證與 app 組裝拆成獨立模組，並合併至 `main`。既有 `POST /v1/answers` 契約、processor 覆寫入口與資源生命週期維持相容。合併提交 `b1b56b2` 的鎖檔檢查、23 項 HTTP 定向測試及 171 項完整離線回歸均通過，標記為 `viya-cron-windows-llm-http-api-v0.3.1`。 [HTTP API 責任拆分驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-http-api-責任拆分) · [PR #31](https://github.com/dawning-data-app/ollama-windows-poc/pull/31)

PR #32 已將 OpenCode ContextBuilder 合併至 `main`。容量足夠時以計數用的原字串產出 text part，容量不足時從 `ArtifactRef` 產出 `file://` file part。合併提交 `a40d5f3` 的鎖檔檢查及 174 項離線回歸均通過，標記為 `viya-cron-context-builder-v0.1.0`。 [ContextBuilder 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-opencode-contextbuilder) · [PR #32](https://github.com/dawning-data-app/ollama-windows-poc/pull/32)

PR #33 已將 CAS 命中列的單次 JSON 編碼與暫存交付合併至 `main`。呼叫端以相同原文計數並判定容量，Strategy 依判定交付原字串或位元組一致的 UTF-8 `.json` 暫存引用。合併提交 `d18c37e` 的鎖檔檢查、14 項定向測試及 188 項完整離線回歸均通過，標記為 `viya-cron-match-rows-json-v0.1.0`。 [JSON 交付驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-命中列-json-交付) · [PR #33](https://github.com/dawning-data-app/ollama-windows-poc/pull/33)

PR #35 已將 Viya 端的 Windows LLM HTTP Client 合併至 `main`。呼叫端注入自行管理的 HTTPX Client，並從 Q1 成功回應讀取必填的作答狀態。合併提交 `5e9bab1` 的鎖檔檢查及 197 項離線測試全數通過，標記為 `viya-cron-http-client-v0.1.0`。正式 FastAPI 的作答狀態欄位後續由 PR #37 接上。 [HTTP Client 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-http-client) · [PR #35](https://github.com/dawning-data-app/ollama-windows-poc/pull/35)

PR #36 已將具名唯讀 CAS MCP 合併至 `main`。搜尋必須傳入表名，未核准或漏傳時不開啟 CAS session。搜尋與固定表全讀共用同一個工作執行緒，前一筆即使在呼叫端逾時，仍會先關閉自己的 session。合併提交 `2a9315e` 的鎖檔檢查與 200 項離線測試全數通過，標記為 `viya-cron-cas-mcp-named-search-v0.1.0`。 [具名唯讀 CAS MCP 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-具名唯讀-cas-mcp) · [PR #36](https://github.com/dawning-data-app/ollama-windows-poc/pull/36)

PR #37 已合併 Windows LLM Q1 非同步 HTTP 作答至 `main`。Viya Client 在同一次 `POST /v1/answers` 回應取得原題號、繁中結論與 `answer_state`。合併提交 `4552ea6` 通過鎖檔檢查、62 項定向測試與 206 項完整離線回歸，標記為 `viya-cron-windows-llm-http-api-v0.4.0`。本機往返使用實際具名 MCP Server、合成 CAS 資料及 OpenCode 替身。 [Q1 非同步 HTTP 作答驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-windows-llm-q1-非同步-http-作答) · [PR #37](https://github.com/dawning-data-app/ollama-windows-poc/pull/37)

PR #39 已將 CAS 批次結果發布 POC 合併至 `main`。`--publish-table` 模式在寫入 session 結束後，由獨立 session 核對 global 表及整批資料。合併提交 `3402930` 通過鎖檔檢查、48 項定向測試與 222 項完整離線回歸，標記為 `viya-cron-cas-batch-publish-v0.1.0`。實機驗收待指定核准的 global caslib 與專用表名。 [CAS 批次發布驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-批次結果發布) · [PR #39](https://github.com/dawning-data-app/ollama-windows-poc/pull/39)

PR #38 已將 Viya Job 同步六題批次交付合併至 `main`。`run_batch(client, writer)` 依序處理 Q1–Q6，彙整每題結果，讓合法列共用同一個 UTC 寫入時間，再整批交付一次。合併提交 `176d86d` 通過鎖檔檢查、5 項定向測試及 227 項完整離線回歸，標記為 `viya-cron-batch-runner-v0.1.0`。六題本機驗收使用 HTTP 與寫入替身。 [同步六題批次驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-同步六題批次交付) · [PR #38](https://github.com/dawning-data-app/ollama-windows-poc/pull/38)

PR #40 已將唯讀 CAS MCP Server 套件化並合併至 `main`。服務設定與依賴組裝可獨立驗證。操作者沿用原 CLI，呼叫端沿用 `create_server()` 匯入、具名搜尋與固定表全讀。合併提交 `a540f9b` 通過鎖檔檢查、28 項 MCP 定向測試與 231 項完整離線回歸，標記為 `viya-cron-cas-mcp-server-v0.1.0`。 [唯讀 CAS MCP 套件化驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-唯讀-cas-mcp-server-套件化) · [PR #40](https://github.com/dawning-data-app/ollama-windows-poc/pull/40)

PR #41 已將六題 Viya Job 的合法結果接到 CAS 批次發布流程並合併至 `main`。本機替身驗收確認獨立 session 能讀回整批，也確認第 5 筆寫入失敗時下游查無部分結果。合併提交 `ce4a41f` 通過鎖檔檢查與 238 項完整離線回歸，標記為 `viya-cron-job-cas-publish-v0.1.0`。實機驗收待 CAS 管理者指定核准的 caslib 與專用表名。 [Viya Job 批次發布驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-viya-job-批次結果發布至-cas) · [PR #41](https://github.com/dawning-data-app/ollama-windows-poc/pull/41)

PR #43 已將 Q2–Q6 的 CAS 月表作答合併至 `main`。MCP 在單一設定資料館提供具名全表讀取及存在性查詢，作答端依題意選月表和租用欄位。合併提交 `c16d73d` 通過鎖檔檢查、31 項 MCP 定向測試及 244 項完整離線回歸，標記為 `viya-cron-q2-q6-mcp-answer-v0.2.0`。當時 Q1 仍依賴已移除的搜尋工具。PR #45 後續恢復 Q1 HTTP 作答。 [Q2–Q6 月表驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q2q6-cas-月表具名唯讀) · [PR #43](https://github.com/dawning-data-app/ollama-windows-poc/pull/43)

PR #42 已將具名唯讀 CAS MCP 成功回應移除 `caslib` 的變更合併至 `main`。全表讀取和存在性查詢依表名核對回應，Server 使用啟動設定的資料館。合併提交 `80a7393` 通過鎖檔檢查及 245 項完整離線回歸，標記為 `viya-cron-cas-mcp-omit-caslib-v0.1.0`。 [回應契約驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-具名唯讀-cas-mcp-省略-caslib) · [PR #42](https://github.com/dawning-data-app/ollama-windows-poc/pull/42)

PR #44 已將 OpenCode 結構化作答合併至 `main`。Server 載入具名 Agent Markdown，Python Client 送出 JSON Schema 並驗證 `state` 與 `answer`，Q1 對外沿用既有 HTTP 契約。合併提交 `cd106d0` 通過鎖檔檢查及 247 項完整離線回歸，標記為 `viya-cron-opencode-agent-v0.4.0`。本機 OpenCode 與 Ollama 重跑五組合成 inline 案例均通過。File part 仍為規劃範例。 [結構化作答驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-opencode-結構化作答) · [PR #44](https://github.com/dawning-data-app/ollama-windows-poc/pull/44)

PR #45 已將 Q1 的非同步 HTTP 作答接到具名唯讀 MCP 並合併至 `main`。服務只傳表名讀取一次，由 `Q1Handler` 判定並保留表名與原始列 ID。合併提交 `42bd020` 通過鎖檔檢查及 237 項完整離線回歸，標記為 `viya-cron-q1-mcp-answer-v0.2.0`。Q1 單題的真實 CAS 往返由 PR #46 在 Mac 補驗。 [Q1 具名讀表驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1-具名唯讀-mcp-作答) · [PR #45](https://github.com/dawning-data-app/ollama-windows-poc/pull/45)

PR #48 已將 Q1 與 Viya Cron 的三態作答契約合併至 `main`。Q1 查表或來源驗證失敗時在產文前回 HTTP 500。Cron 收到 HTTP 200 `Failed` 時記錄單題錯誤並略過該 CAS 列。合併提交 `ec43853` 通過鎖檔檢查及 241 項完整離線回歸，標記為 `viya-cron-answer-contract-v0.1.0`。 [三態作答契約驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1-與批次三態作答契約) · [PR #48](https://github.com/dawning-data-app/ollama-windows-poc/pull/48)

PR #46 已將 Q1 中文 CAS 月表的欄位相容性與 Windows 實機驗收入口合併至 `main`。Mac 本機以真實 CAS、OpenCode 與 Ollama 驗證單筆 Q1 回 `200 / Q1 / Answered`。合併提交 `4b512df` 通過鎖檔檢查及 242 項離線回歸，標記為 `viya-cron-q1-cas-e2e-v0.1.0`。Windows 實機測試按預期跳過，Windows 與 Viya Job 實機往返仍待驗收。 [Q1 CAS 實機驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1-cas-實機驗收) · [PR #46](https://github.com/dawning-data-app/ollama-windows-poc/pull/46)

PR #47 已將 Q2–Q6 接上 Windows LLM 的 `POST /v1/answers`。非同步 MCP 只傳表名，保留內部表列證據，舊同步 MCP 探針已移除。Server 與直接 CAS 介面仍使用 `caslib` 定位資料館。合併提交 `5ca0c5c` 通過鎖檔檢查，完整回歸 240 項通過、1 項 Windows 實機測試跳過，標記為 `viya-cron-q2-q6-http-answer-v0.1.0`。MacBook 實機往返及 Q3 耗時由 PR #50 補驗。Windows 與 Viya Job 主機的實機往返仍待驗收。 [Q2–Q6 HTTP 驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q2q6-非同步-http-作答) · [PR #47](https://github.com/dawning-data-app/ollama-windows-poc/pull/47)

PR #49 已將 CAS MCP 讀表標準化合併至 `main`。Gateway 保留同次 Fetch 的區塊及欄位證據，MCP 依 Policy 驗證 JSON，並沿用工具與回應欄位。合併提交 `7fae412` 通過鎖檔檢查，離線回歸 250 項通過、1 項 Windows 實機測試跳過，標記為 `viya-cron-cas-mcp-normalization-v0.1.0`。`TAIPEI_ARENA_202601_V2` 的 YYYYMMDD 覆寫待核對原始 CAS 欄位證據及實機往返。 [CAS MCP 標準化驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-mcp-通用資料標準化) · [PR #49](https://github.com/dawning-data-app/ollama-windows-poc/pull/49)

PR #50 已將 MacBook 六題 CAS 實機基準記錄合併至 `main`。實測版本 `0e5dda0` 的 Q1、Q2、Q4、Q5 均收到 HTTP 200，Q3、Q6 超過 Viya Client 的 30 秒時限，Q3 單題重跑也重現逾時。兩輪 CAS 與 OpenCode session 均確認清理。合併提交 `7716704` 標記為 `viya-cron-q1-q6-mac-cas-e2e-v0.1.0`。 [MacBook 六題實機基準](VALIDATION-SUMMARY.md#sas-viya-cron-q1q6-macbook-cas-實機基準) · [PR #50](https://github.com/dawning-data-app/ollama-windows-poc/pull/50)

PR #51 已將 Q1–Q6 的 CAS MCP 逐表唯讀驗收工具合併至 `main`。工具先查 12 張候選表是否存在，再各讀一次確認存在的表，輸出去敏的欄位、筆數、日期型別及異常摘要。合併提交 `5b78d74` 通過鎖檔檢查，離線回歸 254 項通過、2 項實機測試按設定跳過。工具版本標記為 `viya-cron-cas-mcp-table-verification-v0.1.0`。正式環境的 12 表結果仍待驗收。 [逐表唯讀驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-cas-mcp-逐表唯讀驗收) · [PR #51](https://github.com/dawning-data-app/ollama-windows-poc/pull/51)

PR #52 已合併至 `main` 並關閉，記錄 `e4a162d` 在上游 CAS 日期修正後的 macOS 本機驗收。Q1 的 SAS 日數經 MCP 正確回傳 ISO 日期字串。正式 30 秒驗收 4／6，Q2、Q3 逾時，60 秒本機診斷停在 CAS session 清理查核。合併提交為 `ab76e3e`，驗收紀錄標記為 `viya-cron-cas-date-e2e-v0.1.0`。 [日期修正後驗收摘要](VALIDATION-SUMMARY.md#sas-viya-cron-q1q6-cas-日期修正後驗收) · [PR #52](https://github.com/dawning-data-app/ollama-windows-poc/pull/52) · [驗收紀錄 tag](https://github.com/dawning-data-app/ollama-windows-poc/tree/viya-cron-cas-date-e2e-v0.1.0)
