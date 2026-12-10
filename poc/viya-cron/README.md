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
import os

from viya_cron.windows_llm.presentation.http_api import MCPClientConfig
from viya_cron.windows_llm.presentation.http_api.bootstrap import bootstrap_app

mcp_client_config = MCPClientConfig(
    url="http://127.0.0.1:8766/mcp",
    token=os.environ["VIYA_CAS_MCP_TOKEN"],
)
app = bootstrap_app(
    opencode_client_config=opencode_client_config,
    mcp_client_config=mcp_client_config,
)
```

需要直接提供入站 token 時，可呼叫
`create_app(api_token=..., opencode_client_config=..., mcp_client_config=...)`。
HTTP 作答端使用 MCP 的回傳表名與命中列識別作為內部來源。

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

HTTP 200 必須回傳與請求相同的 `question_id`、非空白字串 `conclusion`，以及
`answer_state`。Windows LLM 與 Viya Client 均使用 `Answered`、`NoMatch`、
`Indeterminate`。狀態缺漏、為 `null` 或收到 `Failed` 等契約外的值時，
Client 會回報 `WindowsLLMClientError`。額外回應欄位可以忽略。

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
`AnswerStateMapper` 轉換三種業務狀態。HTTP 或回應驗證失敗的題目會留下
`QuestionFailure` 並略過該題的結果列，後續題照常處理。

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

Q1 由 Windows LLM 的非同步 HTTP 作答服務讀表，再由 `Q1Handler` 判定。Handler 接收資料列與
`TableAnswerSource`。

### Q1 透過本機唯讀 MCP 作答

Viya Job 經 `POST /v1/answers` 觸發 Windows LLM 的非同步 Q1。作答端以
`read_cas_table(table_name)` 讀取固定表 `TAIPEI_ARENA_202601_V2`，依完整活動名稱
`2026Energy演唱會` 與 2026 年 1 月租期判定，保留原始起訖日。內部來源以 `table_name`
和命中列的 `row_id` 表示，HTTP 回應包含
`question_id`、`conclusion`、`answer_state`。 [呼叫契約](src/viya_cron/windows_llm/presentation/http-contract.md)

CAS 月表使用 `活動名稱`、`廠商`、`活動類型`、`租用起始日`、`租用結束日`。
Q1 將租期轉成 `YYYY-MM-DD`，並以 `2026-01:列序` 識別當次讀取的列。
既有六欄資料沿用 `event`、`vendor`、`event_type`、`rental_start`、`rental_end` 與 `row_id`，
日期須為 `YYYY-MM-DD`，列 ID 須為非空文字。MCP 用 `columns` 提供零筆時的欄位證據。
查表失敗、逾時、表名或回應結構不符，以及缺少必要欄位時回 HTTP 500 `internal_error`，
且不呼叫 OpenCode。完成可信查詢並確認無符合紀錄時回 `NoMatch`。有相關資料而證據不足時
回 `Indeterminate`，例如多筆命中、租期無法判讀或命中列的作答欄位不完整。
活動名稱空白或非字串的列，若有效租期完全在一月之外即可排除。若它可能符合條件，
且欠缺其他相關證據，回 HTTP 500。

## Windows LLM 的 Q2–Q6 作答

Q2–Q6 透過同機唯讀 MCP 依題目的月份逐張取用 CAS 月表。Q2 讀取 7、8 月，Q3 讀取 1–10 月，
Q4 讀取 8 月，Q5 讀取 7 月。Q6 先查 1–11 月的月表是否存在。11 月無來源時不全讀任何表，
回報已確認的月份，以及 11/14–11/15 的租用紀錄和可租性均未知。11 月有來源時只讀該月，
以紀錄判斷日期是否有租用，可租性仍待確認。

Viya Job 以既有的 `POST /v1/answers` 送出 `Q2` 至 `Q6`。Windows LLM 使用
非同步 MCP 探針逐張查詢，只傳 `table_name`。作答端決定月份、表名、五個租用欄位及資料覆蓋。
一般月表為 `TAIPEI_ARENA_2026MM`，1 月為 `TAIPEI_ARENA_202601_V2_UTF8_BOM`。
MCP Server 依自己的 `caslib` 定位資料館。 [HTTP 契約](src/viya_cron/windows_llm/presentation/http-contract.md)

內部 `sources` 提供實讀表或 Q6 清冊來源，`evidence.row_sources` 可核對各列的表名與當次讀取列序。
以非 MCP 探針注入 `AnswerPipeline` 時，現有的單表與月表組裝仍適用。直接 CAS 查詢以
`caslib` 定位資料館。

必需月表確認缺失時回 `Indeterminate / source_missing`。傳輸、讀取或來源身分核對失敗時
回 `Indeterminate / query_failed`。可信表的欄位缺漏或列資料無效時回
`Indeterminate / invalid_source_data`。Q6 確認 11 月缺表時回
`Indeterminate / insufficient_coverage`，空清冊的涵蓋起訖為空值。
Q5 的區間代表已讀資料中的無租用紀錄日期，可租性仍待確認。

### Q2–Q6 非同步 HTTP 接線的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | Q2–Q6 HTTP 註冊、非同步 MCP 讀表、既有判定、內部表列證據、繁中結論及端到端驗收。 |
| `Out-Of-Scope` | Q1 改版、MCP Server 工具擴充、跨資料館查詢、CAS 匯入及寫入、提示詞和逾時設定調整、排程與部署。 |
| `ReadOnly` | 固定題庫、Viya Client、HTTP Router、OpenCode Agent 與 Client、MCP Server、CAS Gateway、直接 CAS 探針及依賴鎖檔。 |
| `Written` | `windows_llm/questions/arena_month_answer.py`。 |
| `Deleted` | 同步 `mcp_table_probe.py`、其操作範例及只驗證舊客戶端 `caslib` 參數的測試。 |
| `Modify` | 非同步探針、判定與來源型別、Q2–Q6 Handler、HTTP DI、整合測試及作答契約。 |
| `Goal` | Viya Job 取得原題號、非空繁中結論及作答狀態，服務內部可核對表及當次列序。 |
| `Non-Goal` | 通用表探索、跨次穩定列識別、批次 HTTP、背景作答或推斷可租性。 |
| `TestCase` | 移除前後引用盤點、答案和查表次數、表列證據、缺表、失敗或空表、Q6 清冊、現有 HTTP 與直接 CAS 契約、完整離線回歸及實機往返。 |

### 歷史紀錄｜Q2–Q6 月表讀取的 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | Q2–Q6 逐月選表、同一 caslib 的唯讀 MCP、來源證據、月表欄位轉換及回歸。 |
| `Out-Of-Scope` | CAS 資料匯入、寫入、彙整表、跨 caslib、Q1 同步及非同步遷移、HTTP 接線、排程與部署。 |
| `ReadOnly` | 固定題文、原始 CSV、CAS 來源、Gateway、Q1 處理器、依賴及鎖檔。 |
| `Written` | 無新增 Git 追蹤檔案。審查圖件在本機保存。 |
| `Deleted` | MCP 搜尋工具及其固定表、搜尋核准清單、搜尋欄位設定與 CLI 旗標。 |
| `Modify` | Q2–Q6 Handler、Pipeline、讀表介面、MCP 服務與探針、合成與 loopback 測試及本頁。 |
| `Goal` | 依題意讀取對應月表，交付可核對的答案、來源或判定原因。 |
| `Non-Goal` | 通用表探索、跨次穩定列識別、從租用紀錄推斷場地可租性。 |
| `TestCase` | 五題答案、月份與全讀次數、來源、空表、缺表、權限或讀取失敗、Q6 涵蓋，兩個新版工具、原始欄位、單一資料館及同步 Q1 回報未支援。 |

```sh
PYTHONPATH=src uv run --offline --locked python -m unittest discover -s tests -v
```

## Windows LLM 的 OpenCode 繁中作答

使用 OpenCode v1.19.5 的本機 Server API。呼叫端提供 `AnswerResult` 與對應的固定題文，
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

正式 Q2–Q6 由 Windows LLM HTTP 端點產文。以下範例適用於已注入非 MCP 探針的同步
`AnswerPipeline`。呼叫端建立並關閉 `httpx.AsyncClient`，組裝 `OpenCodeClient` 後注入 Agent。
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

Viya Client 經 `POST /v1/answers` 呼叫 Q1。路由等待共用的 `QuestionProcessor.run(question_id)`，由 `get_question_processor` 註冊 Q1 作答服務。未註冊題號回 `422`。Windows LLM 以固定表名 `TAIPEI_ARENA_202601_V2` 呼叫 `read_cas_table`，在本機使用既有 Q1 規則比對 `2026Energy演唱會`，再等待 OpenCode 產文及清理。MCP Server 依自己的設定選擇資料館。Windows LLM 核對表名，並保留表名與命中列原始 ID。本機測試以合成六欄表經具名 MCP Server 往返，OpenCode 產文使用替身。真實 OpenCode 搭配同一 MCP 契約另行驗收。

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 非同步題號分派與 Q1 註冊、具名 MCP 查表、共用判定、OpenCode 產文、三欄契約、移除 Q1 直連 SWAT 及本機驗收。 |
| `Out-Of-Scope` | MCP Server 具名工具與授權、動態選表、Q2–Q6 HTTP 接線、提示詞改版、CAS 回寫、正式 CAS 資料驗收、排程、跨主機 HTTPS 與部署。 |
| `ReadOnly` | 固定題庫、Viya Client、Q2–Q6 的讀表規則、OpenCode Agent 與 Client、MCP Server、CAS 整合及依賴鎖定。 |
| `Written` | Windows LLM 的 `question_processor.py`、`async_mcp_table_probe.py` 與 `questions/q1/async_answer.py`。 |
| `Deleted` | `Q1Handler` 的直接 SWAT 接線與資料館建構參數。 |
| `Modify` | Q1 判定、同步 `AnswerPipeline`、HTTP 接線及契約、作答回歸與本頁。 |
| `Goal` | Viya Cron 在同一次 HTTP 回應取得原題號、非空白繁中結論與 `Answered`、`NoMatch` 或 `Indeterminate`。 |
| `Non-Goal` | 通用問答、批次作答、背景作業、資料遷移及 MatchRows artifact。 |
| `TestCase` | 三種狀態、具名查詢參數與來源、MCP 與 OpenCode 失敗、無效或未註冊題號零下游呼叫、同一路由注入 Q2 替身、正式路徑執行 Q1Handler、Q2–Q6 回歸及真實服務往返。 |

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

服務使用官方 `mcp` 1.30.0 的 `FastMCP`，以無狀態 Streamable HTTP 提供
`http://127.0.0.1:8766/mcp`。Server 在啟動設定的唯一 `MCPServerConfig.caslib` 中，
透過既有 CAS 帳號權限讀取指定表。

