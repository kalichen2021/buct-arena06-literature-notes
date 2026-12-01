---
name: literature-structured-notes
description: 把一篇科研论文转化为可检索、可比较、可回链原文的章节化结构化笔记（论文卡片＋章节笔记＋知识点清单＋锚点）。当任务要求总结论文、提取研究问题/数据/方法/结果/结论/局限、写文献笔记，或按原文回答问题并给出依据时使用。Use when the task is to summarize a paper, extract structured literature notes, answer questions about a paper with evidence, or build a reusable note whose every claim points back to the source.
---

# 文献总结与结构化笔记（Anchored Chapter Note）

## 1. 用途与设计目标

本 Skill 把一篇真实论文变成**可复核、可检索、可继续加工**的结构化笔记，而不是一段压缩后的通读摘要。它同时回答四个问题：

| 问题 | 本 Skill 的对应做法 |
|---|---|
| 对得上 | 章节笔记严格按论文**自身章节标题与顺序**逐章生成，不套通用摘要模板 |
| 留得住 | 论文卡片固定记录**研究问题、数据、方法条件、主要发现、结论、局限**六要素，缺什么标什么 |
| 找得回 | 每条论断都带 `source` 锚点（页码 + 章节 + 区块 + 原文引用），引用必须逐字来自原文 |
| 用得上 | 输出为严格 JSON（可检索/可比较）+ Markdown（可编辑），并由校验脚本机器复核 |

允许只聚焦其中一个问题，但本 Skill 默认给出可运行的完整最小成果。

## 2. 触发条件

- 任务要求“总结论文 / 结构化笔记 / 文献卡片 / 章节摘要 / 知识点清单 / 提取研究问题或方法结论 / 回答论文问题并给依据”。
- 输入是 `/input/case.json` + `/input/task.md` + 一篇真实论文 PDF。
- 需要把“阅读结果”写成能回到原文定位、能继续加工的结构化结果。

## 3. 运行时输入输出

| 位置 | 内容 |
|---|---|
| `/input/case.json` | `case_id`、`output_contract`（本案例必须返回的字段）、材料路径提示 |
| `/input/task.md` | 本案例的具体要求（先读，确认要回答的问题或要提取的字段） |
| 论文 PDF | 由 `case.json` 指向；**以实际文件为准**，不依据文件名/标签猜测内容 |

最终必须写入：

- `/app/output/result.json`：包含 `case_id`、`output_contract` 的全部字段、`status`、`sources`、`missing`、`uncertainty`、`change_log`，以及本 Skill 的结构化笔记（`paper_card`/`chapters`/`knowledge_points`/`answers`）。
- `/app/output/note.md`：人类可读、可继续编辑的 Markdown 版笔记（可选但建议）。

## 4. 核心协议：七步生成带锚点的章节笔记

按顺序执行，缺一步都要在 `change_log` 里说明。

### 第 0 步　读约束
读取 `/input/case.json` 与 `/input/task.md`：记下 `case_id`、`output_contract` 的字段名、PDF 实际路径、以及任务要回答的问题。

### 第 1 步　建“阅读面”
运行确定性提取脚本，得到可引用的页码/区块/章节锚点：

```bash
python scripts/extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json
# 扫描件/无文字层时加 --ocr，逐页渲染 + pytesseract 识别并回填锚点：
python scripts/extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json --ocr --ocr-dpi 200
```

`reading_surface.json` 含：`sections`（检测到的章节标题）、`figures_tables`（图/表编号与页码）、`references`（编号参考文献）、`pages[].blocks[].{id,page,kind,text,lines}`（按阅读顺序、带坐标与区块 id 的文本块）。

若脚本因缺 PyMuPDF 失败：改用运行时 `pdf-text-tool` 逐页取文本，按同一规则（编号标题、图/表题注、`[N]` 参考文献）手工重建章节与锚点，并在 `change_log` 记录“fallback=pdf-text-tool”。**不得**因脚本失败就放弃锚点。

### 第 2 步　顺序读原文
按章节顺序读论文，不要跳读、不要只读摘要。每读一段，先知道自己在哪个章节、第几页。关键句**逐字抄下**作为后续 `quote`。

### 第 3 步　按固定结构写笔记
笔记必须包含四部分：

1. `paper_card`（论文卡片）：六要素齐全。
2. `chapters`（章节笔记）：每个检测到的章节一条，按原文顺序。
3. `knowledge_points`（知识点清单）：概念/变量/方法/结果/局限拆成可检索条目。
4. `answers`（按任务作答）：若 `task.md` 提出具体问题，逐题给出答案与证据。

字段定义见第 6 节。

### 第 4 步　每条论断都要锚点
- 每个 `source` 必须是 `{"page": N, "section": "...", "block": "...", "quote": "..."}` 形式。
- `quote` 是**逐字引用**（8–40 词），必须能在该页原文中找到；数值、变量、方法条件尤其必须逐字。
- 图/表/公式锚点：`kind` 标 `figure`/`table`/`equation`，带编号、页码与题注首行逐字引用。
- **没有锚点的论断不写**；不要用“论文可能提到……”之类的猜测。

