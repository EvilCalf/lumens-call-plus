# Lumen’s Call Plus 增强包

Windows 版中文汉化与离线决斗 AI 强化，可单独启用或同时安装。

## 使用

1. 首次启动 Windows 桌面版游戏后**关闭游戏**。用 Git 克隆本仓库，或在 GitHub 选择 Code → Download ZIP 并完整解压。保留整个仓库目录和其中的备份。
2. 双击 `增强包.bat`，核对游戏路径和版本后选择：
   - `F` 一键安装三级汉化与 V6.6.16 强化 AI
   - `A` 单独安装强化 AI，`D` 还原 AI，`X` 全部还原
   - `1` 一级：卡名、卡片效果、系统提示
   - `2` 二级：一级 + 剧情、对话、遗物/诅咒/角色等游戏内容
   - `3` 三级：二级 + 界面文字、主机提示（推荐）
   - `I` 下载全部卡图（`cropped` / `small` / `full` 三种尺寸，包含当前内容中的未启用扩展卡；自动跳过已缓存，并从当前游戏内容读取卡片密码）
   - `R` 仅还原汉化
   - `S` 查看状态（游戏版本、在线更新目录、补丁是否已安装、翻译完成度）
   - `E` 提取英文文本，包括引擎的系统提示和卡库中的决斗效果选项
3. 启动游戏。

**游戏每次自动更新后都要重新打一次补丁**（更新会下载到新目录，新目录是未汉化的原版）。