| 工具 | 請求 | 成功回應 |
| --- | --- | --- |
| `read_cas_table` | 非空白字串 `table_name` | `table_name`、完整原始欄名 `columns` 及標準化資料列 `rows`。 |
| `cas_table_exists` | 非空白字串 `table_name` | `table_name`、布林值 `exists`。 |

成功回應省略 `caslib`，Q1–Q6 的非同步探針依 `table_name` 核對回應。Q1 保留回傳表名及命中列
識別。五個中文欄位的來源依當次列序產生 `2026-01:列序`，六欄來源沿用原有 `row_id`。
Q2–Q6 的列證據使用表名與當次讀取列序。

兩個工具都只接受 `table_name`，額外傳入 `caslib`、欄位或其他參數會在開啟 CAS session 前
收到 MCP tool error。全表讀取保留 CAS 回傳的欄位及列序，零筆仍提供實際欄名。
存在性查詢失敗時回 tool error，CAS 確認表不存在時回 `exists: false`。

### `read_cas_table` 資料值契約

同次 Fetch 的原始區塊由 SWAT Mapper 轉成中立值及欄位證據，並保留已交付的奈秒和時區。
Policy 判定欄位語意、來源編碼與缺值證據，Normalizer 在 FastMCP 回傳前驗證 JSON。
採用有來源佐證的 `(caslib, table, column)` 覆寫時，該規則優先於一致的 SDK metadata。
一般讀取不需再查一次 schema。已合併的 SWAT 缺值來源及已遺失的精度無法還原。

