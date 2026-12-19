# Lumen’s Call Plus 增强包

Windows 版中文汉化与离线决斗 AI 强化，可单独启用或同时安装。

## 使用

1. 首次启动 Windows 桌面版游戏后**关闭游戏**。用 Git 克隆本仓库，或在 GitHub 选择 Code → Download ZIP 并完整解压。保留整个仓库目录和其中的备份。
2. 双击 `增强包.bat`，核对游戏路径和版本后选择：
   - `F` 一键安装三级汉化与 V5.1 强化 AI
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

### 内置 CPU

在敌方 CPU 设置中使用内置 CPU。V5.1 为六档敌人设置 128 次展开探索预算。Rust 初筛最多八条路线，最后两个名额优先保留不同起手。没有 Rust 时，Python 最多探索 24 条展开路线。普通搜索预算 5 秒，展开搜索预算 12 秒。AI 模块适配 0.2.2075 安装版，遇到不匹配的模块会停止安装。请保留游戏 sidecar 目录下的 AI 备份。

Python 用玩家当前手牌推演到玩家回合结束。对常规候选和入围路线，分别尝试原有打法、优先发动效果、优先召唤，保留完整推演中对 AI 最不利的结果。超时可能只完成部分分支。玩家牌库仍隐藏，模拟无法准确还原依赖检索和堆墓的全部展开。强制路线验证沿用原有流程。

V5.1 按剩余可用魔陷区评估占格代价，排除场地区和已封锁的格子。对停泊地、次元的裂缝、大宇宙、技能抽取这四张卡，场上已有生效副本时降低重复发动或盖放的优先级。胜局不扣分。连锁中消耗卡片与跳过同分时，优先保留卡片。

从 V4 或 V5 升级可直接选 `A`。状态菜单 `S` 显示安装版本。决斗时在 `host.log` 搜索 `AI V5.1: Python`，`compared` 是完成至少两条对手分支的任务数，`different` 是其中评分出现差异的任务数。

### 查找游戏与兼容性

启动器依次检查补丁上级目录、上次手动选择的位置、Windows 卸载注册表和常见安装目录。没有找到时会弹窗，请选择包含 `Lumens Call.exe` 的文件夹或其上一级安装目录。手动选择保存在补丁目录的 `game-path.txt`。有多个安装时，可将补丁文件夹放到目标游戏目录内优先识别。

当前参考版本为 0.2.2075。其他版本会显示提醒，版本号和资源目录检查无法保证所有翻译都兼容。应用和还原需要游戏目录写入权限。更换补丁目录前请先用原补丁还原，避免丢失备份。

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
├─ ai/                   V5.1 模拟搜索与手牌复核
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
└─ _work/                 临时文件（批量翻译的批次等），可删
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

还原（`R`）会把 `backup\` 里的原版文件放回去，并删除补丁添加的 `zh_hook.py`、`zh_data.json`、`zh-caps.js`、`zh-fix.css`。

## 数据来源

- 中文卡名、卡片效果、系统字符串：[mycard/ygopro-database](https://github.com/mycard/ygopro-database) `locales/zh-CN`
- 游戏内容、界面、主机文字：AI 翻译 + 人工修正，术语见 `translations/GLOSSARY.md`
