# 更新日志

按 `main` 的推送记录倒序排列。早期没有本地推送记录的更新按提交列出。

## v0.1.3

- 全属性计入单一主属性时按 1.15 倍折算。自定义总和仍须严格超过门槛才命中。

## v0.1.2

- 增加自定义主属性总和门槛。只有总和严格超过设置值才命中，全属性计入单一主属性时按 1.1 倍折算。
- 改进不同窗口比例下等比例居中的重洗确认框识别。

## 2026-12-13

- Windows 便携版加入签名更新。启动时检查 GitHub Releases，确认后下载、校验并重启。
- 增加可编辑的单次启动重洗上限，默认 99,999 次。达到上限后检查最后一轮结果并停止。
- 修复低对比度 CP 读数多出一位导致的误判。首次确认框迟迟未出现时，只有结果页保持不变才会补按一次 Reset。
- 更新 Windows 便携 ZIP 和 SHA-256 校验文件。

## 2026-12-11

- 左侧为 Unique 时，自动重洗直到右侧升到 Legendary，再停下等待手动选择 AFTER。潜能等级 OCR 可容忍少量拼写误差。
- 增加成功和报错共用的提示音量滑条。默认 50% 对应原版满音量，滑条上半段可进一步提高音量。更新 Windows 便携包和 SHA-256 校验文件。

## 2026-12-07

- 结果页定位增加放大识别的回退，提高较小或偏移的 BEFORE / AFTER 面板识别率。无法解析的词条会换一种对比度重读，截断的「概率忽略伤害」词条可识别为任意词条。更新 Windows 便携包和 SHA-256 校验文件。

## 2026-12-01

- [`edfafbd`](https://github.com/awesomejiang/auto-cube/commit/edfafbd)。带数值的主属性目标默认按总和判断。全属性计入主属性时按 1.1 倍折算，涉及不同主属性的目标组合按原值计入。桌面端增加折算提示，更新 Windows 便携包和 SHA-256 校验文件。
- [`3df7e4a`](https://github.com/awesomejiang/auto-cube/commit/3df7e4a)。全属性可满足主属性百分比门槛，更新 Windows 便携包和校验文件。

## 2026-11-30

- [`27450e9`](https://github.com/awesomejiang/auto-cube/commit/27450e9)。确认框 OCR 加入模糊匹配，更新便携包和校验文件。
- [`b6f0e69`](https://github.com/awesomejiang/auto-cube/commit/b6f0e69)。更新 Windows 便携包和校验文件。新版 EXE 内嵌前端，可脱离本地开发服务器启动。
- [`fe93f6a`](https://github.com/awesomejiang/auto-cube/commit/fe93f6a)。加入 Auto Flame、马牌确认框、最多五组目标、装备等级和百分比门槛。改进 CP 和词条 OCR，区分命中与意外停止的提示音。

## 2026-11-26

- [`27b4feb`](https://github.com/awesomejiang/auto-cube/commit/27b4feb)。加快界面和词条识别，支持模板匹配、OCR 回退和提前排除目标。移除临时测试功能，加入详细日志开关。

## 2026-11-25

- [`b3741e7`](https://github.com/awesomejiang/auto-cube/commit/b3741e7)。加入 Tauri 桌面界面、目标词条设置和 OCR 重洗流程。
- [`1657698`](https://github.com/awesomejiang/auto-cube/commit/1657698)。合并 Windows 打包分支。
- [`e628f98`](https://github.com/awesomejiang/auto-cube/commit/e628f98)。在 README 加入 Windows 便携包下载链接。
- [`16bfabf`](https://github.com/awesomejiang/auto-cube/commit/16bfabf)。加入 Windows x64 便携 ZIP。
- [`80bae44`](https://github.com/awesomejiang/auto-cube/commit/80bae44)。初始版本，加入 Quanah 魔方自动重洗和 Windows 打包支持。
