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

以下骨架供 `python-implementation` 使用。目前七個 Python 模組皆為空白，兩個入口目錄以 `.gitkeep` 保留。測試放在 `tests/`。

```text
src/viya_cron/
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
│   └── .gitkeep
└── windows_llm/
    └── .gitkeep
```

| 路徑 | 責任 |
| --- | --- |
| `src/viya_cron/integration/connection/` | 共用 CAS session 的建立與關閉。 |
| `src/viya_cron/integration/config/` | 設定載入、驗證與資料模型。 |
| `src/viya_cron/integration/table/` | CAS 表格存取。 |
| `src/viya_cron/viya_job/` | SAS Viya Job 的獨立入口，透過 HTTPS 送出問題，核對答案與來源後回寫結果。 |
| `src/viya_cron/windows_llm/` | Windows LLM HTTPS 端點的獨立入口，查詢核准來源並回傳結構化答案。僅透過 MCP 查詢時，入口不載入 SWAT。 |

首個需要直連 CAS 的入口會一併加入 SWAT 依賴，並驗證 session 的建立與關閉。CAS 連線實作可參考 [E011 session 驗證紀錄](../../experiments/E011/README.md)。

`src/viya_cron/results_reader/` 在需要自建唯讀查閱程式時才新增。直接用 SAS Viya 查閱時，將操作方式記錄在本頁。

## 兩端的啟動方式與驗證步驟（待實作）

1. 啟動 Windows LLM HTTPS 端點，從 SAS Viya 環境確認端點可存取。
2. 在 SAS Viya 手動觸發 Viya Job，用 [固定問題範例](https-contract.md) 驗證 HTTPS 往返。
3. 核對結構化答案與來源。核對通過後，確認 Viya Job 的回寫結果。

兩端的實際啟動命令、端點設定與目標結果表會在 `python-implementation` 確認後補入。