### 第 5 步　显式标注未知与冲突
- `missing`：某字段论文未报告（`not_reported`）或无法判断（`unable_to_determine`）。
- `uncertainty`：可读但不完全确定的条目，注明原因。
- `conflicts`：材料内部或与外部不一致处，注明双方出处。
- 原则：**无法判断不写成事实；未报告不补造数值。**

### 第 6 步　机器校验
```bash
python scripts/validate_note.py --note /app/work/note.json --surface /app/work/reading_surface.json
```
脚本检查：必填字段、六要素、每个 `source` 是否有正整数 `page` 且含 `quote/block/section/locator` 之一、`quote` 是否能在该页文本中找回；同一对象 `quote` 与 `numbers` 并存时逐个检查数值是否在该页出现，图/表/公式缺 `section` 时尝试从阅读面补全。校验失败必须修正后再落盘。**机器校验不评判语义正确性**，语义仍需人工按第 5 节确认。

### 第 7 步　落盘
- 把笔记写入 `/app/output/result.json`：`case_id` + `output_contract` 全部字段（从笔记映射；映射不上的字段如实留空并写入 `missing`）+ `status` + `sources` + `missing` + `uncertainty` + `change_log`。
- 另写 `/app/output/note.md`（可编辑版，供后续阅读/写作复用）。
- `status`：`success`（全部完成）、`partial`（有缺失但已说明）、`unable`（无法读取/加密/无文字层）。

## 5. 锚点格式（source object）

```json
{
  "page": 3,
  "section": "3.2 Identity Mapping by Shortcuts",
  "block": "p3-b7",
  "quote": "we use a shortcut connection that performs identity mapping",
  "kind": "paragraph"
}
```

| 键 | 要求 |
|---|---|
| `page` | 正整数，PDF 物理页码（1 起） |
| `section` | 最近的章节标题（给人看的定位） |
| `block` | `reading_surface.json` 中的区块 id（如 `p3-b7`），可选但强烈建议 |
| `quote` | 逐字引用；NFKC 归一化后必须能在该页文本中找到 |
| `kind` | `paragraph` / `figure` / `table` / `equation` / `reference` |

引用较长的句子时，`quote` 只放能唯一命中的关键片段；转述内容放在 `text`/`claim`/`definition` 字段，不放 `quote`。

**机器可判 vs 人工确认**：

- 机器可判（`validate_note.py`）：结构完整性、正整数 `page`、`block` id 存在、`quote` 逐字回验、`numbers` 是否逐字出现在该页、图/表/公式缺 `section` 时能否补全。
- 必须人工确认：论断**语义**是否正确、数值与单位是否支撑结论、结论适用范围/局限的推断是否成立。机器通过 ≠ 语义正确；正式笔记的 `uncertainty` 必须保留一条 `semantic review required`（见 `templates/note.example.json`）。

## 6. 字段字典

### 6.1 paper_card（论文卡片）
`title, authors, year, venue, arxiv, doi, keywords` 为元信息；下列六要素每项都是对象数组，元素含 `text`（或 `name/description/conditions`）与 `source`：

- `research_question`：研究问题（通常 1 条，直接引用目标句）。
- `objectives`：研究目标（可选，区别于 research_question）。
- `data`：数据集/材料，含规模、划分、来源（`name`, `description`, `source`）。
- `methods`：方法与关键**条件**（模型、训练设置、超参、评价指标；`name`, `conditions`, `source`）。这是“让结论成立的前提”。
- `key_findings`：主要发现，含关键数值（`claim`, `numbers`, `source`）。
- `conclusions`：作者结论（`text`, `source`）。
- `limitations`：局限与适用范围（`text`, `reported: true/false/null`, `source`）；`reported=false` 表示论文未说明、由阅读者判断，此时 `source` 可为空但要在 `uncertainty` 说明。

### 6.2 chapters（章节笔记）
每条：`heading, level, page, source`（章节标题的锚点）以及：
- `purpose`：本章目的（1–2 句）。
- `key_points`：`[{"text": "...", "source": {...}}]` 本章要点。
- `methods_or_results`：本章方法/结果要点（可合并进 key_points，但数值必须带 source）。
- `transition`：与上一章/下一章的承接关系（例如“第 2 章提出问题，第 3 章给出方法”）。

**章节顺序必须与论文一致**；没有检测到的章节标题（如正文中无编号的 run-in 标题）也要按实际位置补进 `chapters`。

### 6.3 knowledge_points（知识点清单）
每条：`id, term, term_normalized, aliases, type, definition, related, source`。
- `type` ∈ `concept | variable | method | dataset | result | limitation`。
- `term_normalized` 统一大小写/全半角；`aliases` 收同义表述与缩写，避免重复条目。
- `related` 指向其他 `id`，建立知识网络。

