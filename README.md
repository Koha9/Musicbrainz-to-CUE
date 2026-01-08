为了解决 EAC 抓取的到CUE文件时，字段过长时会出现乱码并截断的问题，基于过去从Musicbrainz上拉数据下来的python脚本，让Copilot编写了此脚本从 MusicBrainz 获取专辑和曲目信息并写入 CUE 文件。
整个项目只有这段话是人打的...下面的README都是AI生成的，请自行甄别使用。


# musicbrainz_to_CUE

把 MusicBrainz 的 release 信息写入到现有的 CUE 文件（专辑/曲目元数据），并可导出曲目标题列表。

- 从 MusicBrainz release URL 或本地 release JSON 读取数据
- 输出曲目列表到 `track_titles.txt`（可选）
- 将专辑/曲目 `TITLE`、`PERFORMER`、`REM DATE`、`REM COMPOSER` 写回到 CUE（安全校验：曲目数不匹配则不写）

## 目录

- `mb_cue_writer.py`：核心实现（建议从这里复用）
- `musicbrainz_to_CUE.ipynb`：参数区 + 调用示例（适合交互使用）

## 安装

建议使用虚拟环境（conda/venv 均可）。

```bash
pip install -r requirements.txt
```

> 注：本项目依赖 `requests` 用于访问 MusicBrainz Web Service。

## 快速开始（Notebook）

打开 [musicbrainz_to_CUE.ipynb](musicbrainz_to_CUE.ipynb)，按顺序执行：

1. 在第 1 个单元格里修改参数：
   - `MB_SOURCE`：MusicBrainz release 页面 URL（例如 `https://musicbrainz.org/release/<mbid>`），或本地 JSON 文件（如 `track.json`）
   - `CUE_PATH`：你要写入的原始 `.cue` 路径
   - `DISC`：多碟时填写 1/2/3...；填写 `None` 会在控制台提示交互选择
2. 运行第 2 个单元格：
   - (可选) 生成 `track_titles.txt`
   - 写出一个新文件：`<原名>-fix.cue`

## 用法（Python 代码调用）

你也可以在自己的脚本中直接调用：

```python
from pathlib import Path
from mb_cue_writer import extract_track_titles, write_musicbrainz_to_cue

MB_SOURCE = "https://musicbrainz.org/release/<mbid>"
CUE_PATH = Path("/path/to/album.cue")

# 导出曲目标题（可选）
text = extract_track_titles(MB_SOURCE, output_file="track_titles.txt")
print(text)

# 写入 CUE（会生成 album-fix.cue）
write_musicbrainz_to_cue(source=MB_SOURCE, cue_path=CUE_PATH, disc=1)
```

## 写入规则与安全校验

- **曲目数必须一致**：CUE 中的 `TRACK` 数量必须等于所选 DISC 的曲目数，否则为避免写错，直接跳过写入。
- **REM DATE 必须精确到日**：只有当 MusicBrainz 的 `date` 为 `YYYY-MM-DD` 才会写入 `REM DATE`，否则本次不写入。
- **输出文件**：默认写到同目录 `name-fix.cue`，不会覆盖原文件。

## MusicBrainz 访问说明

- 访问 Web Service 时会设置 `User-Agent`，并在请求前做了轻微 `sleep` 以避免触发限流。
- 如果你要批量跑很多张专辑，建议进一步增加间隔，并把 `User-Agent` 里的联系方式改成你自己的。

## 常见问题

- **多碟专辑选哪张？**
  - 在 Notebook 里把 `DISC` 设为 `1/2/3...`。
  - 或设为 `None` 让脚本交互选择。

- **写入后发现乱码/引号问题？**
  - CUE 输出默认用 UTF-8 写入；如你的工具链需要其他编码，可能需要在写入处调整。
  - 字符串会做基本的双引号转义处理。

