# 001 挑旧 session：tasks

每条做完，跑它的验证命令，通过才打勾。agent 说做完了不算。

- [x] T1 读 session 文件，只留人说的话、标题、最后回答。依赖：无。验证：`pytest -k PS_8`
- [x] T2 建 FTS5 索引，带时间和来源。依赖：T1。验证：`pytest -k "PS_1 or PS_6"`
- [x] T3 只搜标题的基线，跑出基线分数，填进 proposal。依赖：T2。验证：`backread eval --set evals/tune.json`
- [x] T4 按 session 合并，返回前三个和摘录。依赖：T2。验证：`pytest -k PS_4`
- [x] T5 适用性判断和四种结果。依赖：T4。验证：`pytest -k "PS_2 or PS_3 or PS_5"`
- [x] T6 注入测试。依赖：T5。验证：`pytest -k PS_7`
- [x] T7 在没见过的题上跑一次，写报告。规则版和模型判断版都跑了（2026-12-22）。依赖：T3、T5。验证：`docs/reports/pick-heldout-rules.md`、`docs/reports/pick-heldout-claude.md`
- [x] T9 说「没有」时附上最像的。依赖：T5。验证：`pytest -k PS_9`
- [x] T8 CI 检查：每个 PS 编号都有 test 引用。依赖：T1 起。验证：`python scripts/check_spec_ids.py`

每个版本在考试题上只跑一次。要改就回到调参集改，再换一批新题。
