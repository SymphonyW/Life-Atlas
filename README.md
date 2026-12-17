# Life Atlas · 成就与电影墙

Windows 桌面应用。你可以用「成就图册」给一次难忘的经历配上文字和图片，也可以用「电影墙」整理看过的电影封面，选择预设或自定义排版，导出一张带画框、没有任何文字的电影墙 PNG。

双击 `dist/Life Atlas/Life Atlas.exe` 运行。请保留整个 `Life Atlas` 文件夹（其中的 `_internal` 是运行所需的依赖），不要只单独复制 exe。也可以从项目目录运行 Python 源码：

```powershell
py -3 -m pip install -r requirements.txt
py -3 life_atlas.py
```

## 成就图册

- **导入图片**：点击或拖入图片。支持 JPG、PNG、WebP、BMP、GIF 和 TIFF。动图取第一帧。
- **保存成就**：点击「保存成就」或按 `Ctrl+S`。以后可以在左侧档案选中该条记录，继续编辑或再次导出。名称和原始图片一起存入 SQLite，移动或删除电脑上的原文件后，已保存的成就仍可打开。
- **导出 PNG**：点击「导出 PNG」或按 `Ctrl+E`。图片宽度为 1200 像素，内容图片按比例缩放。极长的竖图会按比例缩小并居中，透明区域以深色填充。

首次打开成就图册时的示例图保存在 `assets/example.jpg`，由内置图像生成工具根据以下提示制作。

> Create a single landscape-format photorealistic editorial photograph for the example achievement ‘第一次在山里等日出’. A tiny lone hiker in a muted mustard jacket stands at the lower left on a near alpine ridge looking across a vast dark spruce valley and several layers of blue and violet mountain ridges. A modest band of muted apricot sunrise breaks through clouds at the horizon. Wide 3:2 shot, natural lighting and texture, subtle film grain, deep navy shadows, detailed believable ridges, no visible sun disk, no text, no watermark, no UI, no border.

## 电影墙

1. 点击顶部导航的「电影墙」进入电影墙工作区。左侧是本地片单，中间是实时预览，右侧是排版和导出设置。
2. 点击「添加电影封面」可一次选择多张图片，也可以把一张或多张封面、甚至整个文件夹拖到左侧片单。支持 JPG、PNG、WebP、BMP、GIF 和 TIFF；单张不超过 40 MB，文件夹一次最多导入 300 张。封面会按需居中裁切，文件名为 `千与千寻 (2001).jpg`、`Dune.2021.1080p.jpg` 这类形式时会自动推测片名和年份，导入后都可以修改。
3. 选中影片后，可在右侧修改片名和年份、用 ↑ / ↓ 调整顺序，或点击 **「移除封面」** 删除上传错的封面（也可以选中片单后按 `Delete` 键）。移除前会弹出二次确认，确认后只影响该影片；片名和年份只用于整理本地片单，不会出现在画面上，顺序会实时反映到预览里。
4. 默认是参考图风格的 **黑墙画框**：6 列近方形封面、深色立体画框、纯黑背景。另有 3 种内置预设：**白墙画框、黑墙海报、白墙留白**。选中预设后还可以继续微调，改动后会自动变成「自定义排版」。
5. 自定义项包括：2–8 列、封面比例（2:3、3:4、4:5、1:1、16:9）、裁剪填充或完整显示、间距、页边距、**画框粗细**、圆角、**背景（仅黑色和白色）**，以及导出宽度（1600 / 2400 / 3200 px）。间距、页边距、画框和圆角会随导出宽度等比缩放。导出的电影墙只有画框里的封面，不加标题、片名、年份、数量或任何其他文字。
6. 调好的排版可以点「保存样式」存到「我的 · 」样式里，之后随时选回；自定义样式也可以删除。当前排版和自定义样式会自动保存在本地，下次打开继续使用。
7. 点击「导出电影墙 PNG」或按 `Ctrl+E` 导出。预览和导出的底部会显示最终像素尺寸。片单很多时如果画布超过安全上限，应用会提示降低导出宽度或减少列数，而不是让导出失败。

### 数据与备份

所有数据都保存在同一个本地 SQLite 文件 `achievements.sqlite3`：成就记录、电影片单、封面、排版设置和自定义样式。导入的封面会统一处理为长边不超过 1600 像素的 JPEG 存入档案。退出应用后，复制数据目录中的 `achievements.sqlite3` 即可备份全部内容；成就图册左下角的「打开数据目录」可以找到该文件。

## 开发与测试

依赖：

```powershell
py -3 -m pip install -r requirements.txt
```

运行自动化测试（需要另外安装 `pytest`）：

```powershell
py -3 -m pytest -q
```

测试使用 Qt 的 offscreen 平台，不需要弹出窗口。电影墙的排版与渲染在 `movie_wall.py`，界面在 `wall_ui.py`，数据表与读写方法在 `storage.py`。

调试或做自动化验证时，可以用环境变量 `LIFE_ATLAS_DATA_DIR` 指定一个临时数据目录，避免改动日常档案。

重新打包：

```powershell
py -3 -m PyInstaller "Life Atlas.spec" --noconfirm
```

打包结果为目录版 `dist/Life Atlas/Life Atlas.exe`，无需临时解压，启动比单文件版更稳定。