不需要安装 Python：`python\` 里是自带的 Python 3.12。

### AI 对战观战器

双击 `观战器.bat`，在自动打开的本地网页中分别选择两套卡组和 AI，点击“开始对战”。需要游戏 0.2.2075 或 0.2.2079 的原版主机，或安装 AI 时保留的原版备份。无需先安装强化 AI，可以和正在运行的游戏共存。不读取存档，不改写游戏程序。

- 默认 A 先手，批量对战支持 1–100 局，每局种子加一并交换先手。支持内置敌方卡组或导入 YDK（主卡 5–60 张，额外至多 15 张，忽略副卡组）。仅使用卡表，使用通用 Boss 策略，未加载冒险遗物、专属剧情、卡片升级或专属对手脚本。
- 每方只选「原版 CPU」或「Mod 强化 AI」，没有观战专用搜索档位。各自用对应版本的游戏内默认预算和独立工作池，符合条件时启用 Rust 初筛。临时镜像不使用游戏本体的工作池；阵容和局面相同也不保证限时搜索逐步一致。
- 每一步显示做选择前的场面，下一步显示后续结果。点击卡片查看说明。评分为搜索候选分，并非胜率。自动选择、已规划步骤等可能没有评分。部分英文效果提示保留原文。
- “自动补图”默认开启。观战器优先使用游戏已有的卡图，缺图时按卡号从游戏使用的 YGOPRODeck 图源下载，保存到游戏数据目录的 `images/full`。下载期间或图片不可用时显示卡名。取消勾选可停止排队和后续下载，已发出的请求会继续完成。
- 暂停和播放倍速只影响回放，不影响 AI 搜索。切换局次查看各局记录，选“停止模拟”结束后台对战。记录只保留在本次观战服务内，开始新批次或退出后清空。点“导出”可下载当前局的回应序列和盘面，用 `arena/replay.py` 回放，用法和抽查文件相同。导出文件按引擎座位记录，不受网页显示时左右交换的影响；修改 `engine.py`、`seat.py`、AI 或游戏更新后，旧的导出文件不再能回放。关闭网页不会停止服务，在启动窗口按 Ctrl+C 退出。

### 内置 CPU

[AI 后续计划与验收标准](ai/ROADMAP.md)

V7.5 针对 Windows 安装版 0.2.2075 和 0.2.2079 的匹配主机，可在敌方 CPU 设置中使用。不匹配的主机不会被改写。请保留游戏 sidecar 目录的原版 AI 备份 `ygo-host.pre-ai.bak`。游戏更新会清空该目录，更新后重新选 `A` 即可重建。已识别的旧版可直接选 `A` 升级，`S` 查看版本，`D` 还原。

AI 默认按 Windows 检测到的物理核心数设置工作进程上限，最多 6 个，检测失败时上限为 4。实际进程数还受逻辑核数和可用内存限制，低内存时只用 1 个。通常无需手动配置。

要手动调整，在 Windows 命令提示符执行 `set "LUMENS_AI_WORKERS=4"`，再从同一窗口启动游戏。有效值为 1 到 8，其他值使用自动模式。完全退出游戏后执行 `set "LUMENS_AI_WORKERS="` 再启动即可恢复自动模式。

在补丁目录运行 `python\python.exe -B -X utf8 arena\check_native.py --pool --workers 4 6 8`，使用独立副本逐档比较固定工作量吞吐、CPU 占用和混合搜索时间。`startup_and_warmup_ms` 包含预热任务，`cpu_cores` 是模拟子进程平均占用的逻辑核数，`hybrid` 的首轮包含首次调用开销。

- **效果和合法动作：** 安装时从本地 Lua 脚本和卡库生成 `sidecar/_internal/lumens-plus-effects-v6.json.z`。强化评分和解场先验使用 Lua 索引，不回退英文卡文；未识别的效果仍由引擎模拟实际发动、结算和收益。在 `host.log` 搜索 `Lua index` 可确认加载数量。
- **模拟范围**　原生初筛、Python 回放和复验都在当前回合结束，保留结束阶段效果与同回合连锁。对手回合收到应答提示时，只比较该回合余下的操作。
- **先攻做场**　手牌和后场没有按张数加分。手牌或盖卡需要有能在对方回合发挥作用的已识别效果才计入阻抗。用同一份手牌和生命值预算挑选可同时保留的应对。覆盖相同窗口的应对叠加时收益更低。识别到的祭品、种族和墓地目标条件也影响估值。
- **后续突破**　我方从第 2 回合起优先探索当回合获胜。其余走法综合比较对手的生命值损失、怪兽和后场。对方每少 1 LP 加 1 分，实际回血从终场血量中剔除。每少一张后场加 350 分，每少一只怪兽加 500 分及其有效攻守的 35%。怪兽的可用阻抗、封锁和保护复用先攻做场的估值。突破成绩相同时，实际效果抽牌、我方生命值、有效阻抗、挡刀怪兽、可用续航和已识别的盖放烧血陷阱可用于区分路线。一般的盖怪只在我方低血量或对手场攻达到斩杀线时计入挡刀价值。模拟战破未公开的盖怪时，对这次解场的收益小幅折减。
- **对方回合防守**　先看引擎判定的当回合胜负。双方都能存活时，先压制对手展开，再保住我方怪兽和场上可用阻抗，最后比较我方剩余生命值。压制展开会看对手实际成功的召唤、检索、效果抽牌和堆墓，以及结算后的怪兽、封锁和可用效果。对方结束阶段结算完即停止。
- **生命值资源**　对方回血本身不扣分，我方回血加分。支付生命值后仍至少有 1500 LP 时，支付本身不扣分。实际剩余 LP 低于 1500 时，越低越不利。胜负和发动条件始终使用引擎中的真实生命值。
- **分支复查**　不同首招轮流分配探索名额，优先比较攻击目标、连锁、素材和效果确认等会改变路线的选择。先筛最多 12 条路线，有改善时最多再加 6 条分支。更好的路线要用原样本复验，之后仅沿用样本一致且仍符合实际菜单的续招。
- **特殊胜利**　游戏引擎判定的特殊胜利与战斗斩杀具有同等优先级。黑暗大法师会探索检索缺件与抽牌，部件进度在突破模式中只用于打破普通场面分的平局。
- **路线延续**　组合搜索复查相同走法和抽样。连续操作只在局面、阶段和选项仍匹配时才保留。候选分用于排序，不能当作胜率。
- **预算与信息范围：** 普通首招候选上限为 36 个；组合探索最多生成 192 个模拟任务，Rust 分批初筛后最多送 12 条路线给 Python 回放。实际完成数取决于局面和剩余时间，后续批次超时不会丢掉已返回的路线。单次决策共用 30 秒的搜索截止时间，提前搜完就会出招；正在结算的模拟和引擎开销可能使实际耗时超过 30 秒。部分 Python 回放使用对手手牌和在场玩家的主牌库构成，不等同于只依据公开信息。
- **日志**　在 `host.log` 搜索 `AI: candidates` 和 `AI: choice`，通过相同请求编号对照候选分与最终动作。`AI: branch improved` 记录通过复验的替代路线。

### 查找游戏与兼容性

启动器依次检查补丁上级目录、上次手动选择的位置、Windows 卸载注册表和常见安装目录。没有找到时会弹窗，请选择包含 `Lumens Call.exe` 的文件夹或其上一级安装目录。手动选择保存在补丁目录的 `game-path.txt`。有多个安装时，可将补丁文件夹放到目标游戏目录内优先识别。

当前参考版本为 0.2.2079。其他版本会显示提醒，版本号和资源目录检查无法保证所有翻译都兼容。应用和还原需要游戏目录写入权限。更换补丁目录前请先用原补丁还原，避免丢失备份。

## AI 开发与验证

在仓库根目录运行以下命令。需要匹配的本机游戏资源及原版主机或 AI 备份；工具使用临时镜像，不改写已安装的游戏。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ai/test.ps1
.\python\python.exe -B -X utf8 arena/smoke.py
.\python\python.exe -B -X utf8 arena/smoke.py --stop
.\python\python.exe -B -X utf8 arena/smoke.py --quant
.\python\python.exe -B -X utf8 arena/check_native.py
.\python\python.exe -B -X utf8 arena/check_native.py --pool
.\python\python.exe -B -X utf8 arena/compare.py --max-jobs 12
.\python\python.exe -B -X utf8 arena/perf_search.py --decisions 16 --jobs 12
```

