# Quanah Cube

适用于 Windows 10/11 x64 的 Quanah 魔方工具。

[下载最新版 Windows 便携包](https://github.com/awesomejiang/auto-cube/releases/latest/download/Quanah-Cube-Windows-x64.zip)

1. 用下文的 Windows 构建脚本生成桌面便携包，解压整个文件夹，双击 `Quanah-Cube.exe` 并确认 Windows 的管理员权限提示。
2. 在游戏里打开带 **Reset x1** 的魔方结果页。
3. 用下拉菜单添加目标词条，例如 `STR`、`STR|ALL`，第三条留空。点词条标签可移除。需要在右侧 CP 增加时也停下，就勾选 **CP 增加时停止**。清空全部词条并勾选该项可只按 CP 判断。
4. 点 **开始重洗**，在 5 秒内切回游戏。材料由游戏检查。

三个条件可以用 AFTER 中的任意顺序满足，每条实际词条只能匹配一个条件。`ALL` 表示全属性，留空表示任意词条。可选类别参考 [MathBro 的魔方计算器](https://brendonmay.github.io/cubingCalculator/)。

最多可设置五组目标，任一组完整命中就停。例如第一组填写 `DROP`、`DROP`、留空，第二组填写三个 `STR`，即可同时等双掉率或三条 STR。

自动洗火焰时，先打开 **Bonus Stats** 的 BEFORE / AFTER 结果页，再点击 **开始 Auto Flame**。右侧 Combat Power Change 高于左侧时，工具会停在结果页，等你手动选择 AFTER。

`ATT` 和 `MATT` 匹配百分比物攻和魔攻。冷却缩减可分别选 **CDR -1 秒** 或 **CDR -2 秒**（命令行输入 `CD1` 或 `CD2`）。冷却条件按总秒数计算，例如两个 -1 秒条件可以由一条 -2 秒满足。

Windows 本地构建还附带 `Quanah-Cube-CLI.exe`。命令行菜单如下。

- **1** 右侧 CP 增加时停止。
- **2** 命中目标词条时停止。
- **3** 命中目标词条或右侧 CP 增加时停止。

命中停止条件时会播放上扬提示音，停在结果页等你手动选 AFTER。按住 F8 或切出游戏也会停止。词条模式下，如果读数始终无法确认，程序会停止重洗。

AFTER 会逐行比对词条模板，需要补读的行用 OCR 识别。若已知词条足以排除目标，可跳过其余行。连续两帧读数一致后才会进入下一轮。

每次按键后等待约 0.2 秒，随机浮动 ±0.04 秒。实际间隔还会加上截图识别和服务器响应时间。工具识别到 `Please try again later.` 后会短暂等待，再按回车关闭提示。识别区域按参考画面的客户区比例设置。

## 构建便携包

桌面版会在启动时检查 GitHub Releases，也可点「检查更新」。有新版时，空闲状态下点「更新并重启」，程序会校验签名和 ZIP 的 SHA-256，再替换便携目录中的程序与运行时。旧版本需要手动换一次新版便携包。

发布更新时，将桌面端的 Cargo 和 Tauri 版本改为相同的版本号，重新构建 Windows ZIP，然后在 PowerShell 7 运行 `./sign-update.ps1 -Version <版本号>`。在对应的 `v<版本号>` GitHub Release 上传 ZIP、`update.json` 和 `update.json.sig`。签名私钥默认保存在本机 `%LOCALAPPDATA%\QuanahCubeSigning\release-key.pk8`，请妥善备份。

### Windows 10/11 x64

安装 Go、带 `py` 启动器和 pip 的 Python 3、7-Zip、Node.js（22.12 或更高版本）、Rust MSVC 工具链和 Visual Studio 的 C++ 桌面开发组件。将 Go、Node.js 和 Cargo 加入 PATH。7-Zip 可安装在默认位置，也可将 `7z.exe` 或 `7zz.exe` 加入 PATH。桌面界面运行时需要 Microsoft Edge WebView2。在仓库目录打开 PowerShell 后执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

解压 `dist/Quanah-Cube-Windows-x64.zip`，打开解压目录中的 `Quanah-Cube.exe` 试读。桌面界面采用 Tauri 2、React 19、TypeScript 和 Vite。

### Linux

安装 Go、Python 3 和 pip、7-Zip（`7zz`）、curl、zip、unzip 和 sha256sum 后执行 `./build.sh`，交叉构建 Windows 命令行便携包。

两个脚本都在 `dist/` 生成 ZIP，内含 Python 3.12.10 和 Tesseract 5.4.0 英文识别运行时。

发行包已通过 ZIP 完整性检查。Windows 游戏中的识别和按键仍需实测。
