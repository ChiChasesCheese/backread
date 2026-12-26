# secrets：delta spec

接着 001 的 PS-8「密钥不进索引」。

## ADDED Requirements

### SK-1 认得出常见的样子
gitleaks 里「看样子就能认」的密钥格式 MUST 大多能遮住。没列出来的，只要够长又够乱，也遮住。

- **WHEN** 有人在 session 里贴了一把 Google、GitLab、Hugging Face 或 npm 的密钥，旁边没写「key」这类字
- **THEN** 索引里只有 `[redacted]`

- **WHEN** 一行有几十万个字符
- **THEN** 遮一次的时间只跟长度成正比

- **WHEN** 旁边写着「密码：」「password」「Authorization: Basic」这类字，不管是中文、JSON 还是命令行
- **THEN** 后面的值被遮住，值的开头像代码也一样

### SK-2 查代码要用的不遮
- **WHEN** 文字里有提交号、校验和、机器名、工单号、列名 `pk_customer_account`，或者 `token = self.get_token()` 这样的代码
- **THEN** 原样留着

### SK-3 发给模型之前再遮一次
每一条提示 MUST 在离开程序的那个地方再遮一次，不管它是用什么拼起来的。

- **WHEN** 索引是旧规则建的，里面有一把没遮住的密钥
- **THEN** 发给模型的提示里没有它

- **WHEN** 模型原样引用它看到的话
- **THEN** 还对得上，那条结论不会因为多遮了一次而丢掉

### SK-4 规则变了，旧索引也重遮
- **WHEN** 遮密钥的规则比索引新，而那个 session 的文件已经被删掉
- **THEN** 下一次更新以后，索引里搜不到那把密钥，数据库文件里也没有；其它内容还在

- **WHEN** 旧版程序还在跑，又存进去新的内容；或者重遮到一半程序被杀掉
- **THEN** 再下一次更新会重新遮一遍