- `ai/test.ps1` 重建并验证封包，在独立进程中用实际引擎测试。`smoke.py` 检查游戏内搜索配置的混合版本完赛；`--stop` 检查停止、工作进程清理及重开；`--quant` 验证超级量子开局的合法选招，并报告 Rust 可用路线和是否动用额外牌组。限时内 Rust 返回空结果时可由 Python 继续；若要严格检查这次开局是否收到 Rust 路线，可加 `--require-native`。
- `check_native.py` 在同一个提示验证真实 Rust 初筛、关闭 Rust、模拟 Rust 空返回三条路径；`--pool` 用临时 sidecar 副本检查生产 `PipeExecutor` 的独立 worker 和 Rust 初筛。它们是搜索路径冒烟，不是游戏界面的端到端延迟测量。
- `compare.py` 从 Git 重建 V6.5.1 基准，在相同操作前缀和效果索引上对比选择和评分。需包含基准提交的 Git 历史，也可用 `--revision` 指定提交。`--tactics` 切换战术对阵，`--wall-clock` 使用实际时限。
- `perf_search.py` 先按固定任务量记录短局前缀，再在同一前缀上测实际时限，报告候选完成数、决策时延和分段耗时，不用来衡量胜率。

配对联赛使用游戏的内置卡组；每个对阵按同一种子交换先手和 AI 版本分配。先用少量对局验证配置，再决定是否移除 `--limit` 跑整批。

镜像测试用 `--mirrors 10` 从内置卡组抽出 10 副牌，每副牌让两版 AI 使用相同卡表，沿用同一个发牌种子交换先后手，共 20 局。例如：

```powershell
.\python\python.exe -B -X utf8 arena/league.py _work/league/mirrors.sqlite --mirrors 10 --seed 42 --baseline original --speed normal --max-jobs 48 --workers 6 --timeout 600
```

这里的固定工作量用于对照决策效果，成绩对应观战器的 Python 模拟配置。延迟不能当作游戏客户端的实际延迟。

```powershell
.\python\python.exe -B -X utf8 arena/league.py _work/league/check.sqlite --baseline c759a50 --speed normal --workers 1 --limit 4
.\python\python.exe -B -X utf8 arena/league.py _work/league/check.sqlite --report
.\python\python.exe -B -X utf8 arena/audit.py _work/league/check.sqlite _work/league/audit --random 2 --risk 1
.\python\python.exe -B -X utf8 arena/replay.py _work/league/audit/000-000-00.json --step 40
```

命令行基准的 `--speed` 是开发测试参数，不用于网页观战。`--workers` 只控制联赛同时运行的局数，每局候选仍串行。相同代码、资源和配置可续跑；变更后另开数据库，旧库仍可用 `--report` 只读查看。抽查用匹配配置重打随机和高风险样本，导出操作、决策来源、合法选项与评分供复核，不改原赛果，也不保证复现限时对局的走法。

