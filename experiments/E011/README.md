# E011｜以本機 SWAT 驗證指定 SAS Viya CAS 登入

## 驗證什麼

驗證指定 SAS Viya CAS 是否接受本機 macOS arm64 上鎖定的 SWAT 1.17.2，以部署核准的帳號密碼及 CA 透過 HTTPS REST 建立新 session。設計日期為 2026-11-30。

## 為什麼

純 Python SWAT 原始碼支援 REST。真實服務的 TLS 信任、帳密認證及 CAS action 權限仍需實機驗證。結論用於判斷此部署是否適合採用這條連線路徑。 [SAS SWAT 安裝說明](https://github.com/sassoftware/python-swat#installation) [SAS Viya CAS Python 指南](https://documentation.sas.com/api/collections/pgmsascdc/v_053/docsets/caspg3/content/caspg3.pdf?locale=en)

## 成功與失敗判準

- 成功需要透過 SWAT 建立新 session，並在同一 session 取得 `builtins.serverStatus()` 的 `severity == 0`。另記 session 清理結果。
- 前置已核實且 CAS 明確拒絕 session 或 action 時為失敗。已嘗試但認證、TLS、網路或逾時使證據不足時為無法判定。未送出真實請求時為未執行。
- 從密碼輸入完成起最多 60 秒，預留 10 秒清理。遇到 HTTP 401／403 即停止。只在查明並修正可恢復的前置問題後人工重試一次。

## 環境與前置條件

使用原生 CPython 3.12.12、uv 0.9.2 及 `uv.lock` 中的 SAS 官方 SWAT 1.17.2 原始碼。`config/.env` 需要 `VIYA_CAS_URL`、`VIYA_CAS_AUTH=password`、`VIYA_CAS_USER` 及 `CAS_CLIENT_SSL_CA_LIST`。CA 路徑以輸入根目錄解析，實體 PEM 需位於該根目錄的 `security/pems/`。使用者已確認部署採 HTTPS 根路徑，URL 未帶埠號時使用 443。帶有部署前綴和埠號的 HTTPS URL 亦可使用。

| 欄位 | E011 實作契約 |
|---|---|
| In-Scope | feature worktree、鎖定的 SWAT 安裝、離線驗證、真實登入及清理、本機圖件、topic commit、push 與 Draft PR。 |
| Out-Of-Scope | dev worktree 實作、修改既有應用及部署、binary CAS、OAuth、merge 或 release。 |
| ReadOnly | 本機 `config/.env`、指定 CA PEM 與既有 repo 內容。 |
| Written | `README.md`、`pyproject.toml`、`uv.lock`、`cas_login.py`、`test_cas_login.py`、忽略的 `.venv/`，以及 repo 外本機圖件。 |
| Deleted | 無。 |
| Modify | E011 README 隨驗證更新。 |
| Goal | 使用鎖定 venv 登入指定 SAS Viya CAS，跑一次 `builtins.serverStatus()`。 |
| Non-Goal | 業務資料查寫、排程、效能測試與跨部署驗證。 |
| TestCase | TC-01 鎖版與匯入。TC-02 離線參數、TLS 邊界、終端與清理。TC-03 真實 CAS 驗收。 |

## 重現步驟

在 feature worktree 進入 E011。將 `E011_PYTHON` 設成原生 CPython 3.12.12 的絕對路徑。新環境應確認 `.venv` 路徑尚未存在。

```sh
cd experiments/E011
export UV_PROJECT_ENVIRONMENT="$PWD/.venv"
uv sync --locked --no-python-downloads --python "$E011_PYTHON" --no-dev --dry-run
uv sync --locked --no-python-downloads --python "$E011_PYTHON" --no-dev
.venv/bin/python -I -B -m unittest discover -s . -p test_cas_login.py -v
```

在本機可隱藏輸入的終端執行探針。`E011_LOCAL_INPUT_ROOT` 指向放有 `config/.env` 與 `security/pems/` 的 checkout 絕對路徑。密碼在終端提示後輸入。

```sh
.venv/bin/python -I -B cas_login.py --local-input-root "$E011_LOCAL_INPUT_ROOT"
```

## 是否成功

真實 CAS 實驗狀態為 **未執行**，驗收尚未完成。2026-11-30 的本機預檢已通過設定與 PEM 檢查，在 `hidden_terminal_required` 停止，未送出登入請求。

## 結果與證據

| 測項 | 結果 |
|---|---|
| TC-01 | 通過。SWAT 1.17.2 的版本、來源、模組及 distribution 路徑與專用 arm64 `.venv` 相符。SAS source archive SHA-256 為 `9b1209f327665e5812b77f7b91c9465cbbe7f8c2eb1cc8bf3a000b79a518c8de`。 |
| TC-02 | 通過。14 個標準庫 `unittest` 離線測試使用合成輸入及模擬 CAS 結果。真實本機設定的預檢通過至終端檢查。 |
| TC-03 | 未執行。待操作者在本機終端隱藏輸入密碼。尚無真實 session、action 或清理證據。 |

## 結論與限制

鎖定安裝、離線匯入與探針控制流程已有本機證據。指定 CAS 是否接受登入仍待 TC-03。取得同一個新 session 的成功 action 後，依實際清理結果更新紀錄。
