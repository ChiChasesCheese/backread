# 003 草稿、批准、只发一次：design

## 流程

```mermaid
flowchart LR
  E[Slack 事件] -->|先存再确认收到| I[(收件)]
  I --> R[挑 session，复查]
  R --> D[(草稿，等着)]
  D -->|私下给主人看| H{主人}
  H -->|改| D
  H -->|不要| X[丢掉]
  H -->|发送| V{证据还在吗}
  V -->|变了| D
  V -->|还在| O[(待发)]
  O --> S[发一次]
```

等待是表里的一行，不是一个活着的进程。

## 一份草稿

    Draft
      id, version        改一次加一版，旧版作废
      destination        发到哪：channel 和 thread
      text               要发的全文
      digest             发到哪加全文的哈希，批准时带回来
      evidence           用到的每条查询和原文，发之前再查一遍
      state              waiting | sent_out | dropped | stale

草稿由模型写，但按句子交：每句说明依据复查结果里的哪一条。没有依据的句子，代码直接删掉。

## 待发

    Outbox
      key                草稿 id，发的时候带在消息里
      state              pending -> sending -> sent | refused | unknown
      receipt            对方给的消息 id

进程死在 `sending`，就不知道发没发出去。恢复时先去原 thread 里找带同一个 key 的消息：找到就记成 `sent`，没找到才再发。

## 接口

    Channel
      show(draft)                 私下给主人看
      post(destination, text, key) -> receipt
      find(destination, key) -> receipt | None

Slack 和终端各实现一份。核心不知道 Slack 是什么。

## 关键决定

- **批准的是哈希，不是草稿 id。** 按钮上带着当时那一版的哈希。草稿改过，旧按钮就失效。
- **先存再确认。** Slack 收不到确认会重发，存下事件 id 就能认出重复的。
- **只有一个进程能发。** 用文件锁，不用租约。一个人一台电脑，够了（ADR-003）。
- **链接只能来自证据。** 模型写的句子里有证据中没有的网址，整句删掉。Slack 的链接预览也关掉，因为光是预览就能把数据带出去。

## 风险

| 风险 | 怎么办 |
|---|---|
| Slack 刚收下消息，马上去找却还没显示 | 恢复前等几秒；仍有极小的可能发两次，写进 README |
| 主人不看就点 | 全文、来源和发到哪放在同一屏，只在这一处要人点 |
| 批准时已经隔了一周 | 发之前把证据重查一遍，变了就不发 |
