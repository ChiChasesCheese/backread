# 006 每天能用：tasks

- [x] T1 读 thread，整理成一个问题。依赖：003。验证：`pytest -k TH_`
- [x] T2 查之前更新索引，保留期限只有一个。依赖：005。验证：`pytest -k IX_`
- [x] T3 不知道仓库时说不知道；只有一个在听。依赖：T2。验证：`pytest -k "BG_4 or BG_5"`
- [x] T4 `service install | status | remove`，token 的存法。依赖：T3。验证：`pytest -k BG_`
- [x] T5 在真的 macOS 和 systemd 上测 T4。依赖：T4。验证：CI 里的 `service` 任务
- [x] T6 每道调参题配一段 thread，三处各埋一个暗号，算到草稿为止。依赖：T1。验证：`pytest -k planted`
- [x] T7 用真模型跑 T6。依赖：T6。2026-12-23 在提交 a2dae68 上跑了一次，49 次调用，三个目标都达到：`docs/reports/check-threads.md`
- [ ] T8 在真的 Slack 里试一次。要主人建 app
