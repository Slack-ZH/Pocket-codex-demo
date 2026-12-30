# Pocket Codex

在手机上查看和继续 Windows 电脑里的 Codex 对话。电脑负责执行任务，手机可以发消息、传文件、同步草稿，并处理插件收到的审批。

**[下载 Windows x64 整合包](https://github.com/Slack-ZH/Pocket-codex-demo/releases/download/v0.5.8/PocketCodex-0.5.8-Windows-x64.zip)**　·　[校验文件](https://github.com/Slack-ZH/Pocket-codex-demo/releases/download/v0.5.8/SHA256SUMS.txt)　·　[详细部署与排查](docs/部署指南.md)

## 让 AI 帮你安装

把下面这句话发给能操作你 Windows 电脑的 Codex。

> 帮我安装 https://github.com/Slack-ZH/Pocket-codex-demo ，按仓库 AGENTS.md 检查环境、校验整合包、安装插件并运行健康检查。我先用单次扫码。已有配对和其他插件请保留。

长期使用可补一句「请帮我在自己的 GitHub 账号下部署固定网址」。这会公开七个静态网页文件，创建专用的 Secret Gist。账号授权、仅有 gist 权限的经典令牌和手机扫码由本人在本机完成，不要发到聊天里。

### 从源码目录运行

用 PowerShell 打开仓库根目录。脚本从官方 Release 下载锁定版本，对照仓库内的 SHA-256 清单，目标为当前用户的 %LOCALAPPDATA%\Programs\PocketCodex。下面各行按需选用。

~~~powershell
# 默认安装，按需用 WinGet 补齐 Python 3.14 x64 和 Codex CLI
.\setup.ps1 -InstallPrerequisites
# 需要长期访问时，先确认 gh auth status 显示的是自己的账号
.\setup.ps1 -InstallPrerequisites -Fixed -SiteName pocket-codex-home
# 检查已安装版本和文件，长期模式加 -Fixed 核对网页
.\setup.ps1 -Health
~~~

- 已备好依赖可省略 -InstallPrerequisites。只做环境预检用 .\setup.ps1 -CheckOnly。下载较慢时，用 -Package 指定官方 ZIP，仍会核对摘要。
- 固定模式使用 GitHub CLI。首次登录运行 gh auth login --hostname github.com --web，核对当前账号后重试。先创建个人公开网页，再通过本机弹窗验证专用令牌并创建 Secret Gist。已有配置只检查，不迁移或覆盖。Pages 尚在构建时可稍后重试。
- 安装后保存工作并重启 Codex。打开 Pocket Codex，选「仅本次扫码」或开启固定连接并「显示配对码」。首次扫码后打开一条测试对话，确认手机与电脑显示同一条消息。静态检查不会代替真机验证。
- 旧版市场路径不同会安全停止，参照下方「升级与卸载」。直接下载整合包也可按第 2 节安装。包内有独立的 fixed.py，安装后从解压目录运行 python -I -B -X utf8 fixed.py --create pocket-codex-home。

**0.5.8 更新**　新版整合包同步网页 72，支持平板关联、手机答题、文件预览与保存、长按对话菜单和侧边栏回复预览开关。

**通知预览**　默认只提醒任务状态。需要显示对话名和回复开头时，在已订阅的手机上在侧边栏点「回复预览」。预览可能出现在锁屏上，可随时关闭。点带预览的通知可打开对应对话。

## 1. 部署前准备

| 项目 | 需要准备什么 |
| --- | --- |
| 电脑 | Windows x64，使用时保持开机、联网、唤醒 |
| Codex | 安装 [Codex 桌面端](https://developers.openai.com/codex/app/) 和 [Codex CLI](https://developers.openai.com/codex/cli/)，用自己的账号登录。先在电脑上完成一次普通对话 |
| Python | [Python 3.14 x64](https://www.python.org/downloads/windows/)，安装时选中 Tcl/Tk、pythonw 和加入 PATH。整合包里的扩展按这一版本构建 |
| 手机 | 能扫码的浏览器。iPhone 建议先用 Safari，Android 建议先用 Chrome |
| 网络 | 电脑能建立 Cloudflare Quick Tunnel，手机能访问生成的临时网址。无需购买域名或配置路由器端口转发 |
| 长期使用时另备 | 自己控制的 GitHub Pages 首页、一个专用 Secret Gist、仅勾选 `gist` 的经典令牌。**单次扫码可跳过这三项** |

下载上面的 **Windows x64 整合包**，解压到长期保留的短路径，例如 `C:\Tools\PocketCodex`。GitHub 自动生成的 Source code 和 Code → Download ZIP 只含源码，缺少运行库和隧道程序。

## 2. 手动安装电脑插件

在解压后的文件夹里找到 `install.cmd`，在同一层空白处右键选择「在终端中打开」，使用 PowerShell。这里应同时有 `.agents`、`pocket-codex` 和 `GitHub-Pages` 三个目录。

**检查环境和文件**

```powershell
Get-Command python, pythonw, codex
codex --version
codex plugin --help
Test-Path .\.agents\plugins\marketplace.json
python -I -B -X utf8 .\install.py --check
```

三个命令都应能找到，`Test-Path` 应返回 `True`，最后一条应显示「环境和整合包检查通过」。若检查失败，先解决提示的问题。已安装过旧版的用户请先看下方「升级与卸载」。

**注册本地市场，安装并核对版本**

```powershell
codex plugin marketplace add .
codex plugin add pocket-codex@pocket-codex-local
codex plugin list --marketplace pocket-codex-local
```

第一条末尾的点代表当前目录。列表中应能看到 `pocket-codex`、`0.5.8` 和 `installed, enabled`。保留解压目录，保存工作后完全退出并重新打开 Codex。在左侧栏找到 **Pocket Codex**，入口隐藏时可到「更多 → 自定义边栏」勾选。

<details>
<summary>可选方式 · 双击安装</summary>

在已装好 Python 和 Codex 的电脑上，双击 `install.cmd` 即可执行环境检查、注册和安装。手动安装成功后无需重复执行。脚本遇到指向其他目录的同名市场会停止，不会替你删除或迁移原设置。

</details>

## 3. 先试一次手机连接

1. 在电脑的 Pocket Codex 设置中选择「仅本次扫码 → 开始」。
2. 等「远程通道」显示「已就绪」，点「显示配对码」，用自己的手机扫码打开。
3. 手机顶部应显示「已连接」。在对话列表里核对置顶和项目，再打开一条已知对话，确认能看到原有内容。
4. 试用结束后在电脑点「结束」。临时通道随即失效，下次使用需要重新扫码。

下图为旧版手机实机截图，对话标题和消息已换成作品集示例。左图用于核对连接状态，右图展示打开电脑原对话后的界面。

<p align="center">
  <img src="docs/images/recent.png" width="320" alt="手机已连接，最近对话中显示搭建个人作品集等示例任务">
  <img src="docs/images/conversation.png" width="320" alt="在手机上继续电脑原对话，要求把机械模型改为可拖动的三维展示">
</p>

## 4. 需要固定网址时再配置 GitHub

固定模式可在配对有效期内从同一个网址重连，适合经常使用和开启通知。电脑仍需在线。

| 步骤 | 在哪里操作 | 具体做法 |
| --- | --- | --- |
| ① 发布手机网页 | [新建 GitHub 仓库](https://github.com/new) | 例如命名为 `pocket-home`。只把整合包 `GitHub-Pages` 里的七个文件放到 `main` 根目录，保留隐藏文件 `.nojekyll` |
| ② 取得首页地址 | 仓库 Settings → Pages | 选择 Deploy from a branch → `main` → `/(root)`，保存。等发布完成，用手机打开 `https://你的用户名.github.io/pocket-home/` 检查页面 |
| ③ 取得 Gist ID | [新建 Secret Gist](https://gist.github.com/) | 只建一个文件 `pocket-codex.json`，填入 `{}`，点 Create secret gist。复制网址最后一段 ID |
| ④ 创建令牌 | [GitHub Tokens (classic)](https://github.com/settings/tokens) | 用创建 Gist 的账号生成经典令牌，设定有效期，权限只勾选 `gist`。插件会拒绝额外权限 |
| ⑤ 完成配对 | 电脑 Pocket Codex → 固定入口 → 配置 | 在本机弹窗填入 Pages 首页、Gist ID 和令牌，保存并开启「允许手机连接」。等待通道就绪，再显示配对码并扫码 |

网页文件共七个，分别是 `index.html`、`app.js`、`palette.js`、`style.css`、`manifest.webmanifest`、`notify.js` 和 `.nojekyll`。不要把整个安装包、令牌或电脑配置传到网页仓库。

**添加平板**　更新电脑插件和固定网页后，在已配对手机的对话列表右滑，进入「设备管理」→「添加平板或其他设备」。用平板相机扫码，在系统浏览器点「连接此设备」，也可以在同一 Pages 首页粘贴连接码。二维码仅可使用一次，2 分钟内有效，请勿分享。最多可关联 4 台设备，均可读写同一组对话并处理审批，配对期限沿用主设备。只有主设备能管理设备与推送。在「设备管理」点「移除」可单独撤销，电脑端撤销配对会同时移除全部设备。

**验证重连**　手机收藏不含 `#` 的 Pages 首页。在电脑点「重新连接」，等待就绪后，用原浏览器重新打开收藏的网址。有效配对可沿用 30 天。iPhone 主屏幕连接、通知和换机步骤见[详细指南](docs/部署指南.md)。

**在手机上回答问题**　电脑插件和手机网页都更新后，打开原对话，在输入框上方的「等待你回答」卡片中点选答案。允许补充时也可直接输入文字。多题可以前后切换，最后点「提交回答」。收起卡片只隐藏选项，不会提交。本轮正常结束后，未回答的卡片仍会保留，点「发送到原对话」即可继续。电脑端已回答或原对话开始新一轮后，旧卡片会在刷新时收起。

当任务由独立的桌面进程运行时，卡片会显示「排队发送」。只有点这个按钮才会将回答加入原对话队列。排队的回答可能等到当前轮结束才被读取，如果电脑必须等你回答才能继续，请直接在电脑上选择。命令和文件修改审批仍使用独立的审批界面。

## 5. 常见问题

| 现象 | 先检查 |
| --- | --- |
| 找不到市场清单 | 确认下载了 Releases 里的整合包，且终端与 `install.cmd` 在同一层 |
| 更新后侧栏空白或提示「未知的 UI 资源 URI」 | 核对已启用 0.5.8，保存工作后完全退出并重开 Codex，再点左侧的 Pocket Codex。无需清除手机配对或重建 Gist |
| 电脑没有插件入口 | 用 `codex plugin list --marketplace pocket-codex-local` 核对安装状态，再重启桌面端并检查侧栏 |
| 远程通道一直未就绪 | 检查电脑网络、隧道程序是否被隔离、手机能否访问临时网址。Quick Tunnel 适合测试，可能临时中断 |
| 固定页面 404 或反复要求扫码 | 核对 Pages 发布目录、网址大小写、Gist ID、令牌有效期和浏览器存储。先别清除网站数据 |
| 手机上没有电脑任务的审批 | 点「检测共享」。独立连接只能处理当前服务收到的请求，其他请求仍需在原电脑处理 |

**保管好配对信息。** 只扫描自己电脑显示的二维码。请勿分享配对码、主屏幕连接码、令牌或 `%LOCALAPPDATA%\PocketCodex` 目录。知道 Secret Gist 链接的人可读取其中的密文，`gist` 权限还可操作该账号的其他 Gist。只使用自己信任并控制的 Pages 站点。

<details>
<summary>升级与卸载</summary>

使用固定入口时，将新包中 `GitHub-Pages` 的七个文件覆盖到原站点，保留网址、配对和 Gist。发布后从后台关闭手机应用再重新打开。单次扫码直接使用新插件内置的网页。

先在插件中关闭自启动和手机连接，保存任务并退出 Codex 桌面端。运行 `codex plugin marketplace list`，确认旧路径确实属于此插件，且该市场没有其他需要保留的插件。要移除旧版及其专用市场，可在 PowerShell 运行以下命令。

```powershell
codex plugin remove pocket-codex@pocket-codex-local
codex plugin marketplace remove pocket-codex-local
```

升级时保留原有配对和固定入口配置，回到第 2 步，在新包目录安装。重开 Codex 后，按需重新打开手机连接和登录自启动。若要停用或交接电脑，请在卸载前先解除配对、清除本机配置，并在 GitHub 撤销不再使用的令牌。

</details>

<details>
<summary>从源码构建 Windows 整合包</summary>

在 Windows x64 上安装 Python 3.14、pip 和 Codex CLI，进入源码根目录执行 `python build.py`。构建脚本从 PyPI 安装固定版本的依赖，从 Cloudflare 官方发布页下载并校验 cloudflared 2026.12.2。已有该版本的文件时可用 `python build.py --cloudflared C:\Tools\cloudflared.exe`。生成的 ZIP 和 SHA-256 校验文件在 `dist` 下。解压后按第 2 步安装。

</details>

更多故障说明见[中文排查指南](docs/POCKET-CODEX-TROUBLESHOOTING.zh-CN.md)。

项目源码采用 [MIT 许可证](LICENSE)。整合包内的第三方组件保留各自的许可证。