| 型別 | DataFrame 範例 | JSON 輸出 | 規則 |
| --- | --- | --- | --- |
| 字串 | `"00123"`、`""` | `"00123"`、`""` | 保留 SWAT 交付的原文。 |
| 整數 | `np.int64(9223372036854775806)` | `9223372036854775806` | 保留整數與精度。JavaScript `Number` client 仍受安全整數範圍限制。 |
| 有限浮點 | `1.2345678901234567` | `1.2345678901234567` | 保留可往返的精度，NumPy 浮點須能無損映射至 Python `float`。 |
| 布林 | `True`、`np.bool_(False)` | `true`、`false` | 維持布林。整數 `0` 和 `1` 維持數字。 |
| 明確缺值 | `None`、`pd.NA`、`pd.NaT` | `null` | 來源可確認為缺值。 |
| 數值缺值 | 已驗證的 CAS 數值缺值經 SWAT 轉出的 `NaN` | `null` | `NaN` 需有缺值來源證據。 |
| Date | `date(2026, 1, 5)` | `"2026-01-05"` | `YYYY-MM-DD`。 |
| Time | `time(12, 34, 56)`、`time(12, 34, 56, 123456)` | `"12:34:56"`、`"12:34:56.123456"` | 使用 `time.isoformat()`，有非零微秒時保留六位，保留已知 offset。 |
| Datetime | `Timestamp("2026-01-05T12:34:56.123456789+08:00")` | `"2026-01-05T12:34:56.123456789+08:00"` | 固定九位小數，保留 offset，UTC 用 `Z`，naive 值省略時區後綴。 |
| 已確認的 YYYYMMDD | `20260105`、`20260105.0`、`"20260105"`、`"20260105.0"` | `"2026-01-05"` | 來源需證明日期語意及編碼，嚴格驗證曆日。已標準化的 ISO date 保持原值。 |
| 未知語意 | `20260105.0`、`"20260105.0"` | `20260105.0`、`"20260105.0"` | 維持原 JSON 型別。合法 list 與字串鍵 dict 保留內容。 |
| 無效或未支援 | 已確認日期欄的 `20260230.0`、正負 Infinity、無來源證據的 `NaN`、Decimal、binary | 既有 MCP `ToolError` | 拒絕整次讀取。 |

