# ADR-002：没找到、没把握、检索坏了，是三件不同的事

- 状态：已采用
- 日期：2026-12-22

## 背景

很多检索接口只返回一个列表。空列表可能是真没有，也可能是索引坏了。下游分不清，就会把故障说成「以前没人查过」。

这个思路来自 [sdd-in-action](https://github.com/huangjia2019/sdd-in-action) 的 ADR-003：`CollectResult` 里，`items=[]` 加 `error=None` 是正常但没数据，`error` 不为空才是失败。

## 决定

挑 session 只返回四种结果之一：

| 结果 | 意思 | 下一步 |
|---|---|---|
| `picked` | 有一个过线 | 用它写短笔记 |
| `candidates` | 有像的，但没把握 | 把前三个和理由给人选 |
| `none` | 索引正常，确实没有 | 从零查，草稿里写明没有先例 |
| `failed` | 索引或查询出错 | 从零查，草稿里写明没能查旧记录 |

## 没选的

| 方案 | 为什么不选 |
|---|---|
| 总是返回最像的一个 | [slack-concierge 自己量的](https://github.com/tejasdc/slack-concierge/blob/446da0b153c751a09f546db828db523899b9a1ee/docs/plans/2026-10-07-session-search-by-meaning.md)：第一名只对 39.5%（200 个真实请求，189 个候选） |
| 抛异常表示失败 | 调用方容易吞掉，最后和 `none` 混在一起 |

## 代价

调用方要处理四个分支。用类型检查保证一个都没漏。
