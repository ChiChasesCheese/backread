# 008 说「没有」不是终点：tasks

这次的任务边做边记在 beads 里（ADR-007 的试验），这一页是做完以后从那里导出、再改成仓库的写法。

- [x] T1 store：把最像的几个存下来，用其中一个重新开始。依赖：003。验证：`pytest -k "CL_2 or CL_4"`
- [x] T2 look 和 flow：把最像的几个传下去，接住那一按。依赖：T1。验证：`pytest -k CL_1`
- [x] T3 Slack：每个最像的 session 一个按钮。依赖：T2。验证：`pytest tests/draft_approval/test_slack.py -k CL_`
- [x] T4 终端：输入数字就换成那个 session；`check` 和 `pick` 列出 id。依赖：T2。验证：`pytest -k "CL_ and terminal"`
- [x] T5 按下以后在每一步杀掉进程；「发送」和「换一个」同时按。依赖：T2。验证：`pytest -k CL_3`
- [x] T6 在调参题上量：对的那个在不在最像的两个里。依赖：无。58/67，所以还是两个
- [x] T7 做的时候发现的：新草稿一字不差时，旧的「发送」会把它发出去。依赖：T3。验证：`pytest -k CL_2`
- [x] T8 文档：README、slack.md、结果表。依赖：T3、T4、T6
- [x] T9 没写过这段代码的另一个 AI session 对着 spec 评审。依赖：T5、T7、T8。找到 8 条，都能重现，都改了：
  - 必须改：两个终端同时开着，一个会把另一个写的草稿当成自己的发出去。验证：`pytest -k "another_one or begun_before"`
  - 该改：新的一遍没查成时，草稿和选过的 session 都没了；有一个文件读不了，就不给最像的；旧版本存下的选项会被当成新的提议；旧按钮按了以后说法不对
  - 小事：最像的那个如果后来被推翻过，要写明；报告里加上「两个里有对的」这一行；proposal 里有两处说得太满
  - 没在这里改：Slack 拒收一条回复时，主人不会知道。003 就有的问题，放到 010
- [ ] T10 在真的 Slack 里按一次。和 006 T8 一起，要主人建 app
