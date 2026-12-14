## v0.1.10 更新

- 多选文件后，右键点击已选项会保留整个选择。可以一次下载、复制路径或删除所有选中项。
- 修复了 macOS 和 Linux 上打开“另存为”对话框时窗口卡住的问题。下载时会在目标文件夹暂存文件，完成后再替换目标文件。
- SSH 登录失败时会提示具体原因。选错密钥文件或服务器拒绝密钥时，不再误提示输入私钥口令。

## 下载与使用

下载下方的程序即可使用。Windows 下载 **remote-folder.exe**，双击运行。Mac（Apple 芯片）下载 **remote-folder-macos-arm64.zip**，解压后把 `remote-folder.app` 拖进应用程序。若系统提示无法打开，在终端执行 `xattr -dr com.apple.quarantine remote-folder.app` 后再打开。Linux x64 下载 **remote-folder-linux-x64**，赋予执行权限后运行：

```bash
chmod +x remote-folder-linux-x64
./remote-folder-linux-x64
```

窗口底部可以打开「监控」，查看当前 Linux 主机的 CPU 和内存占用。取消勾选即停止读取，这个选择会被记住。

删除没有权限的文件时，可以选择 sudo 或 su root 完成本次删除。打开 bash 时，如果登录密码已经保存，终端里不会再问一次。Mac 会打开系统自带的「终端」。

- Windows 版适用于 Windows 10/11 64 位（x64），使用系统 WebView2。缺少时可安装[微软 WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/#download)。
- Mac 版适用于 macOS 14 及以上的 Apple 芯片（arm64），使用系统 WebKit。Intel 芯片的 Mac 不能使用这个文件，也不能使用 Linux 版。
- Linux 版适用于 Ubuntu 22.04 及更新的 64 位系统，使用系统 GTK 3 和 WebKitGTK。Ubuntu 22.04 可安装 `libgtk-3-0` 和 `libwebkit2gtk-4.0-37`；Ubuntu 24.04 若没有 4.0，安装 `libwebkit2gtk-4.1-0`。Linux 版不能在 Mac 上运行。
- 已内置 Python 和应用依赖，无需安装开发环境或下载源码。
- 单文件便携版，无需安装。启动时会自动解压内置组件，请等待窗口出现。
- 连接配置保存在用户目录的 `.remote-folder` 中。Windows 使用凭据管理器保存密码；Mac 使用钥匙串；Linux 在有 Secret Service 时使用系统密钥环。
- `SHA256SUMS.txt` 可用于核对下载文件的完整性。

文件管理与传输无需外部 SSH 程序；可选的「打开 bash」功能调用系统里的 OpenSSH 客户端。

GitHub 自动提供的 `Source code` 压缩包是源码，直接使用程序只需下载上面的程序文件。
