# 驗證摘要

## SAS Viya CAS 登入（E011）

| 驗收項目 | 結果與證據 |
|---|---|
| TC-01 鎖版與匯入 | 通過。macOS arm64 專用 venv 使用 CPython 3.12.12 與 SAS 官方原始碼發行的 SWAT 1.17.2。已核對套件來源、版本與匯入位置。 |
| TC-02 離線測試 | 通過。14 項測試涵蓋設定、TLS 邊界、隱藏輸入、session 證據及清理。 |
| TC-03 真實登入 | 2026-12-01 10:43:33（UTC+8）通過。指定服務的 HTTPS `55232` 建立新 CAS session，在同一 session 執行 `builtins.serverStatus()` 並取得 `severity == 0`，清理狀態為 `confirmed`。 |

E011 結論適用於本次實測的端點、CA PEM 和帳密認證方式。先前 HTTPS `443` 回傳 TLS 驗證碼 `20` 的結果保留在歷史紀錄。完整去識別終端輸出與各次診斷見 [E011 驗證紀錄](E011/README.md)。

PR #4 於 2026-12-01 合併至 `main`，合併 commit 為 `a659863`，驗收 tag 為 `swat-cas-login-v0.1.0`。 [PR #4](https://github.com/dawning-data-app/ollama-windows-poc/pull/4)

## Local Excel POC

| 實驗 | 已確認的結果與限制 |
|---|---|
| [E001](E001/README.md)、[E002](E002/README.md) | 官方 extension 的 session 邊界與檔案引用已觀察到，既有 backend 的側邊欄相容性已驗證。 |
| [E003](E003/README.md)、[E004](E004/README.md) | 首輪 Mac 隔離實驗無法判定，第二輪通過有限的隔離工具鏈驗證。完整 GUI E2E 仍待驗。 |
| [E005](E005/README.md)–[E009](E009/README.md) | 保留各輪自主 Excel 候選的失敗、限時未完成與未執行案例。E009 的 thinking 工具鏈前提成功，Mac 完整 Excel 驗收仍未達成。 |
| [E010](E010/README.md) | Windows 固定工具、程序樹和若干前置檢查已驗證。缺少核准的 OS 隔離政策，正式案例未執行，整體無法判定。 |
