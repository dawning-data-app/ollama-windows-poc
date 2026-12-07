# Windows LLM HTTP 契約

Viya Cron 每次以同步 `POST /v1/answers` 送出 `Q1`。Windows LLM 非同步完成查表、判定與產文，在同一次 HTTP 回應回傳原題號、繁體中文結論及作答狀態。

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

`answer_state` 直接取自 Q1 判定。`Answered` 代表一筆符合的租用紀錄，`NoMatch` 代表資料足以判定且無符合紀錄，`Indeterminate` 代表查詢失敗、資料不足或多筆符合。三種狀態都由 OpenCode 依判定產生結論。

| HTTP 狀態 | 回應 `detail` | 條件 |
| --- | --- | --- |
| `401` | `unauthorized` | 缺少或無效的 Bearer token。驗證先於 JSON 解析，回應附 `WWW-Authenticate: Bearer`。 |
| `422` | `invalid_request` | JSON 無效、題號缺漏、題號型別錯誤、題號未註冊或包含額外欄位。 |
| `500` | `internal_error` | 作答執行失敗、回傳題號不符、OpenCode 產文或清理失敗，或結論缺漏、非字串或全空白。 |

`http_api.bootstrap.bootstrap_app(opencode_client_config=..., mcp_client_config=...)` 在呼叫時從 `VIYA_WINDOWS_LLM_API_TOKEN` 讀取入站 token，並連同兩份設定傳給 `create_app`。底層 `create_app(api_token=..., opencode_client_config=..., mcp_client_config=...)` 使用顯式參數，token 缺值或空白時拒絕建立 app。MCP 出站認證使用 `mcp_client_config.token`。

路由驗證請求格式後，等待 `QuestionProcessor.run(question_id)`，並從 `QuestionAnswer` 取得判定結果與結論。正式的 `get_question_processor` 只註冊 Q1。未註冊題號回 `422`，MCP 與 OpenCode 呼叫次數均為零。

Q1 開始作答後才開啟 MCP session，呼叫 `read_cas_table` 時只傳固定表名 `TAIPEI_ARENA_202601_V2`。
MCP Server 依自己的設定選擇資料館。Windows LLM 核對回應表名，並以 `mcp_client_config.caslib`
保存內部來源。兩端應設定相同的資料館。省略此欄位時 app 仍可啟動，Q1 在開啟 MCP session 前回
`Indeterminate / query_failed`，再依既有流程產生結論。入站認證或請求驗證失敗時，
MCP 與 OpenCode 的呼叫次數均為零。

本機往返測試使用正式路由、loopback 具名 MCP Server、合成 CAS 資料與 OpenCode 替身。本機 OpenCode 的產文另行驗收。

從 `poc/viya-cron/` 執行：

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p 'test_windows_llm_http_api.py' -v
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p 'test_viya_job_windows_llm_client.py' -v
```