每步记录 `limit`，表示搜索被什么截止：`deadline` 是单步时限到了，`budget` 是固定工作量用完，空值是提前搜完。回退出招另记 `reason`：`single_option` 只有一个选项，`not_searched` 没有发起模拟，`no_result` 模拟全部没有结果，`no_score` 有结果但没有可用评分，或者是上面两种截止原因。联赛报告的 `limits` 按候选和基准分别汇总这些次数。抽查会标记 `no_result`、`no_score` 和 `deadline` 这三种回退。

抽查导出后会按记录的回应重走一遍，前缀内的步骤不搜索，逐步核对决策前的回合、阶段、连锁和双方各区域。全部一致时 `exact_replay` 为 `true`；否则 `divergence` 记下第一个不一致的步骤和区域（例如 `sides[0].hand`），之后不再比较。`replay.py` 可单独回放一份抽查文件，`--step` 只走到指定步骤，`--tamper 12=[0]` 先替换第 12 步的回应，用于确认错误局面会被拒绝。不一致时退出码为 1。抽查和回放都要求卡组、核心、卡库、AI 和对战脚本与联赛数据库一致；修改 `engine.py` 或 `seat.py` 后需要重跑联赛。

`arena/cases/` 保存四个可重复到达的决策点：相剑取消同调素材（`swordsoul_cancel`）、海皇检索加手后可以通常召唤（`atlantean_summon`）、冰水从卡组检索（`icejade_search`）、星圣在主要阶段 2 可以超量召唤（`tellarknight_xyz`）。每个文件只保存到该决策点为止的回应和盘面，对手固定为青眼，使用固定工作量。`arena/cases.py` 不带参数时逐个回放并核对盘面，任何一个不一致都会返回 1。这项检查不比较 AI 版本，所以改 AI 后照样可以跑，引擎、卡片脚本或游戏更新导致不一致时，需要重新生成。`--find` 按种子 1 起搜索并重写全部用例，`--find icejade_search` 只重写一个，`--seeds` 设置最多搜索的种子数。

用参考路线复盘时，`--route` 接收按我方提示出现顺序排列的选择。每步记录完整选项列表和从 0 开始的选项编号，也可指定提示类型。工具会在同一副牌上分别运行自然搜索和参考路线，在当前回合结束时停止。输出首次分歧与参考动作当时可见的分数。加 `--detail` 可以检查各样本实际走过的路线和分项，区分低评分和续招走偏。没有评分证据时只能确认该动作未出现在记录的评分里。

```powershell
.\python\python.exe -B -X utf8 arena/branches.py arena/cases/swordsoul_cancel.json --route arena/reference_routes/swordsoul_material.json --detail
```

同局面分支复盘（在补丁目录运行）：

```powershell
.\python\python.exe -B -X utf8 arena\branches.py arena\cases\tellarknight_xyz.json --options 8 0 --detail
```

默认从用例指定步开始，也可用 `--step 46` 选择其他已记录的 `idle` 或 `battle` 单选菜单。原操作总是先跑，`--options` 指定从 0 开始的备选序号，省略时跑全部选项。只固定首招，后续由双方重新决定，直到分出胜负或对手回合结束。`--jobs` 默认每次决策最多 12 个模拟任务，`--timeout` 默认每条路线 180 秒。

`--detail` 包含实际响应和后续操作的候选分，强制首招没有搜索分。`open` 表示到观察终点仍未决出胜负，`inconclusive` 表示没有证据认定原操作错了，`incomplete` 表示分支缺失或失败（退出码 1）。只比较同一副发牌，不代表其他抽牌样本的胜率。

## 工作原理

