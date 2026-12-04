---
name: nano-claims
description: 把论文段落拆成可独立判断真假的科研断言，为每条绑定最小证据片段与原文位置（页/节/句号/句指纹），输出符合 Nanopublication 四图结构（Head/Assertion/Provenance/PublicationInfo）的 JSON、N-Triples 与 JSONL，并给出过宽、缺基线、缺主语、关系类型等质量检查。适用于文献精读、证据抽取、知识库入图前的结构化。
---

# nano-claims · 断言拆解与证据绑定

## 一句话

把「一段话」变成「若干条各自可判真假、每条都能点回原文某一句」的断言，
再导出成下游程序能直接吃的结构——而不是把整段摘要塞进一个 `claim` 字段。

## 什么时候用它

- 精读一篇论文，需要把 Results/Discussion 里的结论逐条拆开核对。
- 建知识库 / 知识图谱之前，需要干净的「主体—受控谓词—宾语」三元组。
- 审稿或复现时，要证明「这条结论原文确实这么写」，能指到页和句。
- 需要一个可 diff 的结构化抽取结果，而不是自由文本。

**不适用**：需要读懂图表数值（本 Skill 只吃文本层）、需要跨文献推理、
需要判断结论在领域内是否成立（它只判断「原文有没有这么说、说得全不全」）。

## 平台评测怎么调用（题面 Runtime contract 原文路径）

题面写明：Skill 装在 `/skills/weekly-skill`，Harness 跑固定案例，运行时输入
`/input/case.json` 与 `task.md`，工作目录 `/app/work`，
**结果与可编辑产物放 `/app/output`，`result.json` 必须带齐 `output_contract` 字段与 `case_id`。**

```bash
python /skills/weekly-skill/scripts/run_case.py
```

零参数时：探测 `/input` → `/app/input` → `/app/work` → `/app/data` → `/workspace` → `/mnt/data` → 当前目录；
优先写 `/app/output`，不可写则降级 `/app/outputs` → `/workspace/outputs`。

本地调试：`python scripts/run_case.py --input <案例目录> --out <输出目录>`

### 产出文件

| 文件 | 内容 |
| --- | --- |
| `result.json` | 结构化总结果，含 `claims` / `nanopublication` / `evidence_map` / `validation` |
| `nanopublication.json` | 四图结构（Head / Assertion / Provenance / PublicationInfo）+ `@context` |
| `claims.nt` | N-Triples，每行一条三元组，rdflib / Jena 可直接加载 |
| `claims.jsonl` | 一行一条断言，适合批处理与 diff |
| `evidence_report.md` | 人读版：断言—证据对照表 + 逐条原文引用与位置 |

## 字段字典

一条断言（`claims[]` / `claims.jsonl` 的元素）：

| 字段 | 含义 |
| --- | --- |
| `claim_id` | `<case_id>-cNNN`，本次运行内唯一且稳定 |
| `assertion` | 断言原文子句（已去尾部标点，保留引用编号以保真） |
| `subject` | 主体。原文无显式主语时为空串，并置 `subject_inferred=true` |
| `predicate` | **受控谓词**，见下表，不在表内的关系不会输出 |
| `object` | 宾语。一元谓词（`improves`/`reduces`/`achieves`/`reports`/`fails`）可为空 |
| `polarity` | `positive` / `negative`（据谓词前的否定词判定） |
| `conditions` | 限定条件（「在三栏版面上」「在双栏版面上」），没有则为空 |
| `decomposition` | 拆解依据：`single` / `parallel` / `continuation` / `anaphor` / `causal-premise` / `causal-conclusion` |
| `evidence.quote` | 最小充分片段（默认为该子句本身，超过 220 字会告警） |
| `evidence.page` / `section` / `sentence_id` / `sentence_sha1` | 定位与指纹，三者合起来可唯一回到原文 |
| `confidence.level` / `basis` | `high`（带数值）/ `medium`（定性或被弱化）/ `low`（缺主语） |
| `flags[]` | 质量检查结果，带 `code` 与可复现的判据说明 |
| `subject_inferred` / `subject_inherited` | 主语是推的还是承接上一子句来的，分开标 |

### 受控谓词（16 个，不允许自造）

