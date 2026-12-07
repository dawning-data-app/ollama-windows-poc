# SAS Viya Cron POC

這個 baseline 建立獨立的 uv 專案，供後續實作 SAS Viya 定時查詢、答案核對與結果回寫。流程與範例分別記錄在 [Viya Cron 設計稿](../../docs/diagrams/arena-viya-cron-flow.html) 與 [HTTPS 往返範例](https-contract.md)。

## 建立與驗證 uv 環境

安裝 uv 後，從 `poc/viya-cron/` 執行下列指令。最後一個指令應輸出 `Python 3.12.12`。

```sh
uv lock --check
uv sync --locked
uv run --locked python --version
```

## 後續程式目錄

以下目錄供 `python-implementation` 使用。`viya_job/` 提供固定題庫、Windows LLM HTTP Client、同步批次入口與結果 Writer。排程入口留待後續接線，測試放在 `tests/`。

```text
src/viya_cron/
├── cas_table_e2e.py
├── integration/
│   ├── connection/
│   │   ├── factory.py
│   │   └── protocols.py
│   ├── config/
│   │   ├── loader.py
│   │   ├── validator.py
│   │   └── models.py
│   └── table/
│       ├── gateway.py
│       └── protocols.py
├── viya_job/
│   ├── batch_runner.py
│   ├── config.py
│   ├── question_prompts.py
│   ├── windows_llm_client.py
│   └── writer.py
└── windows_llm/
    └── .gitkeep
```

| 路徑 | 責任 |
| --- | --- |
| `src/viya_cron/cas_table_e2e.py` | 手動驗證 CAS 登入、暫存表讀寫及清理。 |
| `src/viya_cron/integration/connection/` | 共用 CAS session 的建立與關閉。 |
| `src/viya_cron/integration/config/` | 設定載入、驗證與資料模型。 |
| `src/viya_cron/integration/table/` | CAS 表格存取。 |
| `src/viya_cron/viya_job/` | 提供固定業務問題、呼叫 Windows LLM API，並將已核對的結果寫入 CAS session 暫存表及讀回比對。 |
| `src/viya_cron/windows_llm/` | Windows LLM HTTPS 端點的獨立入口，查詢核准來源並回傳結構化答案。僅透過 MCP 查詢時，入口不載入 SWAT。 |

表格 Gateway 使用鎖定的 pandas 3.1.1 與 SWAT 1.17.2。`Gateway` 明確繼承 `Reader` 與 `Writer`，並接收呼叫端已開啟的 CAS session。接入 Viya Job 前，以隔離的 session 表驗證指定部署的表格權限、讀寫與清理。連線與清理的既有證據見 [E011 session 驗證紀錄](../../experiments/E011/README.md)。

## Windows LLM cron HTTP 契約

Viya Cron 透過同步 `POST /v1/answers` 呼叫 Q1，取得原題號、繁中結論與 `answer_state`。以下各節記錄 HTTP 接線的分階段工作契約。 [HTTP 契約及驗收命令](src/viya_cron/windows_llm/presentation/http-contract.md)

| 欄位 | `python-implementation` topic 邊界 |
| --- | --- |
| `In-Scope` | FastAPI 路由、Bearer 認證、`QuestionProcessor` 和 `QuestionConclusion`、依賴覆寫測試、Uvicorn loopback 與本機審查圖件。 |
| `Out-Of-Scope` | 真實 processor、OpenCode／MCP／CAS 接線、MCP 搬遷、資源 session 生命週期、六題專用答案 schema、Viya 排程與回寫、跨主機 HTTPS。 |
| `ReadOnly` | 既有作答管線、題目 handlers、MCP Server 與其測試、CAS 整合層、`viya_job/`、歷史 `https-contract.md`。 |
| `Written` | `src/viya_cron/windows_llm/presentation/http_api.py`、同目錄的 `http-contract.md`、`tests/test_windows_llm_http_api.py`。 |
| `Deleted` | 無。 |
| `Modify` | `README.md`、`pyproject.toml`、`uv.lock`。 |
| `Goal` | 使用替身驗證 Q1 只分派一次，且在同一次 HTTP 回應取得原題號及繁中結論。 |
| `Non-Goal` | 實際產生業務答案、通用問答、批次與非同步作業。 |
| `TestCase` | 精確回應欄位、繁中原文往返、成功一次及拒絕零次分派、認證順序、缺 token、未接線與錯誤遮蔽、Uvicorn loopback、完整離線回歸。 |

### HTTP API 依賴的 `python-implementation` 工作契約

呼叫端將 `OpenCodeClientConfig` 與 `MCPClientConfig` 傳入下節的 `bootstrap_app`，供 HTTP API 連線至既有的 OpenCode 與 MCP 服務。
FastAPI lifespan 持有 OpenCode 的 `httpx.AsyncClient`，同一 app 的請求共用連線池。
MCP provider 每次請求各自開啟並
釋放 transport 和 session。Q1 路由沿用原 processor stub。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | HTTP API 套件化、四個 FastAPI provider、Config VO、OpenCode app 連線池、MCP 請求 session、離線測試及本機審查圖件。 |
| `Out-Of-Scope` | 正式 Q1 processor 接線、設定載入器、實機服務驗收、部署及發布。 |
| `ReadOnly` | HTTP 契約文件、MCP 探針與 Server、OpenCode Client 與 Agent、作答管線、既有設定檔、`pyproject.toml`、`uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/presentation/http_api/` 的套件入口與 `dependencies/` 內的套件入口、`config.py` 和 `providers.py`。 |
| `Deleted` | 原 `src/viya_cron/windows_llm/presentation/http_api.py`。 |
| `Modify` | `README.md`、`tests/test_windows_llm_http_api.py`。 |
| `Goal` | 呼叫端可透過 `Depends` 取得共用 HTTP client、請求專用 MCP session、OpenCode client 或 `Agent`。 |
| `Non-Goal` | 從 `POST /v1/answers` 執行真實 Q1 作答，或改動既有作答與查表契約。 |
| `TestCase` | 驗證 lifespan、四個 provider 的注入與覆寫、URL 與憑證分流、資源清理、Q1 HTTP 契約及完整離線回歸。 |

### HTTP API 組裝的 `python-implementation` 工作契約

呼叫端備妥兩份設定，`bootstrap_app` 在呼叫時讀取
`VIYA_WINDOWS_LLM_API_TOKEN`，再交由 `create_app` 驗證三個必填參數。

```python
from viya_cron.windows_llm.presentation.http_api.bootstrap import bootstrap_app

app = bootstrap_app(
    opencode_client_config=opencode_client_config,
    mcp_client_config=mcp_client_config,
)
```

需要直接提供入站 token 時，可呼叫
`create_app(api_token=..., opencode_client_config=..., mcp_client_config=...)`。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 組裝入口、三個必填 factory 參數、本地設定驗證、既有 providers、離線測試與本機審查圖件。 |
| `Out-Of-Scope` | 設定載入器、Uvicorn 啟動程式、外部服務啟動探測、正式 Q1／CAS 接線、部署與發布。 |
| `ReadOnly` | 依賴套件匯出、`providers.py`、OpenCode Agent、MCP Server、Q1／CAS 作答程式、`pyproject.toml`、`uv.lock` 與歷史驗收紀錄。 |
| `Written` | `src/viya_cron/windows_llm/presentation/http_api/bootstrap.py`。 |
| `Deleted` | 無。 |
| `Modify` | HTTP API 套件入口、`dependencies/config.py`、`opencode_agent/client.py`、HTTP 契約、`README.md` 與 `tests/test_windows_llm_http_api.py`。 |
| `Goal` | 呼叫端提供兩份有效設定，組裝入口取得入站 token，FastAPI providers 可直接取得設定。 |
| `Non-Goal` | 實機服務可達性驗收、Q1 作答或 HTTP 回應契約變更。 |
| `TestCase` | 環境讀取時機、必填與設定驗證、入站與出站憑證分流、覆寫、資源清理及 HTTP 離線回歸。 |

### Viya 呼叫端的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 同步 HTTP Client、獨立 Config、注入 HTTPX Client、解析作答狀態、Q1 本機往返與實際請求 Headers 驗證。 |
| `Out-Of-Scope` | FastAPI 回應欄位接線、跨主機 HTTPS、部署端 Header allowlist、真實 Q1 processor、CAS 回寫與 SAS Viya 排程。 |
| `ReadOnly` | Windows FastAPI 與 HTTP 契約、固定題庫、Writer、CAS 整合、`pyproject.toml`、`uv.lock`。 |
| `Written` | `src/viya_cron/viya_job/config.py`、`src/viya_cron/viya_job/windows_llm_client.py`、`tests/test_viya_job_windows_llm_client.py`。 |
| `Deleted` | 無。 |
| `Modify` | `README.md`，補上本機設定、呼叫範例及驗收命令。 |
| `Goal` | 本機送出一次 Q1 請求，取得原題號、繁中結論與作答狀態。 |
| `Non-Goal` | 批次問答、背景作答、通用 HTTP Client。 |
| `TestCase` | Loopback 成功與實際 Headers、401 零分派、422、500、作答狀態解析、傳輸與回應錯誤、Config 驗證、離線回歸。 |

