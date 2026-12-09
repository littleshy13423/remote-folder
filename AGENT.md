# AGENT.md

本文件面向协作者与代码 Agent，简要记录 `remote-folder` 的设计思路、目录结构与功能模块位置，便于快速定位和修改代码。

## 1. 设计思路

- **像使用本地磁盘一样访问远程目录**：专注远程目录浏览、文件/文件夹传输、权限切换与本地程序打开，不内置文本编辑器或完整终端模拟器。
- **轻量桌面壳，复用系统 WebView**：后端通过本地回环（`127.0.0.1` 随机端口）启动 FastAPI + Uvicorn，前端是零构建依赖的原生 HTML/CSS/JS，由 `pywebview` 嵌入系统原生渲染引擎（Windows WebView2 / macOS WebKit / Linux GTK3+WebKitGTK），避免打包 Chromium。
- **本地程序打开 + 自动写回**：双击远程文件时先缓存到本机，调用系统默认程序（或「打开方式」）打开；后台轮询监控缓存文件修改时间，保存后自动回传到远程。
- **通道分离，互不阻塞**：
  - 浏览操作使用主 SSH/SFTP 连接；
  - 上传/下载使用独立 `TransferLink`（在 `su` 模式下因不保留 root 密码而复用已提权 SFTP 通道）；
  - 目录大小统计使用独立 `size_link` 分片扫描，切换目录时立即中断，避免阻塞浏览；
  - 优先在远端支持时使用 `tar` 流式打包传输和 `rm -rf` 批量删除，不可用时自动降级回纯 SFTP 递归操作。
- **安全与本地持久化边界**：
  - 后端中间件校验请求来源与 `X-RF-Request` 头，防止跨站访问本地 API；
  - 会话元数据、主机指纹、下载记录、缓存保存在 `~/.remote-folder`（由 `app/home.py` 管理），密码与私钥口令仅写入系统凭据库（`keyring`）；`su` 的 root 密码仅在当前认证请求中使用，不落盘、不保留用于复用建连。

## 2. 总体架构

```text
pywebview 原生窗口 (app/__main__.py + app/desktop.py)
        │  JS Bridge (保存路径/双击时间等原生能力)
        ▼
原生前端单页应用 (static/index.html + static/app.js + static/style.css)
        │  HTTP / JSON / 流式上传 (127.0.0.1:<ephemeral_port>)
        ▼
FastAPI 本地服务 (app/main.py)
        │
        ├── 连接池与提权 (app/pool.py, app/sudo.py, app/keys.py, app/store.py)
        ├── 文件浏览与传输 (app/transfer.py, app/remote_path.py, app/downloads.py)
        ├── 本地打开与回传 (app/opener.py, app/shell_open.py, app/notices.py)
        └── 辅助能力 (app/stats.py, app/terminal.py, app/pick_file.py)
                │
                ▼
         Paramiko SSH / SFTP ──▶ 远程主机
```

## 3. 功能模块位置

### 3.1 后端核心（`app/`）

| 模块 | 职责说明 |
| --- | --- |
| `app/__main__.py` | 桌面应用入口：挑选空闲端口、后台启动 Uvicorn、配置各平台 WebView 运行时、创建 `pywebview` 窗口并在退出时刷新待写回缓存。 |
| `app/desktop.py` | 暴露给前端 `window.pywebview.api` 的 `DesktopBridge`：原生「另存为」保存框、系统双击间隔检测、下载记录桥接。 |
| `app/main.py` | FastAPI 路由与统一错误处理：会话增删改查、连接/断开、提权切换、目录浏览/大小统计、新建/重命名/删除、流式上传、下载、本地打开、系统监控、打开终端。 |
| `app/pool.py` | SSH/SFTP 连接池（`Pool` / `Live` / `TransferLink`）：管理连接生命周期、主机密钥校验、按需建立独立传输与大小扫描连接、切换 `sudo`/`su` 身份。 |
| `app/transfer.py` | 核心文件操作与传输：列目录、解析属主/属组、新建文件/目录、重命名、批量删除（`rm -rf` / root 提权删除 / SFTP 降级）、流式 `tar`/SFTP 上传与下载、目录大小分段统计、活动进度追踪。 |
| `app/sudo.py` | 提权实现：探测远端 `sftp-server`、通过 `sudo` 或非交互 PTY `su` 拉起 root SFTP 子系统，以及单次 root 命令执行（用于受限文件删除）。 |
| `app/store.py` | 会话配置读写（`~/.remote-folder/sessions.json`）与系统钥匙串/凭据管理器（`keyring`）密钥存取。 |
| `app/keys.py` | 「一键配置密钥」：生成或复用本机专用 `ed25519` 密钥，并将公钥追加到远端 `~/.ssh/authorized_keys`。 |
| `app/opener.py` | 远程文件本地缓存打开与后台监视线程：检测本地保存变化并自动写回远程，失败时通过 `notices` 提示用户。 |
| `app/shell_open.py` | 跨平台调用系统默认程序与「打开方式」应用选择器（Windows / macOS / Linux）。 |
| `app/terminal.py` | 「打开 bash」功能：拼装系统 `ssh` 参数并拉起本机终端直接 `cd` 到当前远程目录，支持在已保存密码时自动填充登录。 |
| `app/stats.py` | 读取远端 Linux `/proc/stat` 与 `/proc/meminfo` 计算 CPU 与内存占用，供底部状态栏监控展示。 |
| `app/downloads.py` | 一次性保存路径令牌签发/消费，以及下载历史记录管理。 |
| `app/pick_file.py` | 跨平台本地文件选择对话框（用于选择 SSH 私钥路径等）。 |
| `app/remote_path.py` | POSIX 远程路径拼接、安全文件名/相对路径校验、权限字符串格式化。 |
| `app/home.py` | 应用数据目录 `~/.remote-folder` 定位与过期缓存清理。 |
| `app/notices.py` | 线程安全的后台通知队列，由前端轮询 `/api/notices` 弹出 toast。 |

