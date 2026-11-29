# literature-structured-notes

面向「阅读10｜文献总结与结构化笔记」的 Skill：把真实论文转化为**可复核、可检索、可回链原文**的章节化结构化笔记。

## 目录

```
arena06_skill/
├── SKILL.md                    # Skill 本体：用途、七步协议、锚点格式、字段字典、异常、示例
├── README.md                   # 本文件
├── VALIDATION.md               # 真实论文本地验证记录
├── requirements.txt            # 可选依赖 PyMuPDF
├── GITHUB_URL.txt              # 公开作品链接（第一行）
├── scripts/
│   ├── extract_anchors.py      # 确定性阅读面提取：页码/区块/章节/图表/参考文献锚点
│   └── validate_note.py        # 校验笔记结构与锚点，quote 回验到原文页码
└── templates/
    ├── note.example.json       # 示意接口（标注为示例，非正式结果）
    └── note.example.md         # 示意人类可读笔记
```

## 一次完整调用

```bash
# 1) 建阅读面
python scripts/extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json
# 2) Agent 依据 SKILL.md 的七步协议生成 /app/work/note.json
# 3) 校验（quote 回验到原文）
python scripts/validate_note.py --note /app/work/note.json --surface /app/work/reading_surface.json
# 4) 落盘 /app/output/result.json（含 case_id、output_contract、status、sources、missing、uncertainty、change_log）
```

## 方法要点

1. **章节对齐**：`extract_anchors.py` 按编号/字体/题注规则检测章节标题，并在 CJK 无行距粘连时做行级切分；笔记按真实章节顺序逐章生成，不套通用摘要模板。
2. **字段化**：`paper_card` 固定六要素（研究问题、数据、方法条件、主要发现、结论、局限），多篇论文可并排比较；`knowledge_points` 归一化术语与别名，避免重复/矛盾。
3. **来源回链**：每条论断强制 `source = {page, section, block, quote}`；`quote` 逐字来自原文，`validate_note.py` 把 quote 回验到阅读面页码文本，防止伪造出处。
4. **双栏/中英文**：切栏用 x 像素覆盖率 + 中位数阈值；中文章节支持 `1 行人检测`、`1.1 基于…`、`第2章` 等格式；英文用编号 + Title Case + 功能词过滤避免把脚注当标题。
5. **诚实标注**：未报告/无法判断/冲突分别进 `missing`/`uncertainty`/`conflicts`，不把缺项写成事实。
6. **扫描件 OCR**：`extract_anchors.py --ocr` 对无文字层页面逐页渲染并调用 pytesseract，OCR 词带坐标/置信度回填成阅读面区块；缺 tesseract 时在 `ocr.errors` 显式失败并保留 `scanned_pages`，回退运行时 `ocr-tool`，不静默跳过。

## 依赖

- Python 3.9+（标准库）。
- `PyMuPDF`（可选）：阅读面提取。未安装时流程回退到运行时 `pdf-text-tool`，锚点退化为“页码 + 逐字引用”，仍可校验。
- OCR（可选）：`pytesseract` + `Pillow` + 系统 tesseract 二进制，用于 `--ocr`；未安装时脚本显式报错并保留 `scanned_pages`，交由运行时 `ocr-tool`。

## 限制

- `extract_anchors.py` 的章节检测是启发式的，可能漏检无编号 run-in 标题或误判脚注；因此 SKILL.md 要求 Agent 以原文为准补全章节，并用 `validate_note.py` 回验 quote。
- 扫描件/无文字层依赖 OCR；`--ocr` 路径已实装（渲染 + pytesseract + 坐标回填），但本机无 tesseract，只验证了“显式失败、不伪造”的路径，未做真实识别质量验证。
- 本 Skill 不联网、不调用外部 API；`quote` 逐字回验保证“找得回”，但不保证语义完全正确——语义判断仍需模型依据原文。
