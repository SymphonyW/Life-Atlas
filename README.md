# Life Atlas · 个人成就图册

Windows 桌面应用。输入成就名称、导入一张图片，就能预览并导出一张上方为成就徽章、下方为内容图片的 PNG。

双击 `dist/Life Atlas.exe` 运行。也可以从项目目录运行 Python 源码：

```powershell
py -3 -m pip install -r requirements.txt
py -3 life_atlas.py
```

- **导入图片**：点击或拖入图片。支持 JPG、PNG、WebP、BMP、GIF 和 TIFF。动图取第一帧。
- **保存成就**：点击「保存成就」或按 `Ctrl+S`。以后可以在左侧档案选中该条记录，继续编辑或再次导出。名称和原始图片一起存入 SQLite，移动或删除电脑上的原文件后，已保存的成就仍可打开。
- **导出 PNG**：点击「导出 PNG」或按 `Ctrl+E`。图片宽度为 1200 像素，内容图片按比例缩放。极长的竖图会按比例缩小并居中，透明区域以深色填充。
- **备份档案**：退出应用后，复制数据目录中的 `achievements.sqlite3`。点击左下角「打开数据目录」可找到该文件。

首次打开时的示例图保存在 `assets/example.jpg`，由内置图像生成工具根据以下提示制作。

> Create a single landscape-format photorealistic editorial photograph for the example achievement ‘第一次在山里等日出’. A tiny lone hiker in a muted mustard jacket stands at the lower left on a near alpine ridge looking across a vast dark spruce valley and several layers of blue and violet mountain ridges. A modest band of muted apricot sunrise breaks through clouds at the horizon. Wide 3:2 shot, natural lighting and texture, subtle film grain, deep navy shadows, detailed believable ridges, no visible sun disk, no text, no watermark, no UI, no border.
