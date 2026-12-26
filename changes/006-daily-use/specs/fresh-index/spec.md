# fresh-index：delta spec

## ADDED Requirements

### IX-1 查之前先更新
- **WHEN** 服务已经开着，主人又做完一个新 session，然后有人问同一件事
- **THEN** 能找到这个新 session，中间没人跑过 `backread index`

### IX-2 更新不了要说
- **WHEN** session 文件夹读不了，但有一份旧索引
- **THEN** 用旧索引，并告诉主人它是什么时候的

### IX-3 只有一个保留期限
- **WHEN** 主人用 `--keep-days 3650` 建过索引，之后自动更新
- **THEN** 400 天前的 session 还在

### IX-4 两个同时更新不出错
- **WHEN** 后台服务和终端里的命令同时更新索引
- **THEN** 两边都成功，每个 session 只有一份
