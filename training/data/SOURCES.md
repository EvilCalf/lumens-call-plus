# 卡库与脚本

快照取自 Lumen’s Call 本机安装，运行时版本为 14b2c45a3c9d5d93。目录保留游戏使用的文件名、层级和字节内容，游戏升级不会自动同步此副本。

- BabelCDB/cards.cdb 是主库。另有 9 个扩展库。[ProjectIgnis/BabelCDB](https://github.com/ProjectIgnis/BabelCDB/tree/5c5cab70ee98419c79103cf903aba08bcc5f9890) 的基础版本见 .commit，补充库的 SHA-256 见 .newer-cdbs.json。游戏第三方说明未列出卡库再分发许可，公开分发前请核实。
- CardScripts 是 Lua 根目录，包含公共脚本与各卡片子目录。游戏第三方说明标注上游为 [ProjectIgnis/CardScripts](https://github.com/ProjectIgnis/CardScripts/tree/9f304a1efa)，不含 Rush Duel 脚本。保留上游 AGPL-3.0-or-later 许可和说明。此目录不含游戏宿主另外加载的脚本修正。
- 在 Linux 中使用时注意路径大小写。MirrorForce 使用另一引擎分支，需单独验证脚本兼容性。
