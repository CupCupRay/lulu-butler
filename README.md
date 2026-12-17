<div align="center">

<img src="docs/lulu.png" width="108" alt="噜噜">

# 噜噜总管家 · Lulu Butler

在 Linux 和 Windows 桌面上，用一只水豚同时看着 Codex、ZCode 和 Claude Code。

[下载 Linux 版](https://github.com/CupCupRay/lulu-butler/releases/latest/download/Lulu-Linux.pyz) · [下载 Windows x64 版](https://github.com/CupCupRay/lulu-butler/releases/latest/download/Lulu-Windows-x64.zip) · [版本说明](https://github.com/CupCupRay/lulu-butler/releases/latest)

</div>

| 执行中 | 等待审批 | 等你回答 | 已完成 |
| :---: | :---: | :---: | :---: |
| <img src="src/media/work-288.webp" alt="开心敲键盘" width="138"> | <img src="src/media/ask-288.webp" alt="挥手" width="138"> | <img src="src/media/input-288.webp" alt="等你回答" width="138"> | <img src="src/media/done-288.webp" alt="庆祝" width="138"> |

噜噜会在有任务需要审批或补充信息时优先提醒你。单击它可以查看当前会话、最近 24 小时的记录和本轮用时。审批和回复仍由你在原工具中完成。

## 安装与启动

**用自己的账号登录要监控的工具，打开会话后启动噜噜。** 只看 ZCode 或 Claude Code 时无需安装 Codex CLI。下载包不含预置账号、API 密钥、个人配置或会话记录。无需向噜噜提供密码、登录文件或密钥。

本地查看今日摘录不需要联网。**聊天和生成小结需要安装并登录 Codex CLI**，使用该环境的登录状态和用量。共用电脑时，请先确认 CLI 登录的是自己的账号。两台电脑各自读取本机记录，即使登录同一账号也不会自动合并终端。

### 会话来源

| 来源 | 读取的数据 | 面板操作 |
| --- | --- | --- |
| Codex | 本机 App Server 和历史数据库 | 复制恢复命令，Linux 下可定位匹配的 GNOME Terminal 标签页 |
| ZCode 桌面版和 CLI | 桌面任务索引、CLI 会话和轮次状态，按会话 ID 合并 | 复制 ZCode 会话 ID |
| Claude Code | 运行中的会话登记和主会话 JSONL 记录 | 复制 `claude --resume` 命令 |

无需安装插件或修改这些工具的配置。面板按任务状态排序，优先展示审批和待回答的会话。最近 24 小时按会话展示，今日小结按本地日期汇总各工具的工作轮次。

ZCode 与 Claude Code 版本不同，写入本地的状态也会不同。只有明确的等待信息才能区分审批、待回答和执行中。有些任务只能显示最近状态，不能用于确认终端是否仍在运行。

### Windows x64

1. 下载 **Lulu-Windows-x64.zip**，右键选择「全部解压」。
2. 打开解压后的 **Lulu-Windows** 文件夹，双击 **Lulu.exe**。保留同目录下的 **runtime** 文件夹，里面带有 Python 和运行依赖。
3. 单击噜噜打开会话面板。右键一条记录可以绑定终端窗口，之后单击记录即可切换窗口。未绑定时，单击会按上表复制恢复命令或会话 ID。

程序未做 Windows 代码签名。Windows 版读取 Windows 用户目录下的各工具数据，不会自动读取 WSL 内的独立会话。

### Linux 桌面

使用 GTK 3 和 Python 3.10 或更高版本。推荐带 X11 或 XWayland 的桌面环境。在 Ubuntu 24.04 上可用下面的命令安装依赖。

```bash
sudo apt update
sudo apt install python3-gi python3-gi-cairo python3-cairo python3-pil python3-websocket gir1.2-gtk-3.0 fonts-noto-cjk libnotify-bin
```

下载 **Lulu-Linux.pyz** 后，在它所在的目录运行以下命令。看到启动成功后可以关闭终端。

```bash
/usr/bin/python3 Lulu-Linux.pyz --start
```

Linux 版支持在 GNOME Terminal 中定位匹配的标签页，也可以手动绑定。其他终端仍可查看任务状态和复制恢复命令。原生 Wayland 环境可能限制窗口置顶和定位。

## 常用操作

| 操作 | 功能 |
| --- | --- |
| 单击或拖动噜噜 | 展开会话面板，或移动到喜欢的位置 |
| 在噜噜上滚动滚轮 | 调整大小。右键也可以选择五档预设 |
| 右键预览动作 | 查看探头喝水、开心敲键盘、挥手、等待回答等动作 |
| 右键选择动作频率 | 默认「活泼」，工作间隙会探头喝水、歪头或张望。选「悠闲」可减少这些动作，选「仅跟随任务」可关闭。休息时噜噜抱着玩偶睡觉，有新任务或提醒时醒来 |
| 右键选择今日小结 | 在本机预览和编辑摘录，确认内容后点击「生成小结」 |
| 右键选择聊天 | 和噜噜聊几句，聊天不会自动附带工作摘录 |
| 右键选择退出噜噜 | 退出桌宠，保留各工具的会话 |

## 数据与隐私

- 状态面板优先连接本机 Codex App Server，按需只读查询本机 SQLite 历史记录。默认目录是用户主目录下的 `.codex`，支持设置 `CODEX_HOME`。
- ZCode 默认读取 `~/.zcode/v2/tasks-index.sqlite` 和 `~/.zcode/cli/db/db.sqlite`，可通过 `ZCODE_HOME` 指定根目录。Claude Code 默认读取 `~/.claude/sessions` 和 `~/.claude/projects`，可通过 `CLAUDE_CONFIG_DIR` 指定根目录。
- 仅有本地记录时，已关闭的终端仍可能显示为进行中。实时审批、等待输入等提示依赖各工具提供的状态。不同 CLI 版本的接口或数据库结构可能变化。
- Linux 版为匹配 GNOME Terminal 标签页会读取当前用户的 Codex 进程信息。Windows 版在手动绑定时列出终端窗口。程序不向这些终端输入内容，不自动批准操作。
- 点击「生成小结」会把预览中包含的 **Codex、ZCode 和 Claude Code 摘录** 交给本机的 `codex exec`。发送聊天时会带上最近的对话上下文。两者均可能联网并消耗账号用量。发送前请检查摘录，自动隐藏规则无法识别所有敏感内容。
- 桌宠在内存中保存临时聊天和草稿，退出时清空。Linux 的设置保存在 `~/.config/lulu-butler/settings.json`，Windows 的设置保存在 `%LOCALAPPDATA%\lulu-butler\settings.json`。

## 从源码构建

在仓库根目录执行。构建 Linux 版只需要 Python 标准库。构建 Windows 版还需要 Go，可在 Linux 上交叉编译。构建脚本按固定 SHA-256 校验下载的 Windows 运行依赖，缓存位置为 `build/downloads`。

```bash
python3 build.py linux
python3 build.py windows
# 一次构建两个平台，并生成包含两个包的校验文件
python3 build.py all
```

输出在 `dist/`。两端共用 `src/agents.py` 的 ZCode 与 Claude Code 读取逻辑、`src/monitor.py` 的状态判断、`src/view.py` 的绘制和 `src/media/` 中的动画。Linux 入口为 `src/__main__.py`，Windows 入口为 `windows/lulu.py`。测试命令见 [GitHub Actions 配置](.github/workflows/check.yml)，示例数据由 `tests/fixture.py` 生成。

素材归属和第三方组件见 [NOTICE.md](NOTICE.md)。这是独立开发的桌面工具，与 OpenAI 和水豚噜噜官方没有产品隶属关系。
