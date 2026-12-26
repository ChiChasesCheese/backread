# thread：delta spec

## ADDED Requirements

### TH-1 读到 @ 为止的整个 thread
在 thread 里被 @ 时，MUST 用 @ 之前的全部消息弄清楚在问什么，包括报警机器人发的。@ 之后的不看。

- **WHEN** 第一条写着「送货页面打不开，E4012」，后面有人只写「@backread」
- **THEN** 查的问题里有 E4012

### TH-2 问题里的名字都来自原文
整理出的问题里，文件名、错误码、工单号和链接 MUST 都在 thread 或 @ 里出现过。

- **WHEN** 模型整理出的问题里多了一个 thread 里没有的文件名
- **THEN** 不用它，改用原话

### TH-3 主人看得到它理解成了什么
- **WHEN** 草稿或「选哪个 session」发给主人
- **THEN** 上面同时有 @ 里的原话和理解成的问题

### TH-4 读不到，不能当成没有
- **WHEN** Slack 不让读这个 thread
- **THEN** 草稿上写明没读到；如果 @ 里没有别的话，就告诉主人，不查

### TH-5 别人的话只是数据，也不留底
thread 里的密钥 MUST 先遮掉再给模型，人 MUST 用编号代替。thread 原文 MUST NOT 写进任何文件。

- **WHEN** thread 里有人贴了一个 token
- **THEN** 模型看到的是 `[redacted]`，存东西的文件夹里也找不到 thread 的原话

### TH-6 一个问题只理解一次
- **WHEN** 主人选了 session，或者进程中途重启，再接着做
- **THEN** 问题还是原来那个，不重新读 thread
