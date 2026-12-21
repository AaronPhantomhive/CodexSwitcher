# Codex Switcher

**为 Codex 桌面端管理 ChatGPT 登录与 API 配置。**

把常用 API 档案放在一处，需要时切回 ChatGPT 官方登录。账户切换沿用原有的 Codex 工作目录，让项目、插件和本地历史保持在同一套工作环境中。

> 独立社区项目，与 OpenAI 无隶属关系。切换账户前请结束正在执行的任务，并先阅读[数据与隐私](#数据与隐私)。

<p align="center">
  <a href="https://github.com/OWNER/REPOSITORY/releases/latest/download/CodexSwitcher-Windows.exe"><strong>下载最新版 Windows 版</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/OWNER/REPOSITORY/releases/latest">所有版本与源码</a>
</p>

> 发布说明：上传项目到 GitHub 后，将链接中的 `OWNER/REPOSITORY` 替换为仓库所有者和名称。推送版本标签（例如 `v0.1.7`）会运行检查、构建 Windows EXE，并将 EXE 与源码 ZIP 附在 GitHub Release。仓库目前尚未关联远端，所以上面的下载地址要等仓库名确定后才能使用。

---

## 这是什么

Codex Switcher 是 Windows 图形界面小工具，可保存多组 API 配置，并选择下次启动 Codex 桌面端使用哪种认证方式。

**它会保留**

- 原来的 Codex 工作目录和本地会话历史
- 桌面端数据与插件
- 你已有的 Codex 配置中未由 Switcher 管理的设置

**它会切换**

- 当前模型服务商与模型配置
- API Key 或 ChatGPT 官方登录凭据

**使用边界**

- ChatGPT 官方档案共用当前官方登录身份，不能同时保存和隔离多个官方账号。
- API Key 档案可以分别保存 API 地址、模型、推理强度和工作目录。
- 官方登录由 Codex 自带登录程序完成。Switcher 不收集 ChatGPT 密码。

## 下载与启动

### Windows 桌面端用户

1. 从上方 Release 下载 Windows EXE。
2. 启动 `CodexSwitcher-Windows.exe`。
3. 首次运行时，确认设置页识别到正确的 Codex 桌面端和工作目录。
4. 如果 Windows 显示安全提示，请先确认文件来源和版本，再决定是否运行。

如果当前仓库的 Release 尚未发布，可在 GitHub 仓库的 **Releases** 页面查看构建状态。不要把本地的开发 EXE 当作仓库的正式下载链接。

### 从源码运行

需要 Windows 和 Python 3.12。在项目目录运行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

也可以双击项目根目录的 `Start.cmd`。若本地存在已打包的版本，它会优先启动 EXE。

## 快速上手

### 添加 API Key 档案

1. 点击「添加账户」，选择 API Key 类型。
2. 填写档案名称、服务商提供的 API 地址、API Key 和模型名称。
3. 点击「测试连接」检查服务是否能返回模型列表。该测试会向你填写的服务发送认证请求，请先核对地址。
4. 保存后选择这张账户卡片。

部分服务商要求使用自定义模型名称。请按服务商文档填写。连接测试只检查 `/models`，并不能证明 Responses API 对话一定兼容。

### 导入已有配置

点击「一键导入」读取默认 Codex 配置，或选择一个 TOML 文件。导入后先检查页面中的 API 地址、模型和档案内容，再保存。

手动选择的外部 TOML 只会读取文件里的活动服务商字段和内嵌密钥，不会读取同目录下的认证文件或环境变量。若密钥通过环境变量配置，请手动录入。

### 登录 ChatGPT 官方账号

1. 选择 ChatGPT 官方档案，点击「登录 ChatGPT」。
2. 在浏览器打开的 OpenAI 官方页面完成授权。
3. 回到 Switcher，等待成功状态。

若本地回调端口无法使用，可改用设备码登录。若官方页面拒绝设备码，按提示检查 ChatGPT 安全设置。已保存登录文件不代表远端登录一定仍有效，过期后需要重新授权。

### 切换并启动 Codex

1. 在工作台选择目标账户。
2. 结束正在执行的任务。
3. 点击「重启并切换账户」。

Switcher 会请求 ChatGPT 桌面端退出，等待进程结束，再应用设置并重新启动桌面端。如果程序提示退出超时，会询问是否强制结束进程。强制退出可能中断任务，只在确认没有运行中任务时选择。

选择账户本身只决定目标。切换要在下次由 Switcher 启动桌面端后才生效。「仅退出 Codex」只请求退出，不会自动重启。

## 账户切换流程

```text
选择账户
   ↓
核对目标服务与模型
   ↓
结束正在运行的任务
   ↓
请求桌面端退出
   ↓
应用配置与认证
   ↓
重新启动 Codex 桌面端
```

所有档案共用同一个 `CODEX_HOME`。这正是历史和插件得以保留的方式。登录文件也是共享的，因此切换认证可能覆盖当前凭据。切回 ChatGPT 时若官方登录失效，需要重新授权。

## 常见问题

### 切换后账户菜单仍显示 API Key

先确认使用的是最新版 Switcher，且点击的是「重启并切换账户」。完全退出旧的 Codex/ChatGPT 进程，再由 Switcher 启动。若仍不一致，请核对应用设置里的共享工作目录，确认它和原 Codex 使用的目录相同。

### 登录窗口闪退或看不到账号密码输入框

密码不会输入在 Switcher 中。官方登录会在浏览器中完成。若设备码窗口显示登录链接和验证码，请在 OpenAI 官方页面输入验证码。出现错误时查看登录窗口保留的提示，或尝试设备码流程。

### Skydive 提示“该进程没有程序包标识符”

Switcher 直接启动桌面程序时，某些依赖 Windows 应用包身份的功能可能无法启动。完全退出后从 Windows「开始」菜单打开官方 ChatGPT/Codex 应用进行对照。如果只有 Switcher 启动时出现，请提交脱敏后的版本号和错误提示。

### API Key 是否会发送到 OpenAI？

API 档案会把密钥传给你配置的 API 服务商。实际请求通过 Codex 发出，服务商可能记录请求。请确认服务地址属于你信任的服务商，并遵循其数据政策。

### 我可以恢复之前的配置吗？

首次修改前会尝试保存本地配置副本，后续写入还会保留上一版配置。认证文件不会建立独立的历史备份。手动恢复前先退出桌面端并自行备份当前文件，避免覆盖需要的数据。

## 数据与隐私

API Key 在 Switcher 档案文件中使用 Windows DPAPI 加密。切换到 API 档案时，密钥会写入共享 Codex `auth.json`，该文件可能以明文保存密钥。切换到 ChatGPT 时会写入官方登录凭据。两个认证方式切换时可能覆盖彼此，因而可能需要重新登录。

配置中还可能保留 API 地址、本地路径、插件设置和历史记录。使用 API 服务商时，请确认当前工作内容适合发送到该服务商。

更完整的文件位置、备份行为和报告问题建议见[数据与隐私说明](SECURITY.md)。请勿公开分享 `auth.json`、完整配置、设备码、授权链接或日志。

## 质量与安全检查

提交前可运行以下本地检查：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools/verify_ui.py
.\.venv\Scripts\python.exe tools/verify_login.py
.\.venv\Scripts\python.exe tools/source_archive.py
```

测试使用临时目录和模拟密钥，不会验证真实账户或向真实服务发送对话。桌面端已安装时，可额外运行 `tools/verify_runtime.py` 检查生成配置的认证路由。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| `app.py` | 程序入口 |
| `switcher/ui.py` | Qt 界面、登录流程和桌面端操作 |
| `switcher/core.py` | 配置管理、账户切换与服务连接检查 |
| `switcher/storage.py` | DPAPI 加密和安全文件写入 |
| `tests/` | 自动化回归测试 |
| `tools/` | 构建、验证和源码导出 |
| `.github/workflows/` | 持续集成与标签发布流程 |

## 贡献与许可证

欢迎通过 GitHub Issues 报告问题或提交改进。反馈时请附程序版本、复现步骤和脱敏错误提示，不要包含账户凭据或个人文件路径。

项目采用 [MIT License](LICENSE)。
