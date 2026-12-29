# 2FA Authority

本地 TOTP 验证器。桌面端用 Python 3.10 + PySide6，Android 端用 Kotlin，两端功能对齐。

默认不联网、不上传密钥，也不依赖第三方 TOTP 库。局域网同步需要在设置里主动开启。

## 功能

- 账号列表、实时验证码、倒计时圆环、一键复制
- 扫码添加（摄像头默认关闭）或手动输入 `otpauth://` 链接
- 全局快捷键截图识别二维码，框选后点右下角 `✓` 确认
- 暗色 / 亮色主题、搜索、编辑与删除
- 救急码 / 恢复密钥管理
- 密码加密备份（`.2fab`），与 Android 端互通
- 同一局域网内同名设备自动发现并加密同步
- 桌面端数据由 Windows DPAPI 加密，Android 端由 Keystore 加密

支持 SHA1 / SHA256 / SHA512，6–10 位验证码，自定义周期（默认 30 秒）。

## 快速开始

桌面端（Windows）：

```bat
cd source
pip install -r requirements.txt
run.bat
```

Android 端（JDK 17 + Android SDK 34，SDK 路径写入 `source/android-app/local.properties`）：

```bat
cd source\android-app
gradlew.bat assembleDebug
```

现成的 Windows 与 Android 安装包在 `release/`。Windows 版是**单文件 EXE**（`2FAAuthority.exe`），不需要旁边的 `_internal` 目录；启动时自动把内置资源解压到系统临时目录，关闭后清理。

## 快捷键

| 按键 | 作用 |
| --- | --- |
| `Ctrl+Alt+A` | 截图识别二维码（默认，可修改） |
| `Ctrl+N` | 添加账号 |
| `Ctrl+F` | 聚焦搜索 |
| `Esc` | 清空搜索；截图时取消框选 |

## 目录

```
source/    全部源码：桌面端 Python、Android 端 Kotlin、测试与构建脚本
release/   已发布产物与 Android 签名密钥（不纳入版本库）
```

桌面端入口 `source/main.py`，Android 端入口 `source/android-app/app/src/main/java/com/twofa/authority/MainActivity.kt`。
自行构建 Windows 包：`cd source && scripts\build_desktop.bat`。
回归测试：`cd source`，逐个运行 `python tests\test_*.py`（部分测试需要 PySide6 与 Windows 环境）。

## 安全提示

- `release/signing/` 里是 Android release 签名密钥与明文口令，**不要公开或提交**。丢失后无法覆盖升级已安装的应用。
- 卸载应用、清理数据或换机可能丢失本地密钥；跨设备请使用密码备份或局域网同步，并另外保存网站提供的原始恢复码。
- 验证码复制到剪贴板后不会自动清除。

## 许可

MIT License，见 [LICENSE](LICENSE)。
# 2FA-Autority
