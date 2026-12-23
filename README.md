# CSUST AutoNet

为解决长沙理工大学校园网使用中**容易掉线、开机后需要手动连接和登录认证**的问题，开发的 Windows 桌面自动联网工具。

完成首次设置后，CSUST AutoNet 可以在后台定时检测网络：校园 Wi-Fi 断开时尝试重新连接，需要登录时自动完成校园网认证；开启 Windows 登录自启动后，开机登录系统即可自动运行，减少反复连接 Wi-Fi、打开登录页面和输入账号密码的操作。

本工具用于在掉线后尝试恢复连接，不能消除校园网本身的故障或保证网络始终不断线。

供 AI 工具读取的项目摘要与文档导航：[llms.txt](llms.txt)。

## Windows 后台运行（v0.1.5）

正式版运行时，任务管理器中通常会看到两个同名进程。一个负责托盘和业务，另一个等待它退出。若工作进程异常终止，分别延迟 3 秒、6 秒在后台重启，10 分钟内最多重试两次。正常退出时两个进程都会结束，不会添加额外启动项或服务。

每 15 秒检查一次托盘，连续两次缺失才重新注册图标。折叠在任务栏里的图标仍然有效。日志记录正常退出、系统结束会话、异常退出码和恢复结果。

运行记录保存在 `%LOCALAPPDATA%\CSUSTAutoNet\logs`。关闭窗口时，如勾选了最小化到托盘，程序会继续监测。

如需停止，请使用托盘菜单的退出命令。若两个进程都被结束，需手动重新打开或等下次登录时按原自启动设置启动。

## 适用场景

- **校园网经常掉线**：自动检测网络状态，尝试重连校园 Wi-Fi，并在确认需要认证后自动登录。
- **每次开机都要手动联网**：启用自启动、Wi-Fi 自动连接和自动认证后，在登录 Windows 后自动处理联网流程。
- **使用 Clash 时校园网认证受代理影响**：认证期间临时关闭 Windows 系统代理，完成后按设置恢复，无需退出 Clash。

## 功能

- 使用 Windows 已保存的校园 Wi-Fi 配置，默认 CSUST-Student。
- 检测间隔至少 30 秒，公网多探针至少两个成功才判定联网。
- 连续检测失败并确认校园登录页后，按用户设置自动认证。
- 每次仅提交一次；失败暂停自动提交，网络监测继续运行。
- 认证时临时关闭 Windows 系统代理，结束后恢复原设置，保持 Clash 运行。
- 系统托盘、后台运行和 Windows 登录自启动。
- 密码保存在 Windows Credential Manager，配置和日志位于 %LOCALAPPDATA%\CSUSTAutoNet。

## 使用

