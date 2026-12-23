# 从 Linux 自对弈到 Windows 游戏

## 训练范围

Linux 训练目录可以单独使用。首次构建需要访问 GitHub，下载固定版本的 [OCGCore](https://github.com/edo9300/ygopro-core)、其 Lua 子模块和 [CardScripts](https://github.com/ProjectIgnis/CardScripts)。具体版本见 build_linux.sh。遵循各上游项目的许可证，保留源码。无需复制 Windows 游戏、Python 宿主或玩家存档。构建完成后可以离线运行。

这是主要阶段行动选择的 REINFORCE 基线。两个席位共享一个策略，按合法菜单采样，赢家 +1、输家 −1、平局 0。选卡、连锁和战斗采用固定规则，尚无完整冒险模式、遗物、升级、原版搜索 AI 或 PPO。完整 Windows 对战器另见 play.py，两个环境的对手行为及卡片脚本可能不同。模型只影响使用 SearchAgent 的单人对单人 idle 菜单。

## 1. Linux 首次构建

使用 x86-64 Linux、Python 3.10+、Git、G++ 12+ 和 Bash。进入仓库的 training 目录。脚本会在 native 子目录编译 libocgcore.so 并运行两局检查。不会写入训练轨迹。源码用 C++17 编译，绑定在加载时检查 API 11.0。

```bash
cd training
python3 test_training.py
bash build_linux.sh
python3 native_play.py --pool all --games 16 --check
```

基础测试使用普通怪兽。混合测试使用玩家和内置卡组。检查 complete 与跳过原因。消息未实现、脚本报错、无胜负、重试失败和达到上限的对局不写入训练批次。跳过率会影响训练分布。即使构建检查通过，也要用固定卡组、种子和操作校验重要效果。

## 2. H800 训练与续训

在装有 CUDA 版 PyTorch 的环境执行以下命令。标准库 CPU 路径可以省略 --cuda 和第一行。两种路径每轮都会生成 JSON，使用同一组文件时二选一。

```bash
python3 -c 'import torch; print(torch.cuda.get_device_name(0))'
python3 rounds.py --workers 4 --games 16 --rounds 2 --cuda
python3 rounds.py --workers 4 --games 16 --rounds 1 --cuda --policy policy-2.json
```

每轮 4 个独立进程各尝试 16 局。偶数和相邻奇数局交换先手。可选 --pool saved、lost、enemy、basic 或 all。all 根据去重后的卡组均匀抽样，不含 basic。每轮结束用当前版本的决策与终局奖励做一次梯度更新。策略按动作类型、卡号、阶段、回合、手牌数、怪兽数和生命值比较打分。GPU 仅用于参数更新，当前线性模型很小，性能主要取决于 CPU 仿真。建议先做小批测试，观察超限率和内存。不要把训练速度或自对弈胜率当作实战水平。

模型和 data/v版本-*.json 已忽略。保留模型及对应轨迹以复现训练。每轮开始时如果已存在同版本轨迹或输出，程序会停止防止混批。中断后核查已有对局，使用 native_play.py --policy policy-2.json --start 64 --games 16 等命令补充未占用的编号，再运行 python3 update.py --policy policy-2.json --cuda。第 0 轮省略 --policy。更新器拒绝重复对局和策略指纹不一致的新格式文件。不要混用不同实验或旧格式轨迹。

## 3. Windows 加载模型

在 Windows 使用更新后的完整增强包，先安装汉化，关闭游戏。只需从训练机复制 policy-N.json。把它拖到 training/install_model.cmd，或在增强包根目录运行以下命令。示例假设模型放在 training 目录。

```powershell
python/python.exe -X utf8 training/install_model.py training/policy-2.json
```

重启游戏即可加载。部署器验证 JSON，在当前汉化目录放置 game_policy.py 与 lumens-policy.json。旧版汉化钩子首次修改前保留 zh_hook.before-rl.bak。没有改动游戏 EXE。多人、非主要阶段、无法区分的候选项及加载异常均回退。游戏更新或重新安装汉化后如目录变化，需重新部署。停用时关闭游戏并执行以下命令，随后重启。

```powershell
python/python.exe -X utf8 training/install_model.py --disable
```

部署接口只接受本版线性策略 JSON。不要把 PyTorch 检查点改名使用。未训练充分的模型可能降低游戏 AI 水平。

## 数据与验证

- cards.json.gz 包含 21,057 张卡的数值属性。decks.json.gz 包含 122 套内置、126 套通关、567 套失败卡组及 4 套基础测试卡组。只保留卡号及重复数量，按主卡和额外卡去重，不含名字、宇宙 ID 或存档。来自本地运行版本 14b2c45a3c9d5d93 和下载中的阶段性快照。没有 extra_deck 的快照按空额外卡组处理。
- 如需刷新数据，在 Windows 运行 export.py，再运行 sample10.cmd 或 resume.cmd，随后执行 snapshot.py。不要并行启动多个下载器。Linux 不需要执行此步骤。download.py 遇到限流会自动冷却并降低速率。
- Windows 本地已用 11.0 DLL 与本地脚本测试自对弈、CPU 权重更新、隔离宿主模型决策。Linux 源码构建、H800 CUDA 和游戏前台仍需实机验证。当前模型没有经过胜率评估。

## 后续方案

1. 用相同操作序列对照原宿主和开源核心，覆盖同步、超量、连接、连锁、数值选卡以及隐藏信息。记录未处理消息及失败率。
2. 固定单独的测试卡组、种子和换边顺序，比较原版、增强版和历史快照的胜率及决策延迟。
3. 从单步线性策略升级到卡牌嵌入与策略价值双头网络。扩展动作空间时保留合法动作掩码和席位可见信息。引入 PPO 前记录旧策略概率、价值、终止标志并按席位计算优势。
4. 对 H800 增加跨环境推理批处理，再实现与新网络匹配的 Windows 推理运行时。通过回归与强度评测后再选择默认策略。
