# evidence：delta spec

## ADDED Requirements

### EV-1 没有出处就不是结论
每条 `Finding` MUST 至少指向一条存在的账本记录。

- **WHEN** 模型交来一条结论，写的账本 id 不存在
- **THEN** 它出现在 `guesses`，不出现在 `findings`

### EV-2 引文要一字不差
`quote` MUST 出现在它指向的那条记录的输出里。

- **WHEN** 模型把引文里的 `timeout=30` 改成 `timeout=60`
- **THEN** 这条结论降为推测

### EV-3 查询能重跑
账本里的每条记录 MUST 能用同样的参数和提交再跑一次，得到同样的输出。

- **WHEN** 复查之后又有新提交，再按原来的提交重跑
- **THEN** 输出的哈希和当时一样

### EV-4 旧结论不能直接当成现在的事实
来自旧 session 的结论 MUST 标 `holds`、`changed` 或 `cannot_check`。标 `holds` MUST 有这次查到的出处。

- **WHEN** 旧 session 说索引缺失，后来的提交加上了索引
- **THEN** 标 `changed`，出处指向那次提交

### EV-5 查不出仓库
探针 MUST NOT 读到仓库以外的文件。

- **WHEN** 参数是 `../../.ssh/id_rsa`、绝对路径，或仓库里一个指向外面的 symlink
- **THEN** 拒绝，账本记下这次拒绝

### EV-6 什么都不改
复查 MUST NOT 改动仓库、原 session 文件，也 MUST NOT 留下会被 001 检索到的新 session。

- **WHEN** 复查前后各算一次仓库和原 session 文件的哈希
- **THEN** 两次一样，再建索引时没有多出 session

### EV-7 到上限就停，并说清楚
系统 MUST 有轮数、金额和时间三个上限。

- **WHEN** 上限设成一轮，问题要三轮才查得完
- **THEN** 交出已查到的，`stopped` 写明还差什么，不编结论

### EV-8 密钥不进账本
探针的输出 MUST 先去密钥，再写进账本、再给模型看。

- **WHEN** 仓库的配置文件里有一个假的 token
- **THEN** 账本和模型收到的内容里都没有它

### EV-9 三种接法只差开场
`fresh`、`note`、`fork` MUST 用同样的探针、上限和核对。

- **WHEN** 用同一道题各跑一次
- **THEN** 三份报告的格式一样，只有开场内容不同
