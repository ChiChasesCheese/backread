# 001 挑旧 session：design

## 流程

```mermaid
flowchart LR
  Q[问题] --> S[全文检索]
  S --> G[按 session 合并]
  G --> J{适不适用}
  J -- 过线 --> P[picked]
  J -- 有像的 --> C[candidates 前三个]
  J -- 都不像 --> N[none]
  S -- 出错 --> F[failed]
```

## 模块之间的约定

    PickResult
      outcome     picked | candidates | none | failed
      candidates  最多 3 个，picked 时恰好 1 个，none 和 failed 时为空
      error       只有 failed 时不为空
      index_age   索引最后更新时间
      note        模型判断失败、改用规则时，写明原因

    Candidate
      session_id, title, last_active
      excerpts    命中的原文，每段带位置和来源：人说的 | agent 说的
      reason      为什么适用，一句话
      superseded_by  被更新的 session 推翻时，指向那一个

## 关键决定

- 接法和结果类型见 ADR-001、ADR-002。
- **检索和判断分两步。** 检索只管找得全，判断只管敢不敢选。分开量，错在哪一步才看得出来。
- **索引什么：** 标题、人说的话、每次来回的最后回答。中间过程和工具输出不进索引。[slack-concierge 测过](https://github.com/tejasdc/slack-concierge/blob/446da0b153c751a09f546db828db523899b9a1ee/docs/plans/2026-10-07-session-search-by-meaning.md)，加入过程文字后第一名从 39.5% 降到 37.0%。在自己的调参题上，加进来是 50 对 53（共 67 题），差得太少，不值得存那么多。
- **规则版只认名字：** 问题里的工单号、错误码、函数名，只有一个 session 全都有，才自动选中。措辞像不算。
- **模型版要给原话：** 模型说「是」，必须附一句原文，代码核对它真的在那个 session 里，才算数。模型没有任何工具，只能在给它看的候选里选，出错就退回规则版，并写明。见 ADR-004。
- **同一个工单后来又查过：** 新的排前面，旧的标 `superseded_by`。没有共同工单号的纠正，要靠模型判断。
- **读不懂的文件：** 有文件没读懂又什么都没找到时，返回 `failed`，不说没有。

## 风险

| 风险 | 怎么办 |
|---|---|
| Claude Code 默认 30 天后删 session 原文 | 建索引时把摘录和笔记另存一份，004 里定保留规则 |
| session 文件格式是内部的，会变 | 读取只在一个模块里，格式不认识就返回 `failed`，不猜 |
| 编的题比真的简单 | README 写明；另给一个命令，让用户拿自己的 session 量 |
