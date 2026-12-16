<div align="center">

<img src="docs/lulu.png" width="108" alt="噜噜">

# 噜噜总管家 · Lulu Butler

在 Linux 和 Windows 桌面上，用一只水豚看着多个 Codex CLI 会话。

[下载 Linux 版](https://github.com/CupCupRay/lulu-butler/releases/latest/download/Lulu-Linux.pyz) · [下载 Windows x64 版](https://github.com/CupCupRay/lulu-butler/releases/latest/download/Lulu-Windows-x64.zip) · [版本说明](https://github.com/CupCupRay/lulu-butler/releases/latest)

</div>

| 执行中 | 等待审批 | 等你回答 | 已完成 |
| :---: | :---: | :---: | :---: |
| <img src="src/media/work-288.webp" alt="开心敲键盘" width="138"> | <img src="src/media/ask-288.webp" alt="挥手" width="138"> | <img src="src/media/input-288.webp" alt="等你回答" width="138"> | <img src="src/media/done-288.webp" alt="庆祝" width="138"> |

噜噜会在有任务需要审批或补充信息时优先提醒你。单击它可以查看当前会话、最近 24 小时的记录和本轮用时。审批和回复仍由你在原终端中完成。

## 安装与启动

**请在自己的电脑上安装 Codex CLI，用自己的账号登录，然后打开一个会话。** 下载包不含预置账号、API 密钥、个人配置或会话记录。无需向噜噜提供密码、登录文件或密钥。

聊天和生成小结会调用当前系统用户环境里的 Codex CLI，使用该环境的登录状态和用量。共用电脑时，请先确认 CLI 登录的是自己的账号。两台电脑各自读取本机记录，即使登录同一账号也不会自动合并终端。

### Windows x64

1. 下载 **Lulu-Windows-x64.zip**，右键选择「全部解压」。
2. 打开解压后的 **Lulu-Windows** 文件夹，双击 **Lulu.exe**。保留同目录下的 **runtime** 文件夹，里面带有 Python 和运行依赖。
3. 单击噜噜打开会话面板。右键一条记录可以绑定终端窗口，之后单击记录即可切换窗口。未绑定时，单击会复制 `codex resume` 命令。

程序未做 Windows 代码签名。Windows 版读取 Windows 用户目录下的 Codex 数据，不会自动读取 WSL 内的独立会话。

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
| 右键预览动作 | 查看开心敲键盘、挥手、等待回答等动作 |
| 右键选择今日小结 | 在本机预览和编辑摘录，确认内容后点击「生成小结」 |
| 右键选择聊天 | 和噜噜聊几句，聊天不会自动附带工作摘录 |
| 右键选择退出噜噜 | 退出桌宠，保留各个 Codex 会话 |

## 数据与隐私

- 状态面板优先连接本机 Codex App Server，按需只读查询本机 SQLite 历史记录。默认目录是用户主目录下的 `.codex`，支持设置 `CODEX_HOME`。
- 仅有本地记录时，已关闭的终端仍可能显示为进行中。实时审批、等待输入等提示依赖本机 Codex 暴露的状态。不同 CLI 版本的接口或数据库结构可能变化。
- Linux 版为匹配 GNOME Terminal 标签页会读取当前用户的 Codex 进程信息。Windows 版在手动绑定时列出终端窗口。程序不向这些终端输入内容，不自动批准操作。
- 点击「生成小结」会把预览文字交给本机的 `codex exec`。发送聊天时会带上最近的对话上下文。两者均可能联网并消耗账号用量。发送前请检查摘录，自动隐藏规则无法识别所有敏感内容。
- 桌宠在内存中保存临时聊天和草稿，退出时清空。Linux 的设置保存在 `~/.config/lulu-butler/settings.json`，Windows 的设置保存在 `%LOCALAPPDATA%\lulu-butler\settings.json`。

## 从源码构建

在仓库根目录执行。构建 Linux 版只需要 Python 标准库。构建 Windows 版还需要 Go，可在 Linux 上交叉编译。构建脚本按固定 SHA-256 校验下载的 Windows 运行依赖，缓存位置为 `build/downloads`。

```bash
python3 build.py linux
python3 build.py windows
# 一次构建两个平台，并生成包含两个包的校验文件
python3 build.py all
```

输出在 `dist/`。两端共用 `src/monitor.py` 的状态判断、`src/view.py` 的绘制和 `src/media/` 中的动画。Linux 入口为 `src/__main__.py`，Windows 入口为 `windows/lulu.py`。测试命令见 [GitHub Actions 配置](.github/workflows/check.yml)，示例数据由 `tests/fixture.py` 生成。

素材归属和第三方组件见 [NOTICE.md](NOTICE.md)。这是独立开发的桌面工具，与 OpenAI 和水豚噜噜官方没有产品隶属关系。
