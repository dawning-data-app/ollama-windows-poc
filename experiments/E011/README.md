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

使用原生 CPython 3.12.12、uv 0.9.2 及 `uv.lock` 中的 SAS 官方 SWAT 1.17.2 原始碼。`config/.env` 需要 `VIYA_CAS_URL`、`VIYA_CAS_AUTH=password`、`VIYA_CAS_USER` 及 `CAS_CLIENT_SSL_CA_LIST`。CA 路徑以輸入根目錄解析，實體 PEM 需位於該根目錄的 `security/pems/`。本次驗收使用指定 CAS 的 HTTPS `55232` 與其對應 CA PEM。重現時請在 `VIYA_CAS_URL` 明確指定此埠號。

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

在本機可隱藏輸入的終端執行探針。`E011_LOCAL_INPUT_ROOT` 指向包含 `poc/viya-cron/config/.env` 與 `security/pems/` 的 checkout 絕對路徑。新設定可由 [範例檔](../../poc/viya-cron/config/.env.example) 建立。既有輸入目錄的 `config/.env` 仍優先讀取。密碼在終端提示後輸入。

```sh
.venv/bin/python -I -B cas_login.py --local-input-root "$E011_LOCAL_INPUT_ROOT"
```

## 是否成功

**TC-03 通過，E011 真實登入驗收完成。** 2026-12-01 10:43:33（UTC+8），操作者在 Mac 終端以 E011 的鎖定 venv 登入指定 CAS。探針建立新 session，在同一 session 執行 `builtins.serverStatus()` 取得 `severity == 0`，並確認 session 已清理。

## 結果與證據

| 測項 | 結果 |
|---|---|
| TC-01 | 通過。SWAT 1.17.2 的版本、來源、模組及 distribution 路徑與專用 arm64 `.venv` 相符。SAS source archive SHA-256 為 `9b1209f327665e5812b77f7b91c9465cbbe7f8c2eb1cc8bf3a000b79a518c8de`。 |
| TC-02 | 通過。14 個標準庫 `unittest` 離線測試使用合成輸入及模擬 CAS 結果。真實本機設定的預檢通過至終端檢查。 |
| TC-03 | 通過。HTTPS `55232` 上的新 CAS session、`serverStatus` 成功與 session 清理均有終端結果。 |

### TC-03 終端結果

以下欄位來自操作者在 Mac 終端的探針輸出，由側對話轉交。

```json
{
  "utc": "2026-12-01T02:43:33.686082+00:00",
  "python": "3.12.12",
  "swat": "1.17.2",
  "auth": "password",
  "session": "created",
  "action_severity": 0,
  "cleanup": "confirmed",
  "status": "success"
}
```

已唯讀確認目前本機設定使用 HTTPS `55232`，CA 解析至 `security/pems/` 內。側對話另回報此設定與前次測試使用同一主機名稱，且本機 CA PEM 與比對容器使用的下載檔 SHA-256 相同。容器測試也以 HTTPS 建立 session 並取得 `serverStatus` 的 `severity == 0`。

### HTTPS 443 歷史紀錄

- 2026-11-30 18:10（UTC+8），本機探針於 TLS 憑證驗證階段停止並回報 `tls_verification_failed`。未取得 CAS session 或 action 結果。對該埠號做不帶帳密的診斷得到驗證碼 `20`，當次結論為「無法判定」。
- 2026-11-30 18:28（UTC+8），改用當時的 `trustedcerts.pem` 預檢 HTTPS `443`，仍得到驗證碼 `20`。服務端只送出一張主機名稱相符的站台憑證，簽發者 `intca` 未由服務端提供，也未出現在選定的 PEM。另一本機 PEM 有同名簽發者，但其 Subject Key Identifier 與站台憑證的 Authority Key Identifier 不符，離線驗證也在站台憑證層失敗。此輪未送出 CAS 登入請求。

## 結論與限制

E011 已證實 macOS arm64 上的 CPython 3.12.12 與 SWAT 1.17.2，使用已驗證的 CA PEM，可透過指定 CAS 的 HTTPS `55232` 登入、執行狀態檢查並清理 session。結論適用於本次驗證的端點、CA 與帳密認證方式。HTTPS `443` 的 TLS 結果以歷史紀錄為準。
