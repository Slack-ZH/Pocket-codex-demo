# Pocket Codex 安装指引

当用户要求安装、部署或配置本项目时，先确认目标是用户自己的 Windows x64 电脑。只读介绍或开发任务不要运行安装脚本。

1. 用 PowerShell 打开本项目根目录。检查 `Get-Command codex,python`、`codex --version`、`codex plugin --help` 和 Codex 桌面登录状态。需要时让用户在官方客户端自行登录。桌面端至少完成一次普通对话。
2. 首次试用默认运行 `.\setup.ps1 -InstallPrerequisites`。它会检查环境，按需使用 WinGet 安装 Python 3.14 x64 和 Codex CLI，下载本仓库指定版 Releases 整合包，核对 SHA-256 和包内清单，再安装并核对插件。没有 WinGet 或已有 Python 版本冲突时，按脚本提示处理，避免改写全局环境。只检查可用 `.\setup.ps1 -CheckOnly`。
3. 用户要长期访问时，说明将以其 GitHub 账号创建公开的静态网页仓库及专用 Secret Gist。获得授权后运行 `.\setup.ps1 -InstallPrerequisites -Fixed`。GitHub CLI 未登录时让用户通过 `gh auth login --hostname github.com --web` 完成授权，核对账号后重试。令牌仅由用户在本机弹窗填写，必须是只有 gist 权限的经典令牌。不要索取、输出或上传令牌、连接码、配对二维码、本机数据目录或聊天记录。只上传七个网页文件。不要把原作者的个人站点或 demo 当成用户的固定入口。
4. 现有同名市场、已有配对、不同安装路径或同名非专用仓库冲突时保留原状，按 README 核对升级方案。不删除原插件、配对、草稿或启动项。不要替用户接受审批。
5. 安装后运行 `.\setup.ps1 -Health`，固定入口加 `-Fixed`。报告脚本实测的插件版本、静态文件状态和待办。由用户保存工作并重启 Codex，打开 Pocket Codex，临时模式点「仅本次扫码」，固定模式开启连接后点「显示配对码」。手机自行扫码和授权通知。手机打开同一条测试对话，核对两端已有消息和新回复，未经许可不发送消息。未验证手机前不能宣称配对或双向同步成功。

开发改动保持根目录和 pages/ 的七个网页文件逐字节一致。用 python build.py 构建，只允许清单中的文件进包。测试用隔离的 CODEX_HOME、LOCALAPPDATA 和合成数据。