呼叫端先建立並管理同步 `httpx.Client`，再將它與 Config 傳入
`WindowsLLMClient`。以下範例使用本機 FastAPI 的位址與對應的入站 token。

```python
from os import environ

import httpx

from viya_cron.viya_job.config import WindowsLLMClientConfig
from viya_cron.viya_job.windows_llm_client import WindowsLLMClient

config = WindowsLLMClientConfig(
    base_url=environ["VIYA_WINDOWS_LLM_API_URL"],  # 如 http://127.0.0.1:8765
    token=environ["VIYA_WINDOWS_LLM_API_TOKEN"],
)
with httpx.Client(trust_env=False) as http_client:
    answer = WindowsLLMClient(config, http_client=http_client).answer("Q1")
```

每次 `answer` 使用設定的逾時，送出含單一 `question_id` 的同步
`POST /v1/answers`。應用層 Headers 為 Bearer `Authorization` 和 JSON
`Content-Type`。以本機 FastAPI 驗收這兩個 Headers，部署端
allowlist 留待部署驗證。HTTP 錯誤透過 `WindowsLLMClientError.status_code`
提供原狀態碼。由呼叫端管理注入的 transport、代理和連線生命週期。

`WindowsLLMAnswer.answer_state` 為必填的 Viya 端 `AnswerState`。
成功回應需包含 `answer_state`，值為 `Answered`、`NoMatch`、
`Indeterminate` 或 `Failed`。欄位缺漏、為 `null` 或不在此清單時，
Client 會回報 `WindowsLLMClientError`。Windows LLM 的 Q1 成功回應使用
`Answered`、`NoMatch`、`Indeterminate`。

在 `poc/viya-cron/` 執行以下命令。測試透過 Uvicorn 啟動正式 FastAPI 路由及具名 MCP Server，
使用合成 CAS 資料與 OpenCode 替身，並從 Viya Client 核對實際回傳的三欄。

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

## Viya Job 同步六題批次

| 欄位 | `python-implementation` topic 邊界 |
| --- | --- |
| `In-Scope` | `run_batch` 入口、批次協調、單題處理、繁中狀態映射、批次寫入協定、六題摘要與本機替身驗收。 |
| `Out-Of-Scope` | Windows API 六題接線、新 CAS Gateway、正式建表與 promote、跨 session 讀回、排程部署。 |
| `ReadOnly` | 既有題庫、Windows LLM Client 與設定、CAS Writer 與 Gateway、Windows 路由及 HTTP 契約、`pyproject.toml`、`uv.lock`。 |
| `Written` | `src/viya_cron/viya_job/batch_runner.py`、`tests/test_viya_job_batch_runner.py`。 |
| `Deleted` | 無。 |
| `Modify` | `README.md` 的工作契約、本機用法及驗收命令。 |
| `Goal` | 一次執行可核對 Q1–Q6 各題的結果，以及哪些資料已獲寫入替身確認。 |
| `Non-Goal` | 平行或背景作答、重試、去重、重跑及通用排程框架。 |
| `TestCase` | 六題全合法、部分題目失敗、零筆合法結果、寫入遭拒及完整離線回歸。 |

`run_batch(client, writer)` 由呼叫端提供同步 Client 與符合 `BatchWriter` 協定的寫入端。
`BatchRunner` 逐題協調，`QuestionRunner` 沿用 `WindowsLLMClient` 呼叫及驗證，並透過
`AnswerStateMapper` 轉換狀態。API 的合法 `Failed` 會產生「作答失敗」結果列。HTTP 或回應驗證
失敗的題目會留下錯誤摘要，後續題照常處理。

六題處理完後，合法列共用交付前取得的 UTC 時間。寫入一次成功返回時摘要為 `accepted`，
所有合法題皆已確認交付。寫入端以 `BatchWriteError` 回報交付未獲確認，摘要為 `failed`。
零筆合法列時摘要為 `skipped`。三種摘要均保留六題紀錄。

從 `poc/viya-cron/` 以 `PYTHONPATH=src uv run --offline --locked python` 執行下列範例。
HTTP 替身提供六個合法回應，記錄式寫入替身保留收到的批次。

```python
import json

import httpx

from viya_cron.viya_job.batch_runner import ResultRow, run_batch
from viya_cron.viya_job.config import WindowsLLMClientConfig
from viya_cron.viya_job.windows_llm_client import WindowsLLMClient


def answer(request: httpx.Request) -> httpx.Response:
    question_id = json.loads(request.content)["question_id"]
    return httpx.Response(200, json={
        "question_id": question_id,
        "conclusion": f"{question_id} 的本機驗收結論。",
        "answer_state": "Answered",
    })


class RecordingWriter:
    def __init__(self) -> None:
        self.batches: list[tuple[ResultRow, ...]] = []

    def write_batch(self, rows: tuple[ResultRow, ...]) -> None:
        self.batches.append(rows)


config = WindowsLLMClientConfig("https://windows.example.test", "synthetic-token")
writer = RecordingWriter()
with httpx.Client(transport=httpx.MockTransport(answer), trust_env=False) as http_client:
    summary = run_batch(WindowsLLMClient(config, http_client=http_client), writer)

print(summary.delivery_status, [question.question_id for question in summary.questions])
print("批次數", len(writer.batches), "結果列數", len(writer.batches[0]))
```

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -p test_viya_job_batch_runner.py -v
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

## Windows LLM 單張 CAS 表查詢

由呼叫端開啟 CAS session。下列函式使用該 session，從指定表的 `event` 欄搜尋字面關鍵字。即使查無命中，結果仍包含該次查詢的 caslib 與表名。讀表或搜尋失敗時，既有例外會直接傳回呼叫端。

```python
from swat import CAS

from viya_cron.integration.table.gateway import Gateway
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import CASTableProbe, CASTableProbeResult, TableProbe


def find_events(session: CAS, *, caslib: str, table_name: str, keyword: str) -> CASTableProbeResult:
    probe: TableProbe = CASTableProbe(
        Adapter(Gateway(session)), Searcher(columns=("event",))
    )
    return probe.probe(caslib=caslib, table_name=table_name, keyword=keyword)
```

| 欄位 | `python-implementation` topic 邊界 |
| --- | --- |
| `In-Scope` | 單張 CAS 表唯讀查詢、`TableProbe` Protocol、`CASTableProbe` 顯式繼承、來源與命中列封裝、例外傳遞、離線驗證及本機審查圖件。 |
| `Out-Of-Scope` | CAS 寫入、HTTP／MCP 接線、實際業務表驗收及部署。 |
| `ReadOnly` | `Adapter`、`Searcher`、CAS 表格存取與 session 管理、HTTPS 契約、設定、依賴及鎖檔。 |
| `Written` | `src/viya_cron/windows_llm/table_probe.py`。本機審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | `tests/test_windows_llm.py` 及本頁的單張 CAS 表查詢專節。 |
| `Goal` | Windows LLM 的 Python 呼叫端能取得同次查詢的 CAS 表來源與完整命中列。 |
| `Non-Goal` | 多表查詢及業務答案生成。 |
| `TestCase` | 顯式繼承、單次讀取、連續查詢的來源配對、完整命中列、零筆命中、例外原樣傳遞及完整離線回歸。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

## Windows LLM 的 Q1 作答

呼叫端提供一張已核准的表。Q1 從 `event` 欄找候選資料，再核對完整活動名稱 `2026Energy演唱會`。租期只要涵蓋 2026 年 1 月任一天即符合，回傳原始起訖日與同次查詢的來源。合成表使用 `event`、`vendor`、`event_type`、`rental_start`、`rental_end`、`row_id`，日期為 `YYYY-MM-DD`，列 ID 為表內唯一且穩定的非空字串。

```python
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.answer_pipeline import AnswerPipeline
from viya_cron.windows_llm.questions.q1.handler import Q1Handler
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import CASTableProbe

# reader 由呼叫端提供，可使用合成 Reader 離線驗收。
probe = CASTableProbe(Adapter(reader), Searcher(columns=("event",)))
pipeline = AnswerPipeline(Q1Handler(probe, caslib=caslib, table_name=table_name))
result = pipeline.run("Q1")
```

| 狀態 | 結果 |
| --- | --- |
| `Answered` | 廠商、活動類型、租用起訖日，以及 caslib、表名與列 ID。 |
| `NoMatch` | 查無符合的紀錄，回傳 caslib 與表名。 |
| `Indeterminate` | 查詢失敗、來源資料不足或多筆符合，附原因。查詢已回傳時附 caslib 與表名。 |
| `Failed` | 無效題號或題號尚未實作，保留原始題號並附原因。查表次數為零。 |