便携测试版见 [Releases](https://github.com/fffiveyou/CSUST-AutoNet/releases)。解压后运行 CSUSTAutoNet.exe，保留同目录的 _internal 文件夹。

首次使用：

1. 在 Windows 中连接一次校园 Wi-Fi，保存网络配置（默认名称为 `CSUST-Student`）。
2. 打开软件，填写校园网账号和密码，点击“保存设置”。
3. 勾选“检测前自动连接校园 Wi-Fi”和“启用自动认证”。如需开机后自动联网，再勾选“Windows 开机自动运行”，然后保存设置。
4. 使用“立即检测”检查网络；需要登录时可用“立即认证”验证账号及认证流程。确认正常后，保持软件在后台运行即可。

窗口关闭默认隐藏到托盘，完全退出请点击“退出程序”。Windows 便携版重复打开会唤起已有窗口。自启动在登录 Windows 后生效；自动重连需要处于校园 Wi-Fi 覆盖范围内，并已保存对应的网络配置。

## 开发

需要 Windows x64 和 Python 3.12。在项目目录执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
# 后台启动
.\.venv\Scripts\python.exe main.py --background
# 测试与打包
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m PyInstaller build.spec
```

若默认 pytest 临时目录因切换 Windows 用户或运行环境而出现权限错误，可指定新的独立临时目录（每次使用不同名称）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp "$env:TEMP\csust-tests-$([guid]::NewGuid().ToString('N'))"
```

## 验证状态与限制

### 离线 CI 与本地复现

Windows CI 在 push 到 main、Pull Request 或手动触发时运行，使用 Windows Server 2022、Python 3.12 x64、离屏 Qt。安装依赖阶段需要联网；测试阶段使用 fake/mock，不进行真实校园网认证或代理写入。

在已安装依赖的 Python 3.12 环境中，从仓库根目录执行：

```powershell
python ci/run_offline.py --timeout 300
```

脚本每轮创建独立系统临时目录，隔离 APPDATA/LOCALAPPDATA，关闭 pytest 缓存及第三方插件自动加载；pytest 主进程通过 Python audit hook 拦截网络连接、DNS、netsh 与注册表写入，替换真实 keyring 入口。现有生命周期子进程只运行 stub 控制器。这是防误操作检查，不是针对恶意代码或原生 DLL 的网络沙箱。

通过条件为测试子进程实际退出 0，输出 `OFFLINE_PROCESS_EXIT=0` 和 `OFFLINE_PASS`；进度 100% 不算完成。全套测试 300 秒超时返回 124 并终止本轮子进程树，生命周期子进程另有 15 秒超时；CI 测试步骤 6 分钟、整项 job 15 分钟兜底。依赖按 requirements.txt 版本范围安装，具体解析版本可能变化，CI 不等同于固定版本可复现构建。

详细人工验证步骤和未测边界见 [v0.1.2 实机验收清单](release/ACCEPTANCE-v0.1.2.md)。新增 workflow 在首次推送并实际运行前，不应标记为“GitHub CI 已通过”。

源码版曾在 Windows 10 x64、CSUST-Student、Clash for Windows 上实测通过。已发布的 v0.1.0 便携版通过程序入口与 Windows 凭据后端自检，完整用户验收尚未记录。

v0.1.1 测试版增加了后台任务安全退出、认证会话清理和长期运行内存限制。历史测试退出挂起在独立临时目录中未复现；77 项离线回归通过并确认进程退出码为 0，包括检测/认证进行中退出和任务异常场景。便携包解压校验、自检及隔离配置下实际窗口启动关闭均通过。测试不访问真实校园网、不提交真实凭据、不修改系统代理。截至 2026-11-15，使用者反馈目前未发现问题，持续使用测试仍在进行；尚不能视为所有真实网络、睡眠唤醒及长期运行场景已验收。详见 [v0.1.1 发布说明](release/RELEASE_NOTES-v0.1.1.md)。

v0.1.2 在上述稳定性修复基础上补齐多客户端的 **Windows 系统代理模式**适配：

| 客户端 | 系统代理关闭与恢复 | 验证状态 |
| --- | --- | --- |
| Clash for Windows | 支持 | 既有校园网实机测试通过 |
| FlClash | 支持 | 离线回归通过，待客户端实机验证 |
| Clash Verge Rev | 支持 | 离线回归通过，待客户端实机验证 |
| Mihomo / GUI.for.Clash | 支持 | 离线回归通过，待客户端实机验证 |
| GUI.for.SingBox | 支持 | 离线回归通过，待客户端实机验证 |
| v2rayN | 支持 | 离线回归通过，待客户端实机验证 |

选择客户端后可自动检测正在运行的程序或常见安装路径，也可手工选择 EXE。便携安装、重命名或不同发行包可能无法自动定位，但系统代理管理不依赖程序路径：它操作当前 Windows 用户的手动代理/PAC 设置，完成后恢复原值，不退出客户端、不修改订阅或客户端配置。

**TUN／增强模式不在自动切换范围内，请在客户端中关闭后使用校园网认证。** 关闭系统代理并不等于关闭 TUN、VPN 或其他路由接管。本工具不自动判断 TUN 是否启用；客户端若持续强制重写系统代理，可能导致关闭校验失败，此时会停止认证。Mihomo 核心本身的监听端口不等于 Windows 已启用系统代理。

多客户端离线回归覆盖手动代理、PAC、关闭/缺失设置、认证异常后恢复和关闭失败回滚；没有因此宣称所有客户端实机通过。详见 [v0.1.2 发布说明](release/RELEASE_NOTES-v0.1.2.md)。

校园网接口可能变化，当前认证入口使用 HTTPS 802 端口。发布包未签名。本项目非学校官方软件，仅用于本人有权使用的校园网账号。

不要上传账号密码、个人配置、HAR 抓包或日志。
