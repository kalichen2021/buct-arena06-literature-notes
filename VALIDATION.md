# 阅读面提取与笔记校验的本地验证记录

本记录只针对 `extract_anchors.py` 与 `validate_note.py` 在**本地真实论文**上的表现；不涉及平台的 3 个固定案例，也未提交或上传。

## 一、阅读面提取（六篇真实论文）

| 论文 | 页数 | 检测章节 | 图/表锚点 | 编号参考文献 |
|---|---:|---:|---:|---:|
| YOLO（1506.02640） | 10 | 16 | 9 | 31 |
| ResNet（1512.03385） | 12 | 16 | 22 | 45 |
| Attention（1706.03762） | 15 | 21 | 9 | 37 |
| BERT（1810.04805） | 16 | 24 | 13 | 0 |
| GAN（1406.2661） | 9 | 7 | 5 | 30 |
| 清华中文综述（2018，双栏） | 7 | 11 | 7 | 29 |

说明：

- 中文章节（`1 行人检测`、`1.1 基于…`、`第2章`）与英文编号标题（`1. Introduction`、`3.1 Model Architecture`）均可检出；双栏页经 x 像素覆盖率切栏后正确按栏排序。
- 章节检测是**启发式**的：无编号的 run-in 标题（如 BERT 的 `3 BERT`、Attention 的 `Model Architecture`）可能漏检，脚注或表头（如 `4 Deeper non-bottleneck…`、`20 ResNet-20…`）可能误报。因此 `SKILL.md` 明确要求 Agent 以原文为准补全/修正章节，并用 `validate_note.py` 的 quote 回验兜底。
- BERT 的参考文献以作者—年份无编号格式给出，编号参考文献为 0 属正常，不是缺失。

## 二、笔记校验（端到端）

对 ResNet 手写的最小笔记（11 个 `source` 锚点，均带真实页码与逐字引用）：

- 正向：`validate_note.py` 返回 `ok: true`，11 个锚点全部通过，`quote` 均在该页文本中找回。
- 负向：把其中一条 `quote` 改成论文中不存在的句子，脚本返回 `ok: false` 并报 `quote not found on page 2`。

结论：`quote` 逐字回验机制能拦截“把转述或想象写成原文引用”的情况。

## 三、扫描件 OCR 路径

`extract_anchors.py --ocr` 已实装：对 `scanned_pages` 逐页渲染（200 DPI）→ `pytesseract.image_to_data` → 按置信度过滤（<30 丢弃）→ OCR 词带 `ocr_confidence` 与坐标回填为阅读面区块；语言先试 `eng+chi_sim`，再回退 `eng`。

本机无 `pytesseract`/tesseract，因此只验证了**显式失败路径**：对两页纯图像 PDF 运行 `--ocr`，输出 `ocr.errors = ["No module named 'pytesseract'"]`、`ocr.applied_pages = []`、`scanned_pages = [1,2]`、每页 0 个文本块——即“不伪造 OCR 结果、如实标记失败”。真实 OCR 识别质量需在有 tesseract 的运行时另行验证。

## 四、仍存在的限制

- 章节/图题/参考文献检测均为规则启发式，召回不保证 100%；这是辅助锚点，最终章节结构以模型阅读原文为准。
- 扫描件/OCR 的真实识别质量本机未验证；`--ocr` 代码路径已就位，缺 tesseract 时显式失败并由运行时 `ocr-tool` 接管。
- `validate_note.py` 只做**结构 + 锚点 + quote 回验**，不评判语义正确性；语义仍需模型依据原文判断。
- 本地指标不能预测平台 3 个固定案例或人工评审的结果；本目录目前**未提交、未上传**。
