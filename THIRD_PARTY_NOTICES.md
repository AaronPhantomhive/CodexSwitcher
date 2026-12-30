# Codex Switcher 第三方软件声明

Codex Switcher 自有代码使用 [MIT 许可证](LICENSE)。各组件由其原作者及贡献者持有版权，适用各自的许可条款。本文按当前依赖清单编写。发布物中的实际版本和附带的插件也需要核对。

## Qt、PySide6 和 Shiboken6

本程序使用 The Qt Company Ltd. 及其贡献者开发的 Qt、PySide6 和 Shiboken6。此项目按 **GNU LGPL 第 3 版**使用下列组件。请一并阅读 [LGPL v3 全文](licenses/LGPL-3.0-only.txt) 和 [GPL v3 全文](licenses/GPL-3.0-only.txt)。Qt for Python 的接口声明包含 Copyright (C) 2022 The Qt Company Ltd.，详细版权声明见相应源文件。

| 组件 | 版本 | 用途与上游对应源码 |
| --- | --- | --- |
| PySide6-Essentials、Shiboken6 | 6.8.3 | Python 绑定与运行时支持。[Qt for Python 6.8.3 源码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/pyside-setup-everywhere-src-6.8.3.tar.xz) |
| Qt Base | 6.8.3 | Qt Core、GUI、Widgets 和平台支持。[Qt Base 6.8.3 源码](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtbase-everywhere-src-6.8.3.tar.xz) |
| Qt SVG | 6.8.3 | SVG 图标渲染。[Qt SVG 6.8.3 源码](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/qtsvg-everywhere-src-6.8.3.tar.xz) |

本仓库不包含对上述库的源代码补丁。其余模块和内嵌组件可参见 [Qt 各模块对应源码目录](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/)、[Qt 第三方组件声明](https://doc.qt.io/qt-6.8/licenses-used-in-qt.html) 和 [Qt for Python 许可说明](https://doc.qt.io/qtforpython-6.8/licenses.html)。

### 替换库与运行修改后的程序

用户可以依照 LGPL v3 修改或替换这些库，重新组合应用并运行，也可为调试这些修改进行逆向工程。本项目不要求使用原版签名，不限制这些权利。

1. 取得与目标版本对应的 Codex Switcher 源码及本文件列出的库源码。用与目标 Python 和 Windows 架构兼容的工具链生成替代库。可参考 [Qt for Python 构建文档](https://doc.qt.io/qtforpython-6.8/building_from_source/index.html)。
2. 在源码根目录用 Python 3.12 创建新的虚拟环境。安装 tomlkit 及与替代 Qt 匹配的 Shiboken6、PySide6 Essentials wheel。将下例中的两个占位路径替换为自己的实际文件。
3. 用该虚拟环境直接运行应用。修改后的依赖无需覆盖原有 Windows EXE。无需原开发者的密钥或发布权限。

```powershell
py -3.12 -m venv .venv-custom
.\.venv-custom\Scripts\python.exe -m pip install tomlkit==0.13.3 "路径\shiboken6-替代版本.whl" "路径\PySide6_Essentials-替代版本.whl"
.\.venv-custom\Scripts\python.exe -c "from PySide6.QtCore import qVersion; print(qVersion())"
.\.venv-custom\Scripts\python.exe app.py
```

如果需要重建单文件程序，请在单独的源码副本里把 requirements.txt 中两个绑定库的固定版本改成上述本地 wheel 路径，在对应环境使用 tools/build.ps1 中的构建步骤。安装依赖时注意避免将替代库覆盖为原始发行版。不要直接修改临时解压的 DLL。

## 其他依赖与运行时

| 组件 | 说明 | 许可证 |
| --- | --- | --- |
| tomlkit 0.13.3 | TOML 读写。Copyright (c) 2018 Sébastien Eustace | [MIT 原文](licenses/tomlkit.txt) |
| CPython 3.12 | Python Software Foundation 及其他权利人。源码运行时由用户提供解释器，Windows 单文件程序会包含解释器。 | [开发环境 3.12.10 的许可与内嵌组件声明](licenses/Python-3.12.10.txt)。构建时附加实际解释器的 LICENSE.txt |
| PyInstaller 6.19.0 | 用于构建。PyInstaller Development Team、Giovanni Bajo 和早期贡献者。引导程序适用额外例外，运行时钩子采用 Apache 2.0。 | [上游许可、例外与相关条款](licenses/pyinstaller.txt) |

Codex 和 ChatGPT 桌面应用由用户另行安装。此项目不分发它们的安装包或登录凭据。

## 发布者核对清单

- 核对最终 Windows 文件中的 Qt DLL、平台插件、图像插件、Python 运行时和嵌入的第三方组件，逐项保留相应版权和许可声明。若模块、版本或补丁变化，同步更新本文件和对应源码。
- 随程序保留本声明、许可证全文、可运行的同版本应用源码和重建说明。设置页应能直接读取随附许可。核对实际 CPython 版本与构建时附加的许可证一致。
- 按选择的许可方式为接收者提供实际分发库的完整对应源码，包括修改和必要构建脚本。建议在同一下载位置提供准确版本并维持可用性。上述上游链接用于定位原始源码，发布者仍需落实对应源码的交付和持续可用性。
- 从干净环境验证用户可以替换受 LGPL 约束的库并运行应用，保留核对结果。单文件封装本身不能代替这项验证。

参考 [Qt 开源许可义务](https://www.qt.io/development/open-source-lgpl-obligations) 和 [PyInstaller 许可说明](https://pyinstaller.org/en/stable/license.html)。
