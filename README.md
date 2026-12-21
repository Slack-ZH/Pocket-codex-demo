# Pocket Codex Demo

Pocket Codex 是一个把 Codex 电脑任务带到手机上的教学与对外演示项目。

## 在线演示

- 手机网页：Pocket Codex Demo https://slack-zh.github.io/Pocket-codex-demo/

网页本身是静态前端。要连接自己的电脑，需要安装插件，并用自己的 GitHub Pages、Secret Gist 和仅有 gist 权限的经典令牌完成配对。

## 项目亮点

- 从手机查看和继续电脑 Codex 对话
- 支持手机发消息、模型切换、附件上传和结果下载
- 支持消息排队、审批提醒、推送通知和草稿同步
- Codex 左侧栏提供电脑端连接设置
- 支持单次扫码和 30 天固定配对
- 展示 MCP 插件、本地 App Server 和加密 WebSocket 的组合方式

## 快速体验

1. 打开上面的手机网页。
2. 在自己的电脑上安装完整复刻包，或阅读 docs/部署指南.md。
3. 先使用“仅本次扫码”验证链路。
4. 长期使用时，再配置自己的 Pages 和 Secret Gist。

## 架构

手机网页通过加密 WebSocket 连接电脑插件。插件调用本机 Codex App Server，项目文件和任务仍保留在电脑。固定模式用 Secret Gist 保存加密后的临时隧道地址。Cloudflare Quick Tunnel 用于开发和演示。

## 安全边界

本仓库不包含 Token、配对文件、聊天记录、本机配置、运行日志或 Cloudflare 二进制。请勿把自己的 Token、二维码、配对码或 %LOCALAPPDATA%/PocketCodex 配置上传到 GitHub。

## 许可证

本项目按 MIT 许可证发布。教学部署前请阅读 docs/部署指南.md。

## 实机演示素材

下面的图片是用于教学和对外演示的虚构示例素材，保留真实界面结构和交互状态，不包含任何真实聊天记录、账号信息或配对内容。

### 手机首页

![手机首页示例](docs/images/phone-home-example.jpg)

### 手机聊天与输入

![手机聊天示例](docs/images/phone-chat-example.jpg)

![示例关键帧：手机聊天输入](docs/images/video-mobile-chat-frame-example.png)

### 模型选择

![模型选择示例](docs/images/phone-model-picker-example.jpg)

### 加载状态

![示例关键帧：新对话创建中](docs/images/video-new-chat-loading-example.png)

## 教学截图

![手机网页演示](docs/images/mobile-live-page.png)

![电脑插件设置](docs/images/desktop-plugin-settings.png)