### 6.4 answers（按任务作答）
每条：`question, answer, evidence:[{"text", "source"}], confidence(high/medium/low)`。
先贴题目的原问，再给结论，`evidence` 逐条回原文。

### 6.5 状态字段
`missing`, `uncertainty`, `conflicts`, `change_log` 都是对象数组，见第 4 节第 5 步与第 5 节。

## 7. 脚本与资源

- `scripts/extract_anchors.py`：确定性阅读面提取（PyMuPDF）；`--ocr` 会对无文字层页面做 pytesseract 识别并回填锚点；无 PyMuPDF 时回退 pdf-text-tool（见第 4 节第 1 步）。
- `scripts/validate_note.py`：结构与锚点校验（第 4 节第 6 步）。
- `templates/note.example.json`、`templates/note.example.md`：**仅示意接口的示例**，不是正式案例结果。
- 依赖：Python 3.9+、`PyMuPDF`（可选，见 `requirements.txt`）；`--ocr` 另需 `pytesseract` + `Pillow` + 系统 tesseract 二进制。无 PyMuPDF/无 tesseract 时流程仍可运行，只是锚点/OCR 由运行时工具提供。

## 8. 异常处理

| 情况 | 处置 |
|---|---|
| 扫描件/无文字层 | `extract_anchors.py` 会列出 `scanned_pages`；加 `--ocr` 逐页渲染 + pytesseract 识别，OCR 词带 `ocr_confidence` 与坐标回填进阅读面，锚点用页号 + OCR 文本，`confidence=low`，并在 `uncertainty` 注明 OCR。若 pytesseract/tesseract 不可用，脚本在 `ocr.errors` 显式记录，再退回运行时 `pdf-render-tool` + `ocr-tool`；仍不可用则 `status=partial` + `missing=no_text_layer`，不编造正文 |
| 加密 PDF | 尝试空密码打开；失败则 `status=unable`，`missing=encrypted_pdf` |
| 权限受限/无法读取 | 不编造内容，`status=unable` + 原因 |
| 双栏错序 | 以 `reading_surface.json` 的区块顺序为准（已按栏切分与排序）；关键引用再核对原文 |
| 图表/公式缺失 | 相应字段留空并写 `missing`，不补造数值 |
| 超长论文 | 逐章处理；只为关键论断保留 `quote`，其余转述放 `text` |
| 非中文论文 | 笔记语言与论文一致，字段名保留英文键；中文论文可用中文值 |

## 9. 最小调用示例

```bash
# 1) 建阅读面
python scripts/extract_anchors.py --pdf /input/paper.pdf --out /app/work/reading_surface.json
# 2) 写笔记（Agent 依据本协议生成 /app/work/note.json）
# 3) 校验
python scripts/validate_note.py --note /app/work/note.json --surface /app/work/reading_surface.json
# 4) 落盘
# 把 note.json 映射为 /app/output/result.json（含 case_id、output_contract、status、sources、missing、uncertainty、change_log）
```

示意输出（**仅示例，非正式案例结果**）见 `templates/note.example.json`。其结构：

```json
{
  "case_id": "example-case",
  "status": "partial",
  "paper_card": {
    "research_question": "...",
    "data": [{"name": "ImageNet", "source": {"page": 3, "quote": "..."}}],
    "methods": [{"name": "ResNet", "conditions": "...", "source": {"page": 3, "quote": "..."}}],
    "key_findings": [{"claim": "...", "numbers": [28.54], "source": {"page": 5, "quote": "..."}}],
    "conclusions": [{"text": "...", "source": {"page": 8, "quote": "..."}}],
    "limitations": [{"text": "...", "reported": false, "source": {}}]
  },
  "chapters": [{"heading": "3. Deep Residual Learning", "level": 1, "page": 3, "purpose": "...", "key_points": [{"text": "...", "source": {"page": 3, "quote": "..."}}]}],
  "knowledge_points": [{"id": "kp01", "term": "shortcut connection", "type": "concept", "definition": "...", "source": {"page": 3, "quote": "..."}}]
}
```

## 10. 自查清单

- [ ] 读了 `case.json` 的 `output_contract` 和 `task.md` 的每一个问题？
- [ ] 每章都对应论文真实章节，顺序一致，没有套“摘要模板”？
- [ ] 六要素（问题/数据/方法/发现/结论/局限）都在 `paper_card` 中，缺失项进了 `missing`？
- [ ] 每条论断都有 `source`，且 `quote` 能逐字回到原文页码？
- [ ] 数值、变量、方法条件是否逐字引用而非凭记忆改写？
- [ ] `validate_note.py` 返回 `ok: true`？
- [ ] 语义正确性已人工复核（机器校验只保证结构 + 逐字回验，不保证含义正确；`uncertainty` 已留 `semantic review required`）？
- [ ] `result.json` 含 `case_id` + 全部 `output_contract` 字段 + `status` + `sources` + `missing` + `uncertainty` + `change_log`？
- [ ] 没有把“未报告/无法判断”写成事实？