`TAIPEI_ARENA_202601_V2` 的日期覆寫待核對原始 CAS 欄位證據及實機往返後才能啟用。
日期型別與 YYYYMMDD 編碼獨立判定。MCP envelope 維持 `table_name`、`columns`、`rows`，
文字 JSON 與 `structuredContent` 內容一致。

兩個工具共用一個 CAS 工作執行緒。每次操作在同一執行緒開啟、查詢並關閉自己的 CAS session。
呼叫端逾時後，已開始的操作仍須清理完畢，下一筆操作才會開啟 session。

從 `poc/viya-cron/` 開啟 Windows PowerShell。將 `CAS_INPUT_ROOT` 和
`CAS_CONFIG_FILE` 設成絕對路徑。沿用 [CAS 設定範例](config/.env.example)，CA 路徑
相對於輸入根目錄。將專用 Bearer token 注入服務與呼叫端的 `VIYA_CAS_MCP_TOKEN`。
服務啟動時從終端隱藏讀入 CAS 密碼。

```powershell
$env:PYTHONPATH = 'src'
uv sync --locked
uv run --locked python -m viya_cron.windows_llm.presentation.mcp_server `
  --input-root $env:CAS_INPUT_ROOT --config $env:CAS_CONFIG_FILE --port 8766 `
  --caslib '<可讀 caslib>'
```

`--table-name`、`--approved-table-name` 和 `--search-column` 已移除。呼叫時明確指定表名，
例如向 `cas_table_exists` 傳入 `{"table_name":"TAIPEI_ARENA_202607"}`。Q2–Q6 的選月、
選表與選欄由作答端執行。Q1 HTTP 作答對固定表 `TAIPEI_ARENA_202601_V2`
發出一次 `read_cas_table`。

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

### 手動驗收 Q1–Q6 的正式 CAS 來源表

在已啟動正式唯讀 MCP 的同機 PowerShell，確認部署版本、服務設定的唯一 `caslib`、
核准的唯讀身分與 MCP 客戶端時限。沿用既有 `VIYA_CAS_MCP_TOKEN`。在
`poc/viya-cron/` 設定這輪驗收的資料館、部署識別和 repo 外的專用報告目錄。

