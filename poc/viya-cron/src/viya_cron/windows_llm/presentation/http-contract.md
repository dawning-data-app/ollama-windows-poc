# Windows LLM HTTP 契約

Viya Cron 每次以同步 `POST /v1/answers` 送出 `Q1` 至 `Q6` 的其中一題。Windows LLM 非同步完成查表、判定與產文，在同一次 HTTP 回應回傳原題號、繁體中文結論及作答狀態。

```http
POST /v1/answers
Authorization: Bearer <token>
Content-Type: application/json

{"question_id":"Q1"}
```

成功回 HTTP `200`，三個欄位均為必填。以下使用合成資料示意。

```json
{"question_id":"Q1","conclusion":"合成廠商承租場地舉辦演唱會，租期為 2026-01-01 至 2026-01-02。","answer_state":"Answered"}
```

`question_id` 與請求完全相同，`conclusion` 是非空白字串。`answer_state` 直接取自該題判定。
`Answered` 代表已有足夠證據完成該題判定，`NoMatch` 代表完成可信查詢且確認無符合紀錄，
`Indeterminate` 代表目前的證據不足以判定。OpenCode 依結構化判定產生繁中結論。

| HTTP 狀態 | 回應 `detail` | 條件 |
| --- | --- | --- |
| `401` | `unauthorized` | 缺少或無效的 Bearer token。驗證先於 JSON 解析，回應附 `WWW-Authenticate: Bearer`。 |
| `422` | `invalid_request` | JSON 無效、題號缺漏、題號型別錯誤、題號未註冊或包含額外欄位。 |
| `500` | `internal_error` | Q1 查表或來源驗證失敗、無法確認 Q1 的來源資料是否相關、回傳題號不符、OpenCode 產文或清理失敗，或結論無效。 |

`http_api.bootstrap.bootstrap_app(opencode_client_config=..., mcp_client_config=...)` 在呼叫時從 `VIYA_WINDOWS_LLM_API_TOKEN` 讀取入站 token，並連同兩份設定傳給 `create_app`。底層 `create_app(api_token=..., opencode_client_config=..., mcp_client_config=...)` 使用顯式參數，token 缺值或空白時拒絕建立 app。MCP 出站認證使用 `mcp_client_config.token`。

路由驗證請求格式後，等待 `QuestionProcessor.run(question_id)`，並從 `QuestionAnswer` 取得判定結果與結論。正式的 `get_question_processor` 註冊 Q1–Q6。未註冊題號回 `422`，MCP 與 OpenCode 呼叫次數均為零。

Q1 開始作答後才開啟 MCP session，呼叫 `read_cas_table` 時只傳固定表名 `TAIPEI_ARENA_202601_V2`。
MCP Server 依自己的設定選擇資料館。HTTP 作答端核對回應表名，內部來源包含 `table_name`。
Q1 接受 CAS 月表的五個中文欄位，將租期轉成 `YYYY-MM-DD`，並按當次讀取列序產生 `2026-01:列序`。
六欄資料沿用原有的 `row_id`。入站認證或請求驗證失敗時，MCP 與 OpenCode 的呼叫次數均為零。
Q1 查表逾時、表名或回應結構不符、缺少必要來源欄位等失敗會在呼叫 OpenCode 前回 HTTP `500`。
有相關資料而證據不足時回 `Indeterminate`，例如有多筆符合紀錄。

Q2–Q5 逐月確認必要表存在，再全讀及驗證各表。Q6 查 1–11 月存在性，只有確認 11 月
表存在才再確認並讀取該表。工具請求只包含 `table_name`，月表列證據保留已核對的表名與
當次讀取列序。資料來源缺失、查詢失敗、資料無效或覆蓋不足時，Agent 正常產文則回
HTTP `200` 與 `Indeterminate`，由結論說明原因。

Viya Cron 會為 HTTP 錯誤及契約外的 HTTP `200` `Failed` 記錄單題錯誤，略過該題的 CAS 結果列。

本機往返測試使用正式路由、loopback 具名 MCP Server、合成 CAS 資料與 OpenCode 替身。本機 OpenCode 的產文另行驗收。

從 `poc/viya-cron/` 執行：

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p 'test_windows_llm_http_api.py' -v
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p 'test_viya_job_windows_llm_client.py' -v
```
