# nano-claims

把论文段落拆成**可独立判断真假**的科研断言，每条绑定最小证据片段与原文位置，
导出成 Nanopublication 四图结构 + N-Triples + JSONL。

纯 Python 标准库，无第三方依赖，无需联网。

---

## 1. 最小调用示例（示意输出，非正式案例结果）

```bash
python scripts/run_case.py --input tests/fixtures --out /tmp/out
```

```
[探测] 输入 tests\fixtures（显式指定）→ 输出 /tmp/out
[输入] sample_paper.md｜引擎 plain-text｜1 页｜6 节｜15 句
[断言] 15 句 → 12 条（拆解去重合并 0 条，冲突 0 组）
✓ result.json  status=ok  case_id=fixtures
  15 句 → 12 条断言｜带提示 5 条｜结构自检 通过
```

原文（节选）：

> 实验结果显示，本方法在三栏 PDF 上的阅读顺序恢复准确率达到 92.4%，显著优于按坐标排序的基线。
> 引入跨栏注意力机制使错误率降低了 37%，因此该机制值得推广。

拆成（节选 `claims.jsonl`）：

| claim | subject | predicate | object | 限定条件 | 位置 |
| --- | --- | --- | --- | --- | --- |
| `-c007` | 本方法的阅读顺序恢复准确率 | `achieves` | 92.4% | 在三栏 PDF 上 | §Experiments p.1 / s0010 |
| `-c008` | 本方法的阅读顺序恢复准确率 | `outperforms` | 按坐标排序的基线 | — | §Experiments p.1 / s0010 |
| `-c009` | 引入跨栏注意力机制 | `causes` | 错误率降低了 37% | — | §Experiments p.1 / s0011 |
| `-c010` | 本方法的准确率 | `reduces` | （一元，无宾语） | 在双栏版面上 | §Experiments p.1 / s0012 |

> 一句话被拆成两条：`达到 92.4%` 和 `优于基线` 是两件可以分别质疑的事。
> `使…降低` 记成 `causes` 而不是 `reduces`——使役结构才是主关系。
> 以上是示意输出，用来展示接口与流程，**不是任何固定案例的结果**。

导出的 N-Triples（节选 `claims.nt`）：

```
<http://purl.org/nanopub/temp/mynanopub#fixtures-fixtures-c009>
  <http://purl.org/np/vocab/relation/causes>
  <http://purl.org/nanopub/temp/mynanopub#引入跨栏注意力机制> .
```

## 2. 目录

```
nano-claims/
├── SKILL.md                  Agent 读的调用契约（路径、字段字典、受控词表、硬规则）
├── README.md                 给人看的使用说明
├── scripts/
│   ├── pdftext.py            论文 → 带页码/章节/句指纹的句子流（四级降级取文本）
│   ├── claims.py             句子 → 断言（拆解 / 谓词映射 / 证据绑定 / 质量检查）
│   ├── nano.py               断言 → 四图 Nanopublication + N-Triples + JSONL
│   └── run_case.py           平台入口：探测 → 跑完 → 落盘 result.json
└── tests/
    ├── test_claim.py         53 项回归
    └── fixtures/             自检样例（一篇带瑕疵的短论文）
```

## 3. 产出物

| 文件 | 用途 |
| --- | --- |
| `result.json` | 总结果，带齐 `output_contract` 字段与 `case_id` |
| `nanopublication.json` | 四图结构 + `@context`，`json.load` 即用 |
| `claims.nt` | N-Triples，rdflib / Jena 直接加载 |
| `claims.jsonl` | 一行一条断言，适合批处理与 diff |
| `evidence_report.md` | 人读版对照表：断言 → 原文引用 → 页/节/句 |

## 4. 方法要点

**为什么四图要分开。** 断言（Assertion）可以被反驳，出处（Provenance）不会。
把两者混在一张表里，反对结论的人只能整条丢弃；分开之后可以「保留出处、否掉断言」。
这是 Nanopublication 相对普通摘要抽取的全部意义所在。

**为什么抽不出主语就留空。** 中文科技写作大量省略主语（「显著优于基线」承接上句）。
把它自动补成「本文」会在下游造成主体混淆——而这个错误几乎无法被追溯。
留空 + `subject_inferred=true` + 降置信，是唯一诚实的处理。

**为什么谓词要受控。** 自由文本的「提升/改善/增强」在聚合时会分裂成三个概念。
16 个受控谓词让「多少篇论文报告了 X 提升 Y」这种查询成为可能。

**为什么要有句指纹。** `sha1(句子)` 在重复运行时不变，同一条证据两次抽取得到同一 ID，
增量更新与去重才有依据。页码会随 PDF 版本变，指纹不会。

## 5. 限制

- 只处理文本层；扫描件需要先 OCR。
- 中文主宾靠谓词位置切分，多重嵌套从句可能切偏（会带 flag，不会静默出错）。
- 跨句指代不解析：同句内可承接主语，跨句一律留空。
- 不做实体归一：「本方法」「该模型」「跨栏注意力」不会被合并为同一实体。
- 不判断结论在领域内是否成立，只判断「原文有没有这么说、说得是否完整」。

## 6. 失败模式（踩过的坑）

| 现象 | 根因 | 现在怎么处理 |
| --- | --- | --- |
| 主语抽成「该方法未」 | 否定词粘在主语尾部 | 主语尾部剥否定词，极性另行判定 |
| 「实验结果显示」被当成一条断言 | 报告框架被拆成独立子句 | 无宾语且长度 ≤14 的纯框架直接丢弃 |
| 「本文方法在…」的主语只剩「方法在…」 | 报告框架正则把动词写成可选，「本文」被误剥 | 只剥「名词 + 报告动词」同在的框架 |
| 「使错误率降低 37%」记成 reduces | 变化动词优先级高于使役结构 | 「使」在前时让 causes 顶掉变化动词 |
| 「使用」被当成使役动词 | `使` 字匹配太宽 | 跳过 `使用/使得/即使/促使` 等复合词 |
| 「A 与 B 正相关」宾语为空 | 谓词在句末，主宾都在左边 | `correlates` 单独按「与/和」拆主宾 |
| 「准确率下降」被判缺宾语 | 把一元断言当成残句 | 谓词分二元/一元，一元允许宾语为空 |
| Markdown 论文只识别出 1 节 | 标题带 `##` 前缀，章节正则匹配不上 | 先剥 Markdown 标题标记再认章节 |

## 7. 自检

```bash
python tests/test_claim.py             # 53 项，含资源上限检查
python scripts/claims.py --selftest    # 13 项断言抽取
python scripts/nano.py --selftest      # 7 项导出结构
python scripts/pdftext.py <论文>        # 调试：只看句子流与位置
```

`T8ResourceLimits` 会检查「≤50 个文本文件 / 单文件 ≤500KB / 总量 ≤2MB / 无符号链接」，
提交前跑一次能挡住平台预检（上一轮就因为包里混进 PDF 吃过 `unsupported Skill resource`）。

## 8. 依赖与运行环境

- Python 3.9+
- 标准库：`re` `json` `sys` `hashlib` `zipfile` `zlib` `subprocess` `xml.etree` `datetime`
- 可选加速：`pdftotext`（poppler）优先，其次 `pypdf`；都没有则解压 PDF 文本流
- 无 pip 依赖，无网络请求