### 3.2 前端界面（`static/`）

| 文件 | 职责说明 |
| --- | --- |
| `static/index.html` | 单页布局骨架：左侧连接栏、顶部工具栏、面包屑/可编辑地址栏、文件表格、底部状态栏与监控面板、通用弹窗和上传队列模板。 |
| `static/app.js` | 全部前端状态与交互：多会话视图缓存、列表排序/筛选/多选（Click / Shift / Ctrl|Cmd）、右键菜单（`entryMenu`）、拖拽与队列上传、下载进度、提权弹窗、监控轮询、键盘快捷键。 |
| `static/file-icons.js` | 基于后缀与类型的轻量内联 SVG 文件图标映射。 |
| `static/style.css` | 桌面风格界面样式、响应式侧栏与弹窗/右键菜单样式。 |

### 3.3 测试与打包发布（`tests/`、`scripts/`、根目录）

| 路径 | 职责说明 |
| --- | --- |
| `tests/test_api.py` | API、连接、文件操作、上传/下载、提权删除等核心后端集成测试（基于 `tests/sftp_stub.py`）。 |
| `tests/test_pool_elevation.py` | 连接池中 `sudo` / `su` 提权切换与通道隔离测试。 |
| `tests/test_terminal_password.py` | 「打开 bash」命令生成与自动填密逻辑测试。 |
| `tests/test_packaging_runtime.py` | 打包运行环境与 WebView 后端选择测试。 |
| `tests/test_browser_drop.py` | Playwright 端到端测试：拖拽文件夹、上传队列勾选、长路径面包屑编辑。 |
| `tests/test_elevation_ui.py` | Playwright 前端交互测试：提权弹窗/监控面板、多选右键删除等 UI 流程。 |
| `tests/elevation/` | Linux Docker 环境下的真实 `su` 认证验证。 |
| `build.ps1` / `remote-folder.spec` | Windows x64 单文件 EXE PyInstaller 打包配置。 |
| `build.sh` / `remote-folder-linux.spec` | Linux x64 单文件 PyInstaller 打包配置。 |
| `build-mac.sh` / `remote-folder-mac.spec` | macOS arm64 `.app` 与 `.zip` PyInstaller 打包配置。 |
| `scripts/smoke-test.*` / `scripts/publish-release.sh` | 脱离源码目录的成品冒烟测试与 GitHub Release 发布脚本。 |
| `.github/workflows/windows-release.yml` | CI/CD 流水线：运行三平台测试、构建、冒烟检查，并在 `v*` 标签上自动发布多平台安装包与 `SHA256SUMS.txt`。 |

## 4. 开发与修改注意点

- **多选操作一致性**：右键打开菜单时，如果目标行已在 `state.selected` 中应保留多选集合，`entryMenu()` 中的批量动作（删除、下载、复制路径）需直接读取当前选中项，不要覆盖 `state.selected`。
- **原生保存对话框线程模型**：`pywebview` 在 macOS（Cocoa）和 Linux（GTK）下的 `window.create_file_dialog()` 内部已自带主线程派发与信号量等待，必须在后台工作线程直接调用，**切勿**再用 `performSelectorOnMainThread` 或 `GLib.idle_add` 转发到 GUI 主线程（否则必然触发主线程自死锁）；同时通过锁与前端状态防止重复弹出。
- **下载直写目标目录**：带 `saveToken` 下载时，临时文件直接写入目标目录（`.rf-download-*`）并在完成后用 `os.replace()` 原子落盘，避免大文件占满系统 `/tmp` 和二次拷贝。
- **SSH 连接参数**：`app/pool.py` 使用 Paramiko 直连，不解析 `~/.ssh/config`；私钥路径需要真实文件路径。
- **打包体积原则**：不要引入重型前端构建链或内置浏览器运行时，保持各平台复用系统原生 WebView。
- **跨平台测试**：修改 `static/app.js` 交互后建议补充 `tests/test_elevation_ui.py` 或 `tests/test_browser_drop.py` 用例；修改后端逻辑后运行 `tests/test_api.py` 及对应 `unittest` 用例。

## 5. 开发、提交与发布流程规范

1. **同步基线**：修改代码前先确认本地 `main` 与 `origin/main` 同步，避免基于过期提交开发。
2. **本地验证**：改动完成后，按改动范围完成语法检查与测试验证（后端运行 `tests/test_api.py` 及相关 `unittest`；前端验证 `static/app.js` 语法与行为并补充/更新 UI 测试用例）。
3. **验证通过后自动提交并推送**：
   - 验证通过后，直接执行 `git add`（仅暂存本次任务相关文件，严禁提交无关目录、临时文件或 macOS `._*` 文件）、`git commit` 与 `git push origin main`，无需再次询问。
   - 推送到 `main` 后由 GitHub Actions 自动执行三平台构建与测试。
4. **禁止自动发布新版本**：
   - **不要**自动创建或推送 `v*` 版本标签（`git tag v*` / `git push origin v*`），也**不要**自动创建或修改 GitHub Release。
   - 只有在用户明确要求发布新版本（通常在确认 `main` 的 Actions 构建通过后），才执行打 tag 与发布流程。
