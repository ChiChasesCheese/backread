# 003 草稿、批准、只发一次：tasks

- [x] T1 收件、草稿、待发三张表。依赖：无。验证：`pytest -k "DA_1 or DA_5 or DA_9"`
- [x] T2 由复查结果写草稿，删掉没有依据的句子。依赖：002。验证：`pytest -k "DA_4 or DA_8"`
- [x] T3 批准：哈希、主人、重查证据。依赖：T1。验证：`pytest -k "DA_2 or DA_3 or DA_7"`
- [x] T4 发送和恢复，每一步都杀一次。依赖：T1。验证：`pytest -k DA_6`
- [x] T5 终端版，走完整条链。依赖：T2、T3、T4。验证：`pytest -k terminal`
- [x] T6 Slack 版，对着假的 Slack 测。依赖：T5。验证：`pytest -k slack`
- [ ] T7 在真的 Slack workspace 里试一次。依赖：T6。要作者自己建一个 Slack app