| 欄位 | `python-implementation` topic 邊界 |
| --- | --- |
| `In-Scope` | 題號分派、Q1 固定單表唯讀查詢、活動與月份核對、答案與來源組裝、離線驗收及本機審查圖件。 |
| `Out-Of-Scope` | Q2–Q6 作答、動態選表、模型生成、HTTPS／MCP 接線、排程、實機 CAS 驗收、結果回寫及部署。 |
| `ReadOnly` | 固定題庫、`TableProbe`、`Adapter`、`Searcher`、CAS 存取及 session 管理、HTTPS 契約、設定、依賴與鎖檔。 |
| `Written` | `src/viya_cron/windows_llm/answer_pipeline.py`、`src/viya_cron/windows_llm/questions/q1/handler.py`、`tests/test_answer_pipeline.py`。審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | 本頁的 Q1 作答專節。 |
| `Goal` | 由 `run("Q1")` 取得可追溯的答案，或取得可區分的查詢結果與原因。 |
| `Non-Goal` | 通用問答框架、遠端服務、正式業務表接線及資料遷移。 |
| `TestCase` | 用合成 Reader 和既有 `CASTableProbe` 驗證四種結果、表與列來源、月份邊界、失敗時的查表次數與完整離線回歸。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

### Q1 透過本機唯讀 MCP 作答