| 谓词 | 含义 | 是否必须带宾语 |
| --- | --- | --- |
| `proposes` | 提出方法/模型/框架 | 是 |
| `outperforms` | 在指定指标上优于对照 | 是 |
| `improves` | 使指标变好（不蕴含比较） | 否 |
| `reduces` | 使指标/数量变少 | 否 |
| `achieves` | 达到某数值或状态 | 否 |
| `causes` | 前者是后者原因 | 是 |
| `enables` | 前者使后者可能 | 是 |
| `requires` | 前者依赖后者 | 是 |
| `fails` | 后者所指情形下失败/失效 | 否 |
| `applies-to` | 适用于某范围/场景 | 是 |
| `addresses` | 处理/解决某问题 | 是 |
| `uses` | 采用后者作方法/数据/工具 | 是 |
| `correlates` | 统计相关（不蕴含因果） | 是 |
| `part-of` | 前者是后者组成部分 | 是 |
| `compares` | 并置比较（未断言优劣） | 是 |
| `reports` | 仅声称/报告，无方向性结论 | 否 |

> 谓词判定按**优先级**：越具体的越优先。「实验显示本方法优于基线」记 `outperforms` 而不是 `reports`；
> 「A 使 B 降低」记 `causes` 而不是 `reduces`（使役结构才是主关系）。

## 四个动作

### 拆得细 · `claims.decompose()`

只按有明确语言线索的结构拆，不猜：

| 线索 | 拆法 |
| --- | --- |
| 因此 / 所以 / 从而 / 进而 / therefore | 前半 → `causal-premise`，后半 → `causal-conclusion` |
| ；/ ; | 各自独立（`parallel`） |
| 逗号两侧各有一个谓词（「达到 92.4%，显著优于基线」） | 拆成两条（`continuation`） |
| 逗号后以「这/该/此/其/上述」开头 | 拆成独立评价句（`anaphor`） |
| 但是 / 然而 / however | 各自独立，标 `contrast` |

### 对得上 · `claims.to_claim()`

1. 找受控谓词（按优先级），谓词**前面**的是主语，**后面**的是宾语；
2. 剥掉报告框架（「实验结果显示」）——但只剥「名词 + 报告动词」同在的情况，
   否则「本文方法在…」里的「本文」会被误剥；
3. 剥掉主语尾部粘连的否定词与状语（「该方法未」→「该方法」，「可能略有」整串剥干净）；
4. 句首限定条件从句（「在双栏版面上，」）摘进 `conditions`，不留在主语里；
5. 宾语里的引用编号 `[3]` 剥掉（`evidence.quote` 保留原样以保真）；
6. 二元谓词缺宾语 → 直接丢弃，不入库；一元谓词允许宾语为空。

### 追得回 · `pdftext.sentence_stream()`

每句带 `page` / `section` / `sid` / `sha1`。`sha1` 是句子文本指纹，
重复运行不变，可作为「同一条证据」的稳定 ID——下游去重、增量更新都靠它。
取文本四级降级：`pdftotext` → `pypdf` → 解压 FlateDecode 流 → 直接读 md/txt/docx。

### 读得懂 · `nano.build()` + `nano.validate()`

四图分开的意义是**可反驳**：不同意断言可以只否掉 Assertion，
保留 Provenance 里「原文确实这么写」的事实。字段与序列化形态自检，
缺字段会报出是哪条断言缺哪个字段，而不是默默输出一个残缺 JSON。

## 最小调用示例（示意输出，非正式案例结果）

输入：`tests/fixtures/sample_paper.md`（1 页、6 节、15 句的论文片段）

```bash
python scripts/run_case.py --input <案例目录> --out out/
```

示意输出（真实跑出来的；这是示例，不是平台正式案例的评分结果）：

```text
[输入] sample_paper.md｜引擎 plain-text｜1 页｜6 节｜15 句
[断言] 15 句 → 12 条（拆解去重合并 0 条，冲突 0 组）
✓ result.json  status=ok  case_id=nc-demo
  15 句 → 12 条断言｜带提示 6 条｜结构自检 通过
  ! 论文 DOI 未从文本中识别到，pubinfo.doi 留空而非猜测。
  ! 论文年份未识别到，pubinfo.year 留空而非猜测。
```

