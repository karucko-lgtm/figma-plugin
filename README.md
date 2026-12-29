# MaskRefine · figma插件

在 Figma Design 原生画布上精修图像分割掩码。插件把当前图片作为锁定底图，把标注转换成可编辑的矢量图层。用 Figma 的钢笔、节点和布尔运算修边，完成后在面板内预检并写回本地。

- **多数据集** 支持切换目录、筛选、搜索和继续上次的进度。每个数据集独立保存标注状态和备份。
- **原生编辑** 单击实例定位，调整叠加不透明度，在插件面板翻页。未编辑的实例沿用原始像素。
- **保存保护** 同步前检查图像、版本、数据集和实例变化。清空整张掩码需要额外确认。原图不改写。

## 支持的目录

| 类型 | 所需内容 | 写回范围 |
| --- | --- | --- |
| PNG 掩码 | `images/` 和 `masks/` 或 `masks_class/` | 对应的 PNG |
| 双掩码 | `images/`、`masks/`、`masks_class/` | 二值和类别 PNG |
| SAM 裂缝数据集 | 双掩码目录、`instances/` 和兼容的 `manifest.csv` | 两套 PNG、实例 JSON 和清单对应行 |

最简示例为 `images/train/001.jpg` 与 `masks/train/001.png`。普通掩码支持单通道或索引色 PNG，0 为背景。若 255 表示忽略区域，请先转换标注。SAM 模式使用本项目特定的清单和实例结构，可参考 [合成样本生成代码](verify.py)。

## Windows 安装

需要 Figma 桌面端、Node.js 22 或 24，以及带 Tk 的 Python 3.12。以下命令在 PowerShell 中运行。

```powershell
git clone https://github.com/karucko-lgtm/figma-plugin.git
Set-Location figma-plugin
npm ci
npm run build
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

构建会在本机生成 `local.key`、`plugin/code.js` 和 `plugin/ui.html`。**请勿分享本机密钥或构建后的 ui.html**，面板用这组凭据访问本机文件连接。

### 启用本机文件连接

插件使用 Windows 文件连接模块选择目录、备份和同步文件。已在 Figma 启动流程中接入 `figma_files.serve_session(pid)` 的用户可以跳过此步。仓库不包含桌面汉化工具。

其他用户请先打开 Figma 设计文件，在项目目录的 PowerShell 中执行以下命令。连接随 Figma 主进程结束，不会打开另一个编辑器。

```powershell
$figmaProcess = Get-Process -Name Figma | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $figmaProcess) { throw "请先打开 Figma 桌面端" }
.\.venv\Scripts\python.exe -B -c "import figma_files,sys; figma_files.serve_session(int(sys.argv[1]))" $figmaProcess.Id
```

保留此终端。文件连接仅监听本机的 `127.0.0.1:17653`。如需停止，请先等待同步结束。

### 在 Figma 中使用

1. 在 Figma 设计文件中选择「插件 → 开发 → 从 manifest 导入插件」，选中 `plugin/manifest.json`。
2. 在「插件 → 开发」中运行「CrackRefine · 裂缝精修」。为兼容已导入的开发插件，菜单沿用原名称，面板标题为 **MaskRefine**。
3. 点击文件夹图标选择数据集，选择一张图并确认导入。编辑后点击「预检保存」，核对变化后再确认同步。

**数据提示**　选择目录只建立本地索引。导入的图片和标注将进入当前 Figma 文件，可能同步到云端、保留在历史中并对协作者可见。建议先用副本验证工作流程。详见[使用说明](使用说明.md)。

## 测试

构建后可运行以下命令。测试使用合成样本、临时备份和模拟画布，无需个人数据集。界面测试还需要本机安装 Chrome。

```powershell
.\.venv\Scripts\Activate.ps1
npm test
python -m pip install playwright
npm run test:ui
```

## 本地文件

`datasets.json` 记录最近使用的路径，`dataset-state/` 和原版本的 `state/` 存储进度、实例缓存和备份。上述数据均由本机管理，不随仓库分发。模型适配接口见 [models.py](models.py)，默认未安装或调用推理模型。