```powershell
$env:PYTHONPATH = 'src'
$env:VIYA_CAS_MCP_TABLE_VERIFICATION = '1'
$env:VIYA_CAS_MCP_VERIFICATION_CASLIB = '<服務設定的已核准 caslib>'
$env:VIYA_CAS_MCP_VERIFICATION_DEPLOYMENT = '<實際部署版本或提交>'
$env:VIYA_CAS_MCP_VERIFICATION_OUTPUT_DIR = '<repo 外的本輪專用絕對路徑>'
uv run --locked python -m unittest discover -s tests -p test_cas_mcp_table_verification.py -k live -v
```

`VIYA_CAS_MCP_VERIFICATION_URL` 預設為 `http://127.0.0.1:8766/mcp`。
使用其他核准同機埠時填入實際 URL。`VIYA_CAS_MCP_VERIFICATION_TIMEOUT` 預設為 5 秒，
可填入核准的有效時限。完成後，在 PowerShell 移除 `VIYA_CAS_MCP_TABLE_VERIFICATION`，
讓後續一般測試跳過實機入口。

驗收清冊含 Q1 固定表 `TAIPEI_ARENA_202601_V2`、月表版 1 月
`TAIPEI_ARENA_202601_V2_UTF8_BOM`，以及 2–11 月月表，共 12 張。每張先呼叫
`cas_table_exists`。成功回傳同名及布林 `true` 時呼叫一次 `read_cas_table`。
兩個工具都只收 `table_name`，查詢依序執行。報告各自記錄包含 session 往返的耗時。

`results.md` 供人工核對，`evidence.json` 保留結構化去敏摘要。兩份報告記錄存在性、
欄位、回傳筆數、起訖欄的 JSON 型別與缺值，以及工具可提供的安全錯誤資訊。
真實業務列與憑證留在核准環境。必需表確認缺失記「來源缺口」，11 月確認缺失記
「涵蓋不足」。查詢無法確認、讀取失敗、契約異常及空表各自保留狀態並繼續查下一表。
完成 12 張的取證後，逐表異常隨報告交付。必要設定缺漏、MCP 初始化失敗或報告寫入失敗
會使實機測試失敗。

日期欄直接依 MCP 回應統計，`null` 計入缺值，空字串、整欄缺失及零列分開呈現。
Q1 固定表符合既有實機判讀的數值租期記為觀察。同字面的字串視實際值判讀。需要來源佐證
時，由具既有直接 CAS 唯讀授權的驗收者在同一 `caslib` 查 `columnInfo` 與少量日期原值，
將去敏佐證另附當輪報告。這輪結果供後續端到端作答與日期遷移評估使用。

### CAS MCP 通用資料標準化 `python-implementation` 工作契約

| 欄位 | Topic 邊界 |
| --- | --- |
| `In-Scope` | 保留 Fetch metadata，接入 SWAT Mapper、NormalizationPipeline、Policy、Normalizer 與 Encoder，驗證 MCP JSON。 |
| `Out-Of-Scope` | 新工具、公開 schema 變更、CAS 寫入、client 呈現與部署。 |
| `ReadOnly` | CAS 設定與連線、表格 Protocol、MCP client、Q1–Q6、HTTP 契約及依賴鎖檔。 |
| `Written` | `src/viya_cron/windows_llm/presentation/mcp_server/normalization/`、`tests/test_mcp_normalization.py`。審查圖件保存在本機。 |
| `Deleted` | 無。 |
| `Modify` | `src/viya_cron/integration/table/gateway.py`、`src/viya_cron/windows_llm/presentation/mcp_server/app.py`、`tests/test_table.py`、`tests/test_mcp_server.py`、本頁。 |
| `Goal` | 保持具名讀表介面，交付合法且可預測的 JSON，保留 SWAT 交付的精度。 |
| `Non-Goal` | 推斷未知語意、復原 SDK 已遺失的資訊或公開逐欄 `logical_type`。 |
| `TestCase` | Mapper 精度與 metadata、注入與欄位規則、合法 JSON、零列與分塊、MCP 雙格式及 session 清理、離線非同步 client 回歸。目標表的日期覆寫另需唯讀實機驗收。 |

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

### 歷史紀錄｜MCP 欄位證據的 `python-implementation` 工作契約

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

### 歷史紀錄｜具名 CAS 搜尋的 `python-implementation` 工作契約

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
