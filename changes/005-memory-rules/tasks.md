# 005 记忆规则：tasks

- [x] T1 从索引里读回一个 session。依赖：001、002。验证：`pytest -k MR_1`
- [x] T2 三个文件的期限。依赖：003。验证：`pytest -k MR_2`
- [x] T3 `forget`。依赖：T1。验证：`pytest -k MR_3`
- [x] T4 权限。依赖：T2。验证：`pytest -k MR_4`
