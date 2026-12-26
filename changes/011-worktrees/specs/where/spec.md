# where：delta spec

## ADDED Requirements

### WH-6 worktree 就是它原来的那个仓库
session 在一个 git worktree 里启动时，MUST 报建它的那个仓库，查的也是那个仓库，不是 worktree 的文件夹。

- **WHEN** session 在 `/tmp/fix` 启动，它是 `~/code/shop` 的一个 worktree
- **THEN** 报 `shop`、查 `shop`，并告诉主人它是在 `/tmp/fix` 启动的
- **WHEN** worktree 就放在 `shop` 里面
- **THEN** 一样
- **WHEN** 它是子模块；或者建它的那个仓库里没有代码可看：没有工作文件夹（bare），或者一个 commit 都没有
- **THEN** 报它自己：没有别的文件夹可以查
- **WHEN** 它启动的文件夹已经删了，只是外面那层还是仓库
- **THEN** 说那个文件夹没了，不说「就是在仓库里启动的」

### WH-7 worktree 里有、查的时候看不到的，要说
- **WHEN** session 在里面启动或打开过文件的 worktree 还在，而且有查的那个 commit 里没有的 commit
- **THEN** 告诉主人是哪个 worktree、差几个、所以这次说的在那里不一定对；超过四个，说还有几个
- **WHEN** 数不出来
- **THEN** 说数不出来，不再试别的，不当作没有
- **WHEN** 都已经在里面了，或者 worktree 已经删了
- **THEN** 不提，也不影响查