啟動[唯讀 MCP 服務](#windows-唯讀-cas-mcp-server)時，指定與 Python 呼叫端相同的
核准表，以 `--search-column event` 搜尋。`MCPTableProbe` 會傳出設定的 `table_name`，
並核對回應的 `caslib` 和 `table_name`。服務回傳同次查詢的來源、欄名及候選列。
請配對更新 MCP Server 與同步 Probe，再使用現有同步入口取得 Q1 結果。

```python
import os

from viya_cron.windows_llm.answer_pipeline import AnswerPipeline
from viya_cron.windows_llm.mcp_table_probe import MCPTableProbe
from viya_cron.windows_llm.questions.q1.handler import Q1Handler

probe = MCPTableProbe(
    url="http://127.0.0.1:8766/mcp",
    token=os.environ["VIYA_CAS_MCP_TOKEN"],
    caslib=caslib,
    table_name=table_name,
)
pipeline = AnswerPipeline(Q1Handler(probe, caslib=caslib, table_name=table_name))
result = pipeline.run("Q1")
```

在異步呼叫端可使用 `await asyncio.to_thread(pipeline.run, "Q1")`。
服務的零筆回應用 `columns` 證明必要欄位。若回應缺少欄位證據，既有作答流程保留
表來源並回 `Indeterminate / invalid_source_data`。查詢、傳輸或回應契約失敗回
`Indeterminate / query_failed`。合成表的成功案例使用原有 `YYYY-MM-DD` 字串
和穩定的非空字串 `row_id`。

#### Q1 MCP 接線的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | MCP 探針、固定表與列驗證、Python 組裝範例和本機傳輸驗收。 |
| `Out-Of-Scope` | OpenCode、Cron、Q2–Q6 作答、結果回寫、正式 Windows／CAS 驗收及部署。 |
| `ReadOnly` | `AnswerPipeline`、`Q1Handler`、`TableProbe`、直接探針、MCP server、設定、`pyproject.toml` 及 `uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/mcp_table_probe.py`、`tests/test_mcp_answer_pipeline.py`。 |
| `Deleted` | 無。 |
| `Modify` | 本頁的 Q1 作答專節。 |
| `Goal` | `run("Q1")` 實際經 MCP 回傳既有作答結果與可核對來源。 |
| `Non-Goal` | 通用問答框架及正式欄位、日期、列 ID 映射。 |
| `TestCase` | 驗證實際 loopback MCP 的答案與來源、月份邊界、完整及不足的零筆、舊版回應、查詢失敗、逾時清理與題號分派，並執行完整離線回歸。 |

## Windows LLM 的 Q2–Q6 作答

Q2–Q6 透過同機唯讀 MCP 讀取同一張核准 CAS 表，每題一次。Handler 依固定題文篩選月份並計算，
結果包含表來源及計算所依據的列 ID。Q1 繼續使用關鍵字搜尋。資料提供者須將表設定為已確認涵蓋
2026 年 1–10 月的 POC 資料集。Q6 成功核對來源後回報這段涵蓋期間，11/14–11/15 的租用紀錄
及可租性皆為未知。

組裝六題時，`probe` 使用上方的 `MCPTableProbe`，`caslib` 與 `table_name` 須對應同一核准表。

```python
from viya_cron.windows_llm.answer_pipeline import AnswerPipeline
from viya_cron.windows_llm.questions.q1.handler import Q1Handler
from viya_cron.windows_llm.questions.q2.handler import Q2Handler
from viya_cron.windows_llm.questions.q3.handler import Q3Handler
from viya_cron.windows_llm.questions.q4.handler import Q4Handler
from viya_cron.windows_llm.questions.q5.handler import Q5Handler
from viya_cron.windows_llm.questions.q6.handler import Q6Handler

source = {"caslib": caslib, "table_name": table_name}
pipeline = AnswerPipeline(
    Q1Handler(probe, **source),
    q2_handler=Q2Handler(probe, **source),
    q3_handler=Q3Handler(probe, **source),
    q4_handler=Q4Handler(probe, **source),
    q5_handler=Q5Handler(probe, **source),
    q6_handler=Q6Handler(probe, **source),
)
result = pipeline.run("Q2")
```

可信來源的租用欄位缺漏或列資料無效時，回 `Indeterminate / invalid_source_data`，附表來源。
傳輸、讀取或表身分核對失敗時，回 `Indeterminate / query_failed`。成功讀取但超出資料範圍
的 Q6 回 `Indeterminate / insufficient_coverage`。Q5 的區間代表已讀資料中無租用紀錄的日期，
可租性仍待確認。

### Q2–Q6 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | Q2–Q6 Handler、Pipeline 分派與來源證據、核准單表完整唯讀查詢、合成本機驗收、組裝說明及本機審查圖件。 |
| `Out-Of-Scope` | 正式 CAS 欄位映射、資料匯入、實機 Windows／CAS 驗收、HTTPS、Writer、排程及部署。 |
| `ReadOnly` | 固定題文、Q1 Handler、關鍵字搜尋契約、CAS 整合層、HTTPS 契約、設定、依賴及鎖檔。 |
| `Written` | `questions/q2/handler.py` 至 `questions/q6/handler.py` 及 `tests/test_question_handlers.py`。 |
| `Deleted` | 無。 |
| `Modify` | Pipeline、讀表介面、MCP 服務與探針、loopback 測試、原因列舉回歸斷言及本頁。 |
| `Goal` | 呼叫端能取得五題的實際答案、查無結果或無法判定的原因，並核對來源。 |
| `Non-Goal` | 通用問答、任意 CAS 查詢、動態選表、多表讀取與通用月份涵蓋偵測。 |
| `TestCase` | 五題參考答案與不同輸入、空表與資料錯誤、兩個工具的本機傳輸、Bearer、參數拒絕、單次讀取、session 清理及 Q1 回歸。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

## Windows LLM 的 OpenCode 繁中作答

使用 OpenCode v1.19.5 的本機 Server API。呼叫端提供 `AnswerPipeline` 的結果與對應的固定題文，
`OpenCodeAgent` 將它們轉成自然的繁體中文，原有的 `AnswerResult` 仍可供呼叫端核對來源。
固定作答規則由 OpenCode 載入 `viya-cron-answer` Agent Markdown。Python Client 傳送題文、題號、
判定狀態、答案與原因，並透過原生 `json_schema` 要求 `state` 和 `answer`。模型使用
`StructuredOutput` 提交結果，其餘工具權限維持拒絕，MCP 在此 Server 維持停用。

### 啟動專用 OpenCode

確認 `opencode --version` 輸出 `1.19.5`，以及本機 Ollama 已載入 `qwen3.5:9b`。
使用專用工作目錄與獨立的 OpenCode 設定目錄啟動。以下指令從 `poc/viya-cron/` 執行。

```sh
viya_opencode_dir=$(mktemp -d)
mkdir -p "$viya_opencode_dir/workspace"
cp config/opencode.agent.example.json "$viya_opencode_dir/workspace/opencode.json"
cp -R config/.opencode "$viya_opencode_dir/workspace/"

(
  cd "$viya_opencode_dir/workspace" || exit 1
  export XDG_CONFIG_HOME="$viya_opencode_dir/config"
  export XDG_DATA_HOME="$viya_opencode_dir/data"
  export XDG_STATE_HOME="$viya_opencode_dir/state"
  export XDG_CACHE_HOME="$viya_opencode_dir/cache"
  export OPENCODE_DISABLE_DEFAULT_PLUGINS=true OPENCODE_DISABLE_MODELS_FETCH=true
  export VIYA_CRON_OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
  opencode serve --hostname 127.0.0.1 --port 4096
)
```

Windows 可在獨立 PowerShell 視窗從 `poc/viya-cron/` 執行：

```powershell
$viyaOpenCodeDir = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$viyaWorkspace = Join-Path $viyaOpenCodeDir 'workspace'
New-Item -ItemType Directory -Path $viyaWorkspace | Out-Null
Copy-Item config/opencode.agent.example.json (Join-Path $viyaWorkspace 'opencode.json')
Copy-Item -Recurse config/.opencode (Join-Path $viyaWorkspace '.opencode')
$env:XDG_CONFIG_HOME = Join-Path $viyaOpenCodeDir 'config'
$env:XDG_DATA_HOME = Join-Path $viyaOpenCodeDir 'data'
$env:XDG_STATE_HOME = Join-Path $viyaOpenCodeDir 'state'
$env:XDG_CACHE_HOME = Join-Path $viyaOpenCodeDir 'cache'
$env:OPENCODE_DISABLE_DEFAULT_PLUGINS = 'true'
$env:OPENCODE_DISABLE_MODELS_FETCH = 'true'
$env:VIYA_CRON_OLLAMA_BASE_URL = 'http://127.0.0.1:11434/v1'
Set-Location $viyaWorkspace
opencode serve --hostname 127.0.0.1 --port 4096
```

專用目錄內的 Agent 路徑為 `.opencode/agents/viya-cron-answer.md`。Python Client 連線至
`http://127.0.0.1:4096`。若調整 Ollama 模型，設定範例與 Python 呼叫須使用同一個
`ollama/<model>`。

### 從 Pipeline 生成繁中回答

從同一 uv 專案用 `PYTHONPATH=src uv run --locked python` 執行下列範例。傳入前節組好的
`AnswerPipeline` 和指定題號。呼叫端建立並關閉 `httpx.AsyncClient`，組裝 `OpenCodeClient` 後注入 Agent。
120 秒是 HTTPX 請求逾時。同步查表由 `asyncio.to_thread()` 執行，Agent 作答在目前的 event loop 等待。

```python
import asyncio
import httpx

from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS
from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import AnswerPipeline, AnswerResult
from viya_cron.windows_llm.opencode_agent import OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient


async def generate_answer(pipeline: AnswerPipeline, question_id: str) -> tuple[AnswerResult, str]:
    question = next(item for item in QUESTION_PROMPTS if item.question_id == question_id)
    result = await asyncio.to_thread(pipeline.run, question.question_id)
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:4096", timeout=120.0, trust_env=False
    ) as http_client:
        client = OpenCodeClient(client=http_client, model="ollama/qwen3.5:9b")
        agent: Agent = OpenCodeAgent(client=client)
        return result, await agent.generate(result, AgentContext(question.text))
```

每次 `OpenCodeClient.answer_once()` 使用新 session。取得有效 session ID 後，若生成逾時或取消，
Client 先嘗試中止再刪除。中止與刪除各限 5 秒。即使等候清理時再次取消，仍等待同一次清理收束。
已開始刪除時沿用該次刪除。成功回答要等刪除確認後才回傳。Agent 將 Client 錯誤轉譯為
`AgentGenerationError`，保留原始原因與清理註記。取消在清理後繼續傳遞。

### 驗證 Q1 結構化作答

啟動專用 Server 與本機 Ollama 後，從 `poc/viya-cron/` 以
`PYTHONPATH=src uv run --locked python` 執行下列合成資料範例。驗證結果包含原有廠商、活動
與日期，並確認專用 Server 的作答 session 已刪除。

```python
import asyncio
import httpx

from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS
from viya_cron.windows_llm.agent import AgentContext
from viya_cron.windows_llm.answer_pipeline import AnswerResult, AnswerStatus, RentalAnswer
from viya_cron.windows_llm.opencode_agent import OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient


async def verify_q1():
    question = next(item for item in QUESTION_PROMPTS if item.question_id == "Q1")
    result = AnswerResult(
        "Q1", AnswerStatus.ANSWERED, RentalAnswer("合成廠商", "演唱會", "2026-01-01", "2026-01-02")
    )
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:4096", timeout=120.0, trust_env=False
    ) as http:
        agent = OpenCodeAgent(client=OpenCodeClient(client=http, model="ollama/qwen3.5:9b"))
        answer = await agent.generate(result, AgentContext(question.text))
        assert all(value in answer for value in ("合成廠商", "演唱會", "2026-01-01", "2026-01-02")), answer
        assert (await http.get("/session")).raise_for_status().json() == []
        print(answer)


asyncio.run(verify_q1())
```

內部 `answered` 必須搭配非空白答案，`no_answer` 必須搭配 `null`。Q1 的對外
`answer_state` 由查詢判定提供，例如 Agent 可成功轉述 `NoMatch`。若 Agent 明確回報
`no_answer` 或回應驗證失敗，Q1 沿用缺少必要結論時的 `500 internal_error`。

### Q1 HTTP 作答的 `python-implementation` 工作契約

本節記錄先前 OpenCode async 的交付邊界。當時 Q1 處理器留待 MCP 具名查詢契約確立後接入。
Q1 指向 `TAIPEI_ARENA_202601_V2`，固定 caslib 與可讀表由 MCP server 管理。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | OpenCode async、共用 HTTP client、單次作答 session 清理與覆寫測試。待 MCP 契約交付後接入 Q1 processor。 |
| `Out-Of-Scope` | MCP 工具與授權設計、正式 CAS 驗收、動態選表、Q2–Q6 HTTP 接線、CAS 回寫、排程、HTTPS、部署與 MatchRows artifact。 |
| `ReadOnly` | MCP server、CAS 整合、固定題庫、Q1 規則、公開 HTTP 契約、`pyproject.toml` 與 `uv.lock`。 |
| `Written` | Q1 processor 待 MCP 契約確立後新增。 |
| `Deleted` | 無。 |
| `Modify` | Agent Protocol、OpenCode Client 與 Agent、HTTP app lifespan 與 OpenCode providers、對應測試及本頁。 |
| `Goal` | OpenCode 完成作答並確認 session 刪除。接入 Q1 後，在同次 HTTP 回應回傳原題號與繁中結論。 |
| `Non-Goal` | 新 HTTP 欄位、提示詞改版、資料遷移與正式表欄位映射。 |
| `TestCase` | Async 作答、逾時或取消時的有界清理、並行隔離、lifespan 與既有 HTTP 回歸。Q1 接線待以合成六欄表、loopback MCP 與本機 OpenCode 驗收。 |

### Q1 非同步 HTTP 接線的 `python-implementation` 工作契約

Viya Client 經 `POST /v1/answers` 呼叫 Q1。路由等待共用的 `QuestionProcessor.run(question_id)`，由 `get_question_processor` 註冊 Q1 作答服務。未註冊題號回 `422`。Windows LLM 以 `TAIPEI_ARENA_202601_V2` 和 `2026Energy演唱會` 呼叫具名 MCP 查詢，共用既有 Q1 判定，再等待 OpenCode 產文及清理。MCP 管理核准表與 `caslib`，Windows LLM 核對表名並採用回傳來源。本機測試以合成六欄表經具名 MCP Server 往返，OpenCode 產文使用替身。真實 OpenCode 搭配同一 MCP 契約另行驗收。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 非同步題號分派與 Q1 註冊、固定 Q1 定義、具名 MCP 查表、共用判定、OpenCode 產文、三欄契約及本機驗收。 |
| `Out-Of-Scope` | MCP Server 具名工具與授權、動態選表、Q2–Q6 HTTP 接線、提示詞改版、CAS 回寫、正式 CAS 資料驗收、排程、跨主機 HTTPS 與部署。 |
| `ReadOnly` | 固定題庫、Viya Client、同步 `MCPTableProbe` 與 `AnswerPipeline`、OpenCode Agent 與 Client、MCP Server、CAS 整合及依賴鎖定。 |
| `Written` | Windows LLM 的 `question_processor.py`、`async_mcp_table_probe.py` 與 `questions/q1/async_answer.py`。 |
| `Deleted` | 無。 |
| `Modify` | Q1 handler、HTTP router、套件匯出、resource providers、HTTP 契約、兩支 HTTP／Viya Client 測試及本頁。 |
| `Goal` | Viya Cron 在同一次 HTTP 回應取得原題號、非空白繁中結論與 `Answered`、`NoMatch` 或 `Indeterminate`。 |
| `Non-Goal` | 通用問答、批次作答、背景作業、資料遷移及 MatchRows artifact。 |
| `TestCase` | 三種狀態、具名查詢參數與來源、MCP 與 OpenCode 失敗、無效或未註冊題號零下游呼叫、同一路由注入 Q2 替身、同步回歸及真實服務往返。 |

### OpenCode Agent 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | `Agent` Protocol、題文與固定提示值物件、直接注入 `httpx.Client` 的 `OpenCodeAgent`、OpenCode 設定範例及驗收。 |
| `Out-Of-Scope` | Viya HTTPS、Cron、CAS、MCP、Writer、部署及 OpenCode 服務程序管理。 |
| `ReadOnly` | `AnswerPipeline`、Q1–Q6 Handler、固定題庫、既有資料契約及目標流程圖。 |
| `Written` | `src/viya_cron/windows_llm/agent.py`、`src/viya_cron/windows_llm/opencode_agent.py`、`config/opencode.agent.example.json`、`tests/test_opencode_agent.py`。 |
| `Deleted` | 無。 |
| `Modify` | 本頁、`pyproject.toml`、`uv.lock`。將已鎖定的 `httpx==0.29.0` 列為直接依賴。 |
| `Goal` | 呼叫端以結構化結果與對應題文取得忠實、自然的繁體中文。 |
| `Non-Goal` | 共用 `OpenCodeClient`、社群 SDK 包裝、通用問答及提示詞管理。 |
| `TestCase` | HTTPX MockTransport 驗證六種答案、四種狀態、錯誤與 session 清理順序，並核對呼叫端仍擁有 client。實機用合成 Q1、Q5、Q6 驗證繁中結果與清理。 |

```sh
uv lock --offline --check
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

實機驗收記錄 OpenCode 版本、Ollama 模型與輸出。Q1 核對廠商、活動類型及租期。Q5 核對
未見租用紀錄的區間、天數及可租性未知。Q6 核對涵蓋期間及超出期間的租用紀錄與可租性皆未知。

### OpenCode Agent 套件重構的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 將 OpenCode Agent 搬入同名套件，由呼叫端直接注入 `OpenCodeClient`。Client 透過 `answer_once()` 管理單次作答的 session、HTTP 和 JSON。Agent 組裝作答資料並轉譯公開錯誤。 |
| `Out-Of-Scope` | `MatchRows` 輸入預算、Viya HTTPS、排程、CAS、MCP、Writer、部署及 OpenCode 升級。 |
| `ReadOnly` | 既有 `Agent` Protocol、`AgentContext`、`SystemPrompt`、`AnswerPipeline`、Q1–Q6 handler 與題庫、OpenCode 設定、`pyproject.toml`、`uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/opencode_agent/__init__.py`、`src/viya_cron/windows_llm/opencode_agent/agent.py`、`src/viya_cron/windows_llm/opencode_agent/client.py`。 |
| `Deleted` | `src/viya_cron/windows_llm/opencode_agent.py`。 |
| `Modify` | 本頁及 `tests/test_opencode_agent.py`。 |
| `Goal` | 透過既有公開介面取得已確認清理 session 的繁中回答，或收到既有的生成或清理錯誤。 |
| `Non-Goal` | 共用 session 的多次訊息、通用 OpenCode SDK、其他模型後端、提示詞改版與資料遷移。 |
| `TestCase` | 以全新 Python 程序驗證舊匯入，用 client 替身驗證直接注入，透過 HTTPX MockTransport 核對 Q1–Q6、回應驗證、清理順序及生成與刪除同時失敗的錯誤優先順序。執行 Viya Cron 完整離線回歸。 |

呼叫端仍從 `viya_cron.windows_llm.opencode_agent` 匯入 `OpenCodeAgent` 與
`AgentGenerationError`。這兩個類別的 `__module__` 改為
`viya_cron.windows_llm.opencode_agent.agent`。原本傳給 Agent 的 HTTPX client 和模型參數改在
建立 `OpenCodeClient` 時傳入，再用 `OpenCodeAgent(client=client)` 注入。

### Token 容量 Policy 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 在 `windows_llm/token_capacity/` 新增容量 Policy、Enum 與離線單元測試。 |
| `Out-Of-Scope` | OpenCode、Ollama、HTTP、MCP、既有作答流程接線、部署及其他 Windows LLM 檔案搬遷。 |
| `ReadOnly` | 既有 Agent、作答管線、測試、服務設定、`pyproject.toml` 與 `uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/token_capacity/policy.py`、`tests/test_token_capacity.py`。本機審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | 本頁新增 Token 容量 Policy 工作契約。 |
| `Goal` | 呼叫端以同一模型與計算基準提供已知的剩餘及所需 token 數，取得可供後續 Strategy 使用的容量 Enum。 |
| `Non-Goal` | Token 估算、模型容量探測、額度保留、固定門檻、Strategy 選擇及 fallback。 |
| `TestCase` | 從公開模組匯入並驗證容量比較、零值、Enum 值，以及兩個參數各自的無效型別與負值。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

### CAS 命中列 JSONL 暫存的 `python-implementation` 工作契約

`MatchRowsStrategy` 接收呼叫端已取得的 `TokenCapacityDecision`。`FITS` 在 `with` 內交回
原本的 `MatchRows`。`DOES_NOT_FIT` 將整批命中列寫成一個 UTF-8 JSONL，每行一筆，
寫完並關檔後才交回 `ArtifactRef`。呼叫端在同一個 `with` 內完成讀取，若非同步讀取則先等候
完成並關閉讀取端。Store 在正常或例外退出時刪除該批檔案。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | `ArtifactStore`、`ArtifactRef`、JSONL 實作、接收既有容量判定的最小 Strategy 及離線測試。 |
| `Out-Of-Scope` | Agent 交付與接線、共用 session JSONL、MCP／HTTP／OpenCode 介面、token 計數與預算計算、部署。 |
| `ReadOnly` | 既有容量 Policy、`Searcher`、CAS JSON 編碼、Agent 與 API、既有測試、`pyproject.toml`、`uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/artifact_store/` 的 `__init__.py`、`protocols.py`、`jsonl.py`，以及 `src/viya_cron/windows_llm/token_capacity/strategy.py`、`tests/test_artifact_store.py`、`tests/test_match_rows_strategy.py`。 |
| `Deleted` | 無。 |
| `Modify` | 本頁新增 CAS 命中列 JSONL 暫存工作契約。 |
| `Goal` | 容量足夠時保留原命中列，容量不足時透過 `ArtifactRef` 在用畢即清理的範圍內讀取完整命中列。 |
| `Non-Goal` | 還原 DataFrame dtype 或 index、async Store 介面、長期保留、程序強制終止後回收殘檔。 |
| `TestCase` | 驗證套件匯入、兩種容量判定、100 列寫入同一檔的 100 行、CAS JSON 編碼、空資料、無效欄名、延遲讀取、重疊使用範圍、失敗清理與錯誤優先順序，並執行完整離線回歸。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v`。

### OpenCode ContextBuilder 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 泛型 `ContextBuilder[PartT]`、`OpenCodeContextBuilder`、兩種 part 型別、離線驗收與呼叫範例。 |
| `Out-Of-Scope` | 正式呼叫端、Agent 組裝、Client 傳送、OpenCode 實機讀檔、HTTP／MCP 接線及部署。 |
| `ReadOnly` | `MatchRows`、`ArtifactRef`、Tokenizer、`ContextBudget`、容量 Policy、Strategy、JSONL Store、Agent、Client、既有測試、依賴及鎖檔。 |
| `Written` | `src/viya_cron/windows_llm/context_builder.py`、`src/viya_cron/windows_llm/opencode_agent/context_builder.py`、`tests/test_context_builder.py`。審查圖件存於本機。 |
| `Deleted` | 無。 |
| `Modify` | 本頁新增工作契約與呼叫範例。 |
| `Goal` | Text part 保留計數用的原字串，file part 指向 `prepare()` 範圍內的 JSONL。 |
| `Non-Goal` | 由 Builder 序列化命中列、判定容量或管理暫存檔。 |
| `TestCase` | 驗證兩種容量判定、原字串、part 欄位、URI 編碼、正常與例外退出時的暫存檔清理，並執行完整離線回歸。 |

呼叫端已備妥 `rows`、`tokenizer`、`budget` 與 `strategy`。先將原始命中列序列化成
`rows_json`，用該字串計數再交給容量 Policy。Strategy 接收原始命中列與判定。容量足夠時，
將同一份 `rows_json` 交給 Builder。容量不足時，使用 Strategy 交回的 `ArtifactRef`。

```python
from viya_cron.windows_llm.artifact_store import ArtifactRef
from viya_cron.windows_llm.opencode_agent.context_builder import OpenCodeContextBuilder
from viya_cron.windows_llm.token_capacity.policy import TokenCapacityPolicy

if not rows.columns.is_unique or not all(isinstance(column, str) for column in rows.columns):
    raise ValueError("CAS column names must be unique strings.")

if len(rows.columns) == 0:
    rows_json = "[" + ",".join("{}" for _ in rows.index) + "]"
else:
    rows_json = rows.to_json(
        orient="records", date_format="iso", date_unit="ns",
        double_precision=15, force_ascii=False,
    )

decision = TokenCapacityPolicy.evaluate(
    remaining_tokens=budget.available_tokens,
    required_tokens=tokenizer.count_tokens(rows_json),
)
builder = OpenCodeContextBuilder()
with strategy.prepare(rows, decision) as prepared:
    part = builder.build(prepared if isinstance(prepared, ArtifactRef) else rows_json)
    # 在此處使用 part，檔案分支須在離開 with 前完成讀取。
```

Builder 保留 text part 的字串內容，或以 `text/plain` 和 `file://` URI 組裝 file part。
暫存檔的寫入與清理沿用 Strategy 和 Store。Agent 組裝及 Client 傳送留待後續接線。

## Windows LLM 的獨立 Tokenizer

OpenCode 每題建立新 session，一問一答。Tokenizer 可獨立計算一段原文的 token 數。整筆請求的
context 預算留待後續接線。

呼叫端先備妥 Qwen3.5-9B 官方的 `tokenizer.json`，修訂為
`21eca8a083a2121a92fba681f4a7c72cf20ff1a7`，檔案 SHA-256 為
`5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42`。
確認檔案雜湊後，從 `poc/viya-cron/` 使用 `PYTHONPATH=src uv run --offline --locked python` 執行範例。
[下載官方 tokenizer.json](https://huggingface.co/Qwen/Qwen3.5-9B/resolve/21eca8a083a2121a92fba681f4a7c72cf20ff1a7/tokenizer.json)

```python
from pathlib import Path

from viya_cron.windows_llm.tokenizer.protocols import Tokenizer
from viya_cron.windows_llm.tokenizer.qwen import QwenTokenizer

tokenizer: Tokenizer = QwenTokenizer(Path("path/to/tokenizer.json"))
token_count: int = tokenizer.count_tokens("請查詢 2026 年 1 月的活動。")
```

初始化時載入本機檔一次，載入失敗時將例外傳回呼叫端。每次計數都保留原文的空白與換行，
並關閉自動插入特殊 token。空字串回傳 `0`。

### Tokenizer 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 獨立 Tokenizer、Qwen 官方檔準備說明、依賴鎖定、離線驗收及本機審查圖件。 |
| `Out-Of-Scope` | 整筆 OpenCode 請求的 context 預算與接線、HTTP／MCP／CAS 接線、Windows Ollama 實機比對、部署與發布。 |
| `ReadOnly` | `token_capacity/`、OpenCode Agent 與設定、作答管線、既有測試及主 worktree 的未追蹤檔。 |
| `Written` | `src/viya_cron/windows_llm/tokenizer/protocols.py`、同目錄的 `qwen.py`、`tests/test_tokenizer.py`。審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | 本頁、`pyproject.toml`、`uv.lock`。 |
| `Goal` | 呼叫端提供本機 Qwen 官方檔，呼叫 `count_tokens(text: str) -> int` 取得單段原文的 token 數。 |
| `Non-Goal` | 自動選擇或切換模型、載入失敗時改用估算。 |
| `TestCase` | 小型 fixture 驗證空字串、已知計數、空白、重複呼叫、自動特殊 token 關閉、缺檔與無效檔。雜湊核對後，以官方檔離線比對空字串、繁中、英文、混合文字及空白換行。 |

```sh
uv lock --check
uv sync --locked
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

日常回歸使用小型 fixture。官方檔驗收另將同一批文字直接交給 `tokenizers` 的 encoder，
以停用自動特殊 token 時的 token IDs 長度作為預期值，逐筆核對元件輸出。

### CAS 命中列 JSON 交付的 `python-implementation` 工作契約

`MatchRowsJsonEncoder.encode(rows)` 驗證欄名並產生緊湊的單行 JSON 陣列。
呼叫端每批只編碼、計數各一次，再用 `TokenCapacityPolicy` 判定容量並將結果交給
`JsonMatchRowsStrategy`。容量足夠時交回計數用的原字串。容量不足時，寫完並關閉內容相同的
UTF-8 `.json` 後才交回 `ArtifactRef`。呼叫端在同一個 `with` 內完成讀取並關閉檔案。
若非同步讀取，須在退出前等候完成。Strategy 在正常或例外退出時清理該批暫存檔，
既有 JSONL 入口仍依原契約交付。
`JsonArtifactStore` 顯式實作 `ArtifactStore[JsonArtifactBatch]`，接收已編碼原文與原始列數。JSONL 仍接收 `MatchRows`。

```python
from viya_cron.windows_llm.match_rows_json import MatchRowsJsonEncoder
from viya_cron.windows_llm.token_capacity.policy import TokenCapacityPolicy
from viya_cron.windows_llm.token_capacity.strategy import JsonMatchRowsStrategy

text = MatchRowsJsonEncoder.encode(rows)
decision = TokenCapacityPolicy.evaluate(
    remaining_tokens=remaining_tokens,
    required_tokens=tokenizer.count_tokens(text),
)
strategy = JsonMatchRowsStrategy(directory)
with strategy.prepare(text, row_count=len(rows.index), decision=decision) as prepared:
    consume(prepared)
```

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 獨立 Encoder 的欄名驗證與單行 JSON 編碼、呼叫端編碼與計數範例、依外部容量判定交付、暫存檔生命週期、離線驗收與本機審查圖件。 |
| `Out-Of-Scope` | 整筆 Prompt 預算與保留額度、ContextBuilder 的 OpenCode part 轉換、Agent／Client 接線、CAS／HTTP／MCP 契約、大檔分段讀取及部署。 |
| `ReadOnly` | `MatchRows`、`Tokenizer`、`TokenCapacityPolicy`、`ArtifactRef`、既有 `MatchRowsStrategy` 與 JSONL Store 的交付行為、既有測試行為、OpenCode 程式、`pyproject.toml` 與 `uv.lock`。 |
| `Written` | `src/viya_cron/windows_llm/match_rows_json.py`、`src/viya_cron/windows_llm/artifact_store/json.py`、`tests/test_json_match_rows_strategy.py`。本機審查圖件存於 repo 外或 worktree 的忽略目錄。 |
| `Deleted` | 無。 |
| `Modify` | `src/viya_cron/windows_llm/token_capacity/strategy.py` 新增 `JsonMatchRowsStrategy`，`src/viya_cron/windows_llm/artifact_store/protocols.py` 以泛型描述各 Store 的輸入，`tests/test_artifact_store.py` 補上 JSONL Store 的輸入型別，本頁新增工作契約。 |
| `Goal` | 計數與交付使用同一份 JSON 原文，暫存引用含絕對路徑及原始列數。 |
| `Non-Goal` | 還原 DataFrame index 或 dtype、非同步 Store API、長期保留、程序強制終止後回收殘檔、依賴變更與資料遷移。 |
| `TestCase` | 驗證 JSON Store 顯式繼承共用契約、Encoder 公開介面、欄名與換行還原、呼叫端單次編碼及計數、容量臨界值、Strategy 的外部判定、UTF-8 位元組一致、關檔後交付、重疊使用範圍、失敗清理及既有 JSONL 回歸。 |

從 `poc/viya-cron/` 執行 `PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v`。

## Viya Job 固定題庫

從 `poc/viya-cron/` 執行下列命令，可核對匯入路徑及 Q1 的題號與文字。

```sh
PYTHONPATH=src uv run --offline --locked python -c 'from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS; print(QUESTION_PROMPTS[0])'
```

`QUESTION_PROMPTS` 依 `Q1` 至 `Q6` 排序。每筆 `QuestionPrompt` 提供 `question_id` 與 `text`。Q1 使用限定 2026 年 1 月的 HTTPS 範例。Q2 在原題前加上補驗採用的 2026 年 7–8 月範圍。Q3–Q6 取自原題庫的 `Prompt` 欄。 [HTTPS 往返範例](https-contract.md#請求範例) · [臺北小巨蛋 CSV 題庫與補驗紀錄](../../docs/taipei-arena-csv-evaluation.md#題庫)

| 欄位 | `QuestionPrompt` topic 邊界 |
| --- | --- |
| `In-Scope` | 六題 Python 資產、離線測試、匯入說明與本機審查圖件。 |
| `Out-Of-Scope` | HTTPS 路由、請求格式與認證、排程、Windows LLM、MCP、CAS 接線、部署及合併。 |
| `ReadOnly` | 原題庫、HTTPS 契約、既有 CAS 工作契約與驗收流程、設定、依賴及鎖檔。 |
| `Written` | `src/viya_cron/viya_job/question_prompts.py`、`tests/test_question_prompts.py`。審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | `README.md` 的目錄樹、匯入方式、題目來源及本工作契約。 |
| `Goal` | Viya Job 能匯入六筆依題號排序的業務問題，每題皆有唯一且固定的 ID。 |
| `Non-Goal` | 通用題庫管理，以及實際作答與回寫驗收。 |
| `TestCase` | 離線匯入、六個題號唯一且順序正確、題文非空、Q1 與 Q2 全文正確、Q3–Q6 與原題庫一致。 |

## Viya Job Writer

Writer 接收上游已核對的題號、OpenCode 答案原文與一筆以上的 CAS 來源。上游從 MCP 回應取得
`caslib`、`table_name`，並從 `matched_rows` 的 `row_id` 欄位取值。來源列 ID 須穩定，並保留原型別。
`"005"` 與 `5` 在結果 JSON 中仍可區分。呼叫端另行提供寫入的 caslib 與表名，並管理 CAS session。

每次寫入建立一張 session 暫存表，包含一列 `question_id`、`answer_text`、`sources_json`。
SWAT 經 REST 讀回 CAS 文字欄位時會去除尾端空白。Writer 在上傳前以 `rstrip()` 去除
答案尾端的空白字元，保留開頭空白及內部換行，並在同一個 session 讀回整表精確比對
處理後的答案和 `sources_json`。上傳未獲確認時拋出 `WriterWriteError`，暫存表可能已建立。
上傳成功後，讀回失敗或資料不符時拋出
`WriterReadbackError`。重新驗收時請開啟新 session 並使用新表名。

### 手動驗收 Q1 暫存表

沿用既有 CAS 設定與已核准的測試 caslib。在終端設定 `CAS_INPUT_ROOT`、
`CAS_CONFIG_FILE`、`CAS_TEST_CASLIB` 並從 `poc/viya-cron/` 執行。 [CAS 設定方式](#手動驗收-cas-登入與暫存表)
範例使用合成來源，覆蓋答案首尾空白、繁中多行回答、多筆來源及不同型別的列 ID。

```sh
PYTHONPATH=src uv run --locked python -P - <<'PY'
from getpass import GetPassWarning, getpass
from os import environ
from uuid import uuid4
import warnings

from swat import CAS

from viya_cron.integration.config.loader import Loader
from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.integration.table.gateway import Gateway
from viya_cron.viya_job.writer import AnswerSourceRef, VerifiedAnswer, Writer

config = Config.create(Loader.load(environ["CAS_CONFIG_FILE"]))
caslib = environ["CAS_TEST_CASLIB"]
with warnings.catch_warnings():
    warnings.simplefilter("error", GetPassWarning)
    password = getpass("SAS Viya password: ")
provider = Factory(CAS, input_root=environ["CAS_INPUT_ROOT"]).create(config, password)

answer = VerifiedAnswer(
    question_id="Q1",
    answer_text=" 廠商：用心音樂國際有限公司\n活動類型：娛樂\n租期：2026-01-05 至 2026-01-11 ",
    sources=(
        AnswerSourceRef("SYNTHETIC", "Events", "005"),
        AnswerSourceRef("SYNTHETIC", "Rentals", 5),
    ),
)
table_name = f"answer_{uuid4().hex[:24]}"
with provider.connect() as session:
    Writer(Gateway(session)).write(answer, caslib=caslib, table_name=table_name)

print(f"{table_name} 寫入、讀回比對與 session 清理均成功")
PY
```

實際業務表是否提供穩定的文字 `row_id` 仍待驗證。

## CAS 表格存取工作契約

| 欄位 | `python-implementation` topic 邊界 |
| --- | --- |
| `In-Scope` | `Reader`、`Writer`、`Gateway`、pandas 與 SWAT 依賴、離線驗收及本機審查圖件。 |
| `Out-Of-Scope` | Viya Job 與 MCP 接線、session provider 調整、實機 CAS 操作、部署與合併。交付止於 Draft PR 的人工審查。 |
| `ReadOnly` | `integration/connection/`、`integration/config/`、既有入口、HTTPS 契約與 E011 驗證紀錄。 |
| `Written` | `tests/test_table.py`。本機審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | `src/viya_cron/integration/table/protocols.py`、`src/viya_cron/integration/table/gateway.py`、`pyproject.toml`、`uv.lock`、`README.md`。 |
| `Goal` | 透過注入的 CAS session 檢查及列舉記憶體表、讀回 DataFrame，並寫入 session 表。 |
| `Non-Goal` | 追加、跨 session 發布、持久化與選定業務結果表。 |
| `TestCase` | 以 CAS 替身驗證四個操作、同名表行為、錯誤與 session 歸屬。驗證鎖定版 SWAT 的 DataFrame 序列化，並用同一份實作快照核對圖件。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

`src/viya_cron/results_reader/` 在需要自建唯讀查閱程式時才新增。直接用 SAS Viya 查閱時，將操作方式記錄在本頁。

## 手動驗收 CAS 登入與暫存表

實機驗收前，請 CAS 管理者確認指定的 HTTPS `55232` 端點、CA、測試帳號及可寫入的測試 caslib。使用已提交的驗收版本，從 `poc/viya-cron/` 執行下列命令。將 `CAS_INPUT_ROOT` 和 `CAS_CONFIG_FILE` 設成絕對路徑，將 `CAS_TEST_CASLIB` 設成已核准的 caslib 名稱。設定沿用 [CAS dotenv 範例](config/.env.example) 的四個欄位。CA 路徑相對於輸入根目錄，密碼透過終端隱藏輸入。

```sh
PYTHONPATH=src uv run --locked python -P -m viya_cron.cas_table_e2e \
  --input-root "$CAS_INPUT_ROOT" \
  --config "$CAS_CONFIG_FILE" \
  --caslib "$CAS_TEST_CASLIB"
```

入口以正式 Provider 開啟一個 CAS session。先執行 `builtins.serverStatus()`，取得 `severity == 0` 後才由 Gateway 寫入唯一命名的 session 暫存表。暫存表寫入使用 `replace=False` 與 `promote=False`。入口完整讀回 `(1, "alpha")` 和 `(2, "beta")` 兩列，核對欄名、列數及值。已取得的 session 由 Provider 結束及關閉，登入或表格操作失敗時也會清理。

請保存 stdout 的單筆 JSON。紀錄含 UTC、實際執行的 commit、Python／SWAT 版本、表名與各階段結果。密碼、帳號、session ID 及原始錯誤內容不列入。驗收需要同一輪的登入、讀寫比對與清理均成功。

| 退出碼 | 判定 |
| --- | --- |
| `0` | 同輪確認登入、暫存表讀寫比對與 session 清理。 |
| `1` | CAS 明確拒絕動作或讀回資料不符。清理未確認時，紀錄仍保留兩項結果。 |
| `2` | 前置檢查未通過，未送出 CAS 請求。 |
| `3` | CAS 結果的證據不足，例如連線或清理未確認。 |

清理未確認時，保留當輪紀錄供 CAS 管理者查證。

## 手動驗收 CAS 批次發布

`Gateway` 實作獨立的 `Promoter` 契約。`promote(name, caslib=..., target=...)` 在同一 caslib 將暫存表發佈為新的 global 表，`is_global()` 確認可見表的 scope。既有 `Writer.write()` 用於寫入 session 表。發布呼叫沿用 HTTPS REST，並要求 `cas.connection_retries=1`。Gateway 依 CAS 回覆區分明確失敗、同名衝突及發布未確認。

由 CAS 管理者先指定可寫入、promote 及跨 session 查詢的 global caslib，以及本輪專用的新表名。沿用上一節的連線前置檢查、已提交的驗收版本及終端隱藏密碼輸入。將 `CAS_TEST_PUBLISH_TABLE` 設為這個核准表名，再從 `poc/viya-cron/` 執行。

```sh
PYTHONPATH=src uv run --locked python -P -m viya_cron.cas_table_e2e \
  --input-root "$CAS_INPUT_ROOT" \
  --config "$CAS_CONFIG_FILE" \
  --caslib "$CAS_TEST_CASLIB" \
  --publish-table "$CAS_TEST_PUBLISH_TABLE"
```

Session A 先檢查目標表，再以唯一名稱一次寫入六筆合成結果至 session 暫存表。讀回整批相符後送出一次 promote。A 確認結束後，入口才開啟 session B，確認目標是 global 表，並依 `question_id` 核對列數、欄位、`conclusion`、繁中 `answer_state` 與 `written_at` 的 UTC 時刻。省略 `--publish-table` 時，執行上一節的 session 表驗收。

請保存 stdout 的單筆去識別 JSON，包含 `commit`、`table`、`kind`、`stage` 與兩個 session 的清理狀態。

| 退出碼 | 判定 |
| --- | --- |
| `0` | A 已結束，B 確認 global scope 與六筆資料相符，且 B 已結束。 |
| `1` | 明確失敗或名稱衝突。若 `stage` 為 `close_verify_session`，整批已由 B 核對，B 的清理未確認。 |
| `2` | 參數或前置驗證未通過。 |
| `3` | Promote 結果不明，或無法完成 A 結束後的獨立讀回核對。 |

同名衝突時保留既有表。發布未確認時保留目標與紀錄供 CAS 管理者查證。保存成功驗收證據後，由操作者清理本輪已確認歸屬的專用表。

## 兩端的啟動方式與驗證步驟（待實作）

1. 啟動 Windows LLM HTTPS 端點，從 SAS Viya 環境確認端點可存取。
2. 在 SAS Viya 手動觸發 Viya Job，用 [固定問題範例](https-contract.md) 驗證 HTTPS 往返。
3. 核對結構化答案與來源。核對通過後，確認 Viya Job 的回寫結果。

兩端的實際啟動命令、端點設定與目標結果表會在 `python-implementation` 確認後補入。

## Windows 唯讀 CAS MCP Server

Windows 同機的 OpenCode 透過無狀態 Streamable HTTP 呼叫
`http://127.0.0.1:8766/mcp`。服務使用官方 `mcp` 1.30.0 的內建 `FastMCP`，
提供 `search_cas_table(keyword, table_name)` 與 `read_cas_table()`。搜尋工具要求
兩個非空白字串，並以設定的表名逐字比對。缺少參數、參數無效或表名未核准時，
服務在開啟 CAS session 前回 MCP tool error。只傳 `keyword` 的呼叫須改為同時
傳入 `table_name`。表名查詢限於啟動時指定的單一 `caslib`。

搜尋沿用 `CASTableProbe` 的不分大小寫字面比對。成功回應包含 `caslib`、`table_name`、
`columns` 和 `matched_rows`。`columns` 是同次讀表取得的完整欄名陣列，欄名為
唯一字串並依來源順序列出。每筆命中列的鍵集合與 `columns` 一致，列依原順序回傳，
日期時間轉為 ISO 8601，缺值為 `null`。零筆命中時仍提供表來源和 `columns`，
`matched_rows` 為空陣列。比對完整回應鍵集合的呼叫端須將 `columns` 納入契約。

`read_cas_table()` 固定讀取 `--table-name` 設定的表，在單一 CAS session 做一次邏輯讀取，回傳
`caslib`、`table_name`、`columns` 和 `rows`。所有列依來源順序回傳，
欄位限實際觀察到的 `event`、`vendor`、`event_type`、`rental_start`、
`rental_end`、`row_id`、`source_month`，零筆仍保留欄位證據。完整讀表工具接受零參數。
Handler 使用非空文字欄位、唯一列 ID，以及同屬 `source_month` 的 `YYYY-MM-DD` 起訖日作答。

搜尋與全讀共用 HTTP 服務的一個 CAS 工作執行緒。每次操作會在同一執行緒開啟、
查詢並關閉自己的 CAS session。即使呼叫端逾時，已開始的操作仍會完成清理，
下一筆操作才會開啟自己的 session。

從 `poc/viya-cron/` 開啟 Windows PowerShell。將 `CAS_INPUT_ROOT` 和
`CAS_CONFIG_FILE` 設成絕對路徑。沿用 [CAS 設定範例](config/.env.example)，CA 路徑
相對於輸入根目錄。把專用 Bearer token 注入服務及 OpenCode 的執行環境變數
`VIYA_CAS_MCP_TOKEN`。服務啟動時才從終端隱藏讀入 CAS 密碼。

```powershell
$env:PYTHONPATH = 'src'
uv sync --locked
uv run --locked python -m viya_cron.windows_llm.presentation.mcp_server `
  --input-root $env:CAS_INPUT_ROOT --config $env:CAS_CONFIG_FILE --port 8766 `
  --caslib '<核准 caslib>' --table-name '<核准表名>' --search-column '<搜尋欄位>'
```

`--table-name` 指定全表讀取的固定表，也核准該表供具名搜尋。每多核准一張搜尋表，
就在上述命令加一個 `--approved-table-name '<另一張核准表名>'`。所有核准表須具備
同一組搜尋欄位。查多個欄位時重複指定 `--search-column`。

以下合成範例假設服務的 `caslib` 設為 `approved`、已核准表 `TAIPEI_ARENA_202601_V2`，
且搜尋欄位為 `event`。同步 MCP 呼叫和 Q1 替身可共用這份請求與回應。

```json
{"keyword":"2026Energy演唱會","table_name":"TAIPEI_ARENA_202601_V2"}
```

成功的 `structuredContent`

```json
{
  "caslib": "approved",
  "table_name": "TAIPEI_ARENA_202601_V2",
  "columns": ["event", "vendor", "event_type", "rental_start", "rental_end", "row_id"],
  "matched_rows": [
    {
      "event": "2026Energy演唱會",
      "vendor": "Example Music",
      "event_type": "Concert",
      "rental_start": "2026-01-05",
      "rental_end": "2026-01-11",
      "row_id": "event-001"
    }
  ]
}
```

將以下 MCP 設定合併進 Windows 同機的 `opencode.json`。若更換啟動埠，同步更新 URL。

```json
{
  "mcp": {
    "viya-cas": {
      "type": "remote",
      "url": "http://127.0.0.1:8766/mcp",
      "oauth": false,
      "headers": {"Authorization": "Bearer {env:VIYA_CAS_MCP_TOKEN}"}
    }
  }
}
```

### 單表唯讀 MCP 的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 單表唯讀 MCP wrapper、SDK 鎖定、啟動與接線說明、離線驗證及本機審查圖件。 |
| `Out-Of-Scope` | Viya Job HTTPS 入口、排程、CAS 回寫、實機 Windows／CAS、OpenCode 作答驗收及部署。 |
| `ReadOnly` | Arena CSV MCP、CAS 設定與整合層、`Adapter`、`Searcher`、`CASTableProbe`、Viya Job、HTTPS 契約及既有測試。 |
| `Written` | `src/viya_cron/windows_llm/mcp_server.py`、`tests/test_mcp_server.py`。本機圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | `README.md`、`pyproject.toml`、`uv.lock`。 |
| `Goal` | OpenCode 用一個關鍵字取得同次查詢的核准表來源與完整命中列。 |
| `Non-Goal` | 多表探索、通用 CAS 查詢及業務答案生成。 |
| `TestCase` | 以合成表及 CAS 替身驗證 loopback MCP 初始化、唯一工具、查詢與來源、零筆、JSON 轉換、參數拒絕、Bearer HTTP 401、獨立 session、錯誤遮蔽與清理。執行完整離線回歸。 |

### MCP 欄位證據的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 為成功回應加入同次讀表的欄名，驗證命中及零筆回應契約。 |
| `Out-Of-Scope` | 動態選表、CAS 寫入及部署。 |
| `ReadOnly` | `TableProbe`、`Adapter`、`Searcher`、CAS 存取與 session 管理、設定、`pyproject.toml`、`uv.lock`。 |
| `Written` | 無新增追蹤檔。本機審查圖件存於 repo 外。 |
| `Deleted` | 無。 |
| `Modify` | `src/viya_cron/windows_llm/mcp_server.py`、`tests/test_mcp_server.py` 及本頁的 MCP 專節。 |
| `Goal` | 每次成功查詢都能取得同次讀表的欄名，涵蓋零筆。 |
| `Non-Goal` | 業務答案判定及通用 CAS 查詢。 |
| `TestCase` | 經 loopback MCP 驗證綱要、命中及零筆的欄名、每次單讀、Bearer 授權與 CAS session 清理。執行完整離線回歸。 |

### 具名 CAS 搜尋的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 單一 `caslib` 的具名核准表搜尋、搜尋參數必填、同步 Probe 接線、loopback 驗收與操作文件。 |
| `Out-Of-Scope` | 跨 `caslib` 選表、具名全表讀取、CAS 寫入、Q1 async 接線、OpenCode 產文、FastAPI `answer_state`、真實 CAS 驗收與部署。 |
| `ReadOnly` | CAS 設定、連線與 Gateway、`Adapter`、`Searcher`、`CASTableProbe`、作答規則、HTTP 契約、`pyproject.toml`、`uv.lock`。 |
| `Written` | 無新增 Git 追蹤檔。 |
| `Deleted` | 無。 |
| `Modify` | `src/viya_cron/windows_llm/presentation/mcp_server.py`、`src/viya_cron/windows_llm/mcp_table_probe.py`、`tests/test_mcp_server.py`、`tests/test_mcp_answer_pipeline.py`、`README.md`。 |
| `Goal` | 呼叫端以關鍵字查詢明示的核准表，取得完整命中列與實際來源。 |
| `Non-Goal` | 表探索、通用 CAS 查詢及業務答案判定。 |
| `TestCase` | 同一 loopback Server 驗證兩表、具名零筆、同步 Probe 請求及來源、省略表名時零 CAS session。另驗證無效及未核准表的拒絕、固定表全讀、搜尋逾時後全讀須等前一個 CAS session 關閉，以及完整鎖定離線回歸。 |

```sh
uv lock --offline --check
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```
