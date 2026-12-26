# background：delta spec

## ADDED Requirements

### BG-1 装上以后一直在
- **WHEN** 装好以后进程被杀掉
- **THEN** 一分钟左右自己回来；重新登录以后也在

### BG-2 token 不出现在别人看得到的地方
token MUST NOT 出现在服务的配置文件、任何命令的参数和日志里。

- **WHEN** 装好以后查看这三处
- **THEN** 都没有 token；如果存成文件，只有本人能读

### BG-3 一条命令拆干净
- **WHEN** 运行 `backread service remove`
- **THEN** 进程停了，配置文件和 token 都没了，索引还在，并告诉主人索引在哪

### BG-4 只有一个在听
- **WHEN** 服务开着，又在终端里运行 `backread slack`
- **THEN** 第二个退出，并说已经有一个在运行

### BG-5 不知道是哪个仓库，就说不知道
- **WHEN** 没有旧 session，也没有设默认仓库
- **THEN** 告诉主人，不去查启动时所在的文件夹

### BG-6 先验再装
- **WHEN** token 是错的、少一个权限，或者找不到 `claude`
- **THEN** 说清楚缺什么，什么都不装