| 部分 | 位置 | 做法 |
|---|---|---|
| 主机发给画面的文字 | `%LOCALAPPDATA%\ygo-tt-rogue\updates\<版本>\py\ygo_host\` | 在 `server.py` 末尾加载 `zh_hook.py`，拦截发往画面的消息和 `/api/cards`，按词典替换（本地画面走 `Connection.send`，联机客人走 `PeerLink.send`，两者都拦） |
| 界面脚本 | `...\tree\client\dist\assets\*.js`（以及 `runtime\<id>\` 的同名文件） | 直接替换脚本里的英文字符串 |
| 卡片类型/种族/属性 | 同上 | 在界面拼字的函数外包一层 `globalThis.__zhcap`，由 `zh-caps.js` 查表 |
| 样式修正 | `dist\zh-fix.css` | 中文在窄标签里不换行等 |

没有在线更新目录时，补丁会尝试给 Windows 安装版主机 `resources\sidecar\ygo-host.exe` 加载同一个翻译钩子。补丁会保留原版程序，菜单 `R` 可还原。安装版主机会在首次启动时通知客户端清除旧界面缓存。

### 翻译怎么匹配

主机钩子（`lumens_zh/zh_hook.py`）对每段文字依次尝试：

1. 卡名表、整句表完全匹配
2. 多行文本（强化后的卡片效果）：先找原卡效果，再逐行翻译强化说明
3. 单行：句式模板（`Gives {p0} {p1} ATK…`）、"强化词 + 卡名"组合、拆段（`卡名：效果`、多句、逗号列表），取**剩下英文最少**的结果

带 `id`、`kind`、`type` 等字段名的值不翻译（见 `patch.py` 的 `SKIP_KEYS`）。界面代码里拿来做比较的文字（`x === "Cancel"`）两边都不翻，避免改坏逻辑。

译好的中文里如果还留着英文卡名或字段名，打补丁时会再处理一遍：引号里对不上的字段/系列名先查 `fields.json`，换成 `「中文名」`；然后是英文卡名——对得上 MyCard 卡片库的换成 `「中文卡名」`。一段英文里只要还有不认识的单词（`T.G. Beast`），整段就保留英文，免得把长名字切成两半。

## 文件

```
lumens-call-plus/
├─ 增强包.bat           菜单
├─ ai/                   模拟搜索与手牌复核
├─ arena/                观战器、配对联赛、抽查与性能基准
├─ patch.py               apply / restore / extract / status
├─ python/                自带 Python
├─ data/                  MyCard 中文卡片库 zh-cards.cdb（打补丁时自动从 GitHub 更新）
├─ backup/                被改动文件的原版（还原用，勿删）
├─ lumens_zh/             补丁代码
│  ├─ zh_hook.py          装进游戏主机的翻译钩子
│  ├─ jspatch.py / jslex.py  界面脚本替换
│  ├─ dicts.py            卡片库对照、卡名替换
│  ├─ tables.py           翻译表读写
│  ├─ pyextract.py        提取主机 Python 源码里的文字
│  └─ zhdb.py             MyCard 卡片库更新
├─ tools/
│  ├─ batches.py          批量翻译辅助（split / check / merge）
│  ├─ check_js.mjs        界面脚本语法检查
│  └─ node.exe            给 check_js.mjs 用的 Node.js
├─ translations/          翻译表（见下）
└─ _work/                 译表维护脚本、生成报告、批次和联赛数据（不要整目录删除）
```

### 翻译表 `translations/`

| 文件 | 内容 | 级别 |
|---|---|---|
| `content/<类别>.json` | 游戏内容：对话、剧情、遗物、卡片标签等，按游戏内容文件分类 | 2 |
| `ui.json` | 界面脚本里的文字，`{0}` `{1}` 是游戏填的值 | 3 |
| `host.json` | 主机 Python 代码里的文字，`{p0}` `{p1}` 是游戏填的值 | 3 |
| `effects.json` | 卡库中的决斗效果选项，按英文排序。已由卡库或其他译表覆盖的选项会跳过，已完成的人工译文会保留 | 1 起 |
| `system.json` | 引擎的系统提示、选项按钮、指示物和胜利原因，键为英文原文。格式化参数在译文中写为 `{p0}`、`{p1}` 等 | 1 起 |
| `common.json` | **手工修正表，优先级最高**，覆盖以上所有表 | 1 起 |
| `fields.json` | 卡片字段/系列名：译文里引号（`「」` `""` `“”`）包住的英文按此换成中文，如 `"Arcana Force"` → `「秘仪之力」`，使用现有 MyCard 体系译名 | 1 起 |
| `archetypes.json` | 卡片资料里的系列名补充译表，优先于 `fields.json` 中的同一原文 | 1 起 |
| `names.json` | 历史补充译名表，翻译维护工具参考用 | — |
| `enums.json` | 卡片类型、种族、属性 | 1 起 |
| `words.json` | 强化名中多词的、或被代码比较而不能进其他表的 | 1 起 |
| `GLOSSARY.md` | 术语表（翻译时遵守） | — |
| `NAME_INDEX.md` | 名称对照与对齐报告：由 `_work/name_index.py` 按需生成，用完可删除 | — |
| `_misses.jsonl` | 游戏运行中漏译的原文。决斗效果选项和发动确认也会记录含英文词的结果。翻译完成后删除；应用补丁时也会清理旧记录 | — |
| `content/_unused.json` | 游戏已删除文本的旧译文（文本加回来时自动恢复） | — |

格式都是 `{"英文原文": "中文"}`。译文留空表示未翻译。占位符必须保留（可调整顺序）；只表示英文复数 "s" 的占位符（如 `card{1}`）可以省略。

**改了翻译表后要重新打补丁（选 3）才生效。**

## 游戏更新后的流程

1. 关闭游戏，在 `增强包.bat` 选 `E`。新英文条目以空译文加入翻译表，屏幕显示每类新增数量。
2. 翻译新增条目。决斗效果选项的卡名、卡号、数据库和槽位见 `_work/effect_sources.jsonl`，可用原文检索。
3. 选 `3` 打补丁。
4. 进游戏抽查，看 `translations/_misses.jsonl` 有没有新记录。

### 补充运行中发现的漏译

每次自动应用补丁前，先检查 `translations/_misses.jsonl`，将其中需要翻译的漏译一并处理；不要让应用补丁时的自动清理丢失尚未处理的记录。效果选项写入 `effects.json`，强化描述写入 `content/upgrades.json`，其他文本按所属表写入。确认条目都已处理后，删除 `_misses.jsonl`，再选 `3` 重新应用补丁。游戏重启后，新漏译会重新写入该文件。

### 批量翻译

```
python\python.exe tools\batches.py split ui 12000 A      切出未翻译条目 → _work/batches/ui_A00.json …
python\python.exe tools\batches.py split effects 12000 A 切出未翻译的决斗效果选项 → _work/batches/effects_A00.json …
python\python.exe tools\batches.py check                 每批完成了多少
python\python.exe tools\batches.py merge                 把 _work/batches/*.out.json 写回翻译表
```

每批是 JSON 数组；译者产出 `<批名>_a.out.json`、`_b.out.json` …（`{"英文": "中文"}`，每个文件 < 6KB）。
用 AI 翻译时：让它先读 `GLOSSARY.md`，卡名保留英文（补丁会自动换成「中文卡名」），用 PowerShell `[IO.File]::WriteAllText(..., UTF8Encoding($false))` 写文件，写完跑 `check`。

### 译名与界面维护

在仓库根目录用 `.\python\python.exe -B -X utf8 _work/<脚本>` 运行。会写回译表的命令请先查看报告或预览，再检查 Git 差异。

- 系列名：`fields_from_desc.py` 按卡号对照英文卡文和 MyCard 中文卡文生成候选，`--write` 才回写；`align_names.py --report` 审查卡名和系列名，加 `--partial` 再检查上下文可唯一确定的英文简称。`name_index.py` 生成完整对照。
- 批量回写：如需在翻译表里固化补丁原本会自动完成的替换，依次运行 `bake_fields.py`、`bake_game_cards.py`、`bake_names.py`、`bake_series.py`。首尾两个脚本可加 `--dry`。`short_names.py <表名>` 生成简称候选，审阅 TSV 后用 `--apply <表名>` 写回。
- 诊断：`check_misses.py` 用当前译表重放漏译日志；`find_mojibake.py` 报告疑似 GBK 误解码；`scan_quoted_en.py` 检查引号中的英文；`probe_names.py <英文名>` 查询卡名（`--text` 按卡文查询）。`host_strings.py <文件.py>` 可检查主机源码字符串。
- 界面与通用表：`js_probe.py <脚本名前缀> <片段>` 只在内存中试替换；`js_check.py` 把待检查脚本生成到 `_work/_jscheck`，可作为下方 `check_js.mjs` 的输入。`common_homes.py` 检查 `common.json` 和其他译表的重复项，`clean_common.py --dry` 预览搬回所属译表的条目。

## 检查清单

打完补丁后：

- [ ] 补丁输出没有报错，"主机翻译：卡名 …，文本 …，模板 …" 一行出现
- [ ] 游戏能正常启动到主菜单（白屏/黑屏 → 先选 `R` 还原，再反馈）
- [ ] `%LOCALAPPDATA%\ygo-tt-rogue\logs\host.log` 里有 `zh-patch: N texts, … card names` 且没有 `zh-patch could not start`
- [ ] 抽查：主菜单、地图图例、卡片详情（类型行、效果文本、强化名）、决斗中的效果选项、首领作弊提示、商店、悬赏
- [ ] 联机抽查：让客人加入后看卡名、卡片效果、剧情提示是否中文（客人用网页邀请链接时，只有静态按钮/菜单仍是英文）
- [ ] 合并译文后扫一遍乱码（见下）

开发时的额外检查：

```
# 界面脚本语法
tools\node.exe --experimental-vm-modules --no-warnings tools\check_js.mjs "%LOCALAPPDATA%\ygo-tt-rogue\updates\<版本>\tree\client\dist\assets"

# 翻译表里的乱码（U+FFFD）
python\python.exe -c "import sys;sys.path.insert(0,'.');from lumens_zh import tables;[print(n,k) for n in ('ui','host','content') for k,v in tables.load(n).items() if '\ufffd' in v]"
```

## 已知限制

- **网页邀请链接**：邀请链接打开的是官方托管的网页版客户端（`ygo-tt-guest.lumenscall.workers.dev`），它的界面脚本本机改不到，按钮/菜单等静态文字仍是英文；游戏内容（卡名、卡片效果、剧情、提示）由主机的补丁翻译，仍是中文。想让对方界面也全中文：让对方用桌面版，在大厅点“加入好友”，粘贴邀请链接或输入房间码——这样用的是对方本机已汉化的客户端。
- **联机的客人**：翻译发生在**主机**的进程里，所以只要主机装了补丁，客人的卡名/效果/剧情就是中文。客人自己装不装补丁只影响他自己的单人和本地界面。
- **卡图**：印刷卡图上的英文是图片，改不了。可在游戏设置里把卡片样式换成游戏自绘的卡面。
- **效果选项**：决斗系统提示按英文原文查 `system.json`，选项 ID 和顺序由游戏引擎决定。新提示可以通过菜单 `E` 提取后补译。卡片自带的效果选项优先查 `effects.json`，卡库中通过效果条数及语义校验的条目也可提供译文。
- **新卡**：MyCard 中文库还没收录的卡，卡名和效果是英文。
- **游戏临时拼接的句子**：大部分能拆开翻，少数仍会半中半英；看 `_misses.jsonl` 补 `common.json`。
- **被代码比较的文字**（如 "Cancel"）保持英文，否则会改坏界面逻辑。
- **"Read the Card"等依赖英文卡文的玩法**：游戏内部仍用英文判断，不受影响；但显示给你的卡是中文。

## 问题排查

| 现象 | 处理 |
|---|---|
| 打补丁提示"游戏正在运行" | 完全退出游戏（任务管理器里没有 `ygo-host.exe`） |
| 打完补丁还是英文 | 看 `S` 的在线更新目录是不是游戏正在用的；游戏是否刚更新过（重新打一次） |
| 某处翻译不对 | 在 `common.json` 加一条 `"英文原文": "正确译文"`，重新打补丁 |
| 卡片库下载失败 | 不影响，自动用 `data\` 里的本地版本 |
| 游戏打不开 | `R` 还原；仍不行就删除 `%LOCALAPPDATA%\ygo-tt-rogue\updates\` 下当前版本目录让游戏重新下载 |

还原（`R`）会把 `backup\` 里的原版文件放回去，并删除补丁添加的 `zh_hook.py`、`zh_data.json`、`zh-caps.js`、`zh-fix.css`。游戏更新后再打补丁，会自动删除已不存在的旧版本目录的备份；找不到游戏数据目录时不删除。

## 数据来源

- 中文卡名、卡片效果、系统字符串：[mycard/ygopro-database](https://github.com/mycard/ygopro-database) `locales/zh-CN`
- 游戏内容、界面、主机文字：AI 翻译 + 人工修正，术语见 `translations/GLOSSARY.md`
