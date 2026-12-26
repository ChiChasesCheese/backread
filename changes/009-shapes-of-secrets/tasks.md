# 009 认出更多样子的密钥：tasks

- [x] T1 对着 gitleaks 的清单补样子，再加「够长又够乱」。依赖：001。验证：`pytest -k "SK_1 or SK_2"`
- [x] T2 所有提示离开程序之前再遮一次。依赖：T1。验证：`pytest -k SK_3`
- [x] T3 规则变了，旧索引重遮，文件重写。依赖：T1。验证：`pytest -k SK_4`
- [x] T4 改之前和改之后各量一次，把真 session 那次试跑记进 `docs/runs`，只记数。依赖：T1
- [x] T5 没写过这段代码的另一个 AI session 评审：8 处，修了 7 处，1 处写进 README。依赖：T2、T3