`out/result.json` 里的一条断言（每条都绑定可回查的原文位置）：

```json
{
  "claim_id": "nc-demo-c001",
  "assertion": "本文提出一种基于跨栏注意力的阅读顺序恢复方法",
  "predicate": "proposes",
  "polarity": "positive",
  "evidence": {
    "quote": "本文提出一种基于跨栏注意力的阅读顺序恢复方法",
    "sentence_id": "s0003",
    "section": "Abstract",
    "page": 1,
    "sentence_sha1": "fd13bd4cc016"
  },
  "confidence": { "level": "medium", "basis": "原文为定性陈述，无量化支持" },
  "flags": []
}
```

`validation` 是这套结构的四图自检结果（Head / Assertion / Provenance / PublicationInfo 是否齐备）：

```json
{ "ok": true, "n_problems": 0, "problems": [], "n_assertions": 12, "n_provenance": 12 }
```

交付物：`nanopublication.json`（四图）、`claims.jsonl`、`claims.nt`（N-Triples）、
`evidence_report.md`（断言—证据对照表，人读版）、`result.json`。

这段示例特意保留了三个**留空**：DOI、年份、以及 6 条断言的质量提示——
认不出来就留空，不拿相近的期刊年份往上凑。


## 硬规则（照做，别绕）

1. **不补主语。** 抽不出主语就留空 + `subject_inferred=true` + 降置信度。
   悄悄补成「本文」既骗评分又污染下游知识库。
2. **不造谓词。** 只用上表 16 个；映射不出来就落到 `reports` 并标 flag，不自创关系类型。
3. **不改证据。** `evidence.quote` 是原文子句，不做润色、不拼接。
4. **不猜元数据。** 标题/年份/DOI 抽不到就留空，并在 `uncertainty` 说明。
5. **不猜目录。** 按题面路径优先，探测失败逐级降级，降级事实写进 `uncertainty`。
6. **脚本跑不通就回退分步**：

   ```bash
   python scripts/pdftext.py <论文> --json      # 只看句子流与位置
   python scripts/claims.py --selftest          # 13 项断言抽取用例
   python scripts/nano.py --selftest            # 7 项导出结构用例
   ```

7. **不交预制答案。** `tests/fixtures/sample_paper.md` 是自造的自检样例，
   不是任何固定案例的结果。

## 异常处理

| 情况 | 行为 |
| --- | --- |
| 扫描版 PDF（无文本层） | `status=failed`，说明需要 OCR，不产出空断言冒充结果 |
| PDF 加密 / 字体丢失 | 逐级降级，全失败则 failed + 告警 |
| 章节标题识别不到 | 全部归入「前置」一节，仅剩页码与句序锚点，写进 `uncertainty` |
| 抽不到断言 | `status=partial`，说明可能是纯综述或无结果段 |
| 断言缺主语 / 缺宾语 | 缺主语 → 降置信；二元谓词缺宾语 → 丢弃 |
| 同一主体同一谓词正反极性 | 进 `conflicts`，标为需回原文确认（可能是限定条件差异或主体混淆） |
| 结构自检不通过 | `status=partial`，问题逐条写进 `validation.problems` |

## 自检

```bash
python tests/test_claim.py        # 53 项
python scripts/claims.py --selftest   # 13 项
python scripts/nano.py --selftest     # 7 项
```

## 边界

- 只处理文本层。图表里的数值、公式符号不在范围内。
- 中文主语/宾语靠谓词位置切分，遇到多重嵌套从句仍可能切偏，这类会带 `flag`。
- 跨句指代不解析：同一句内可承接主语，跨句一律留空并标 `subject_inferred`。
- 不做同名实体归一（「本方法」「该模型」「跨栏注意力」不会被合并成同一实体）。

## 维护

- 纯标准库，无 pip 依赖；`pypdf` / `pdftotext` 若存在则自动优先使用。
- 加谓词：在 `PREDICATES` 加一行，同时在 `nano.RELATION_VOCAB` 加定义，并决定是否进 `TRANSITIVE`。
- 调阈值：`run_case` 里没有隐式阈值；拆解与置信规则都集中在 `claims.py` 常量区。
