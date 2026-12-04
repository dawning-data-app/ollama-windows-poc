# Windows LLM HTTP 契約

cron 每次以同步 `POST /v1/answers` 送出一題，取得原題號和繁體中文自然語言結論。首期題號為 `Q1`。

```http
POST /v1/answers
Authorization: Bearer <token>
Content-Type: application/json

{"question_id":"Q1"}
```

成功回 HTTP `200`。以下使用測試替身的結論。

```json
{"question_id":"Q1","conclusion":"這是一則用於驗證往返的繁體中文結論。"}
```

| HTTP 狀態 | 回應 `detail` | 條件 |
| --- | --- | --- |
| `401` | `unauthorized` | 缺少或無效的 Bearer token。驗證先於 JSON 解析，回應附 `WWW-Authenticate: Bearer`。 |
| `422` | `invalid_request` | JSON 無效、題號無效、缺欄或包含額外欄位。 |
| `500` | `internal_error` | processor 尚未接線、執行失敗、回傳題號不符或結論無效。 |

`http_api.bootstrap.bootstrap_app(opencode_client_config=..., mcp_client_config=...)` 在呼叫時從 `VIYA_WINDOWS_LLM_API_TOKEN` 讀取入站 token，並連同兩份設定傳給 `create_app`。底層 `create_app(api_token=..., opencode_client_config=..., mcp_client_config=...)` 使用顯式參數，token 缺值或空白時拒絕建立 app。MCP 出站認證使用 `mcp_client_config.token`。

路由透過 `Depends(get_question_processor)` 取得 processor，每次有效請求呼叫一次 `run(question_id)`。`QuestionConclusion` 只有 `question_id` 和 `conclusion`。

首期以 `app.dependency_overrides` 注入測試替身，驗收範圍是本機 HTTP 契約與 Uvicorn loopback。真實 processor、跨主機 HTTPS 與 Viya 接線留待後續。

從 `poc/viya-cron/` 執行：

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p 'test_windows_llm_http_api.py' -v
```
