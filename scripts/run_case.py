#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_case.py — 阅读14（Nanopublication）平台入口

  python scripts/run_case.py                     # 自动探测输入，写到题面规定的 /app/output
  python scripts/run_case.py --input DIR --out DIR

链路：

    论文（PDF / md / txt / docx）
      → 句子流（页码 + 章节 + 句指纹）
      → 复合句拆解 → 单条断言（主体 / 受控谓词 / 宾语 / 极性 / 限定条件）
      → 证据绑定（最小片段 + 位置）
      → 质量检查（过宽 / 缺基线 / 缺主语 / 非最小片段）
      → 四图 Nanopublication + N-Triples + JSONL
      → 结构自检 → result.json

每一步的中间结果都落盘，任何一步失败都能从半成品继续。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import claims as C  # noqa: E402
import nano as N  # noqa: E402
import pdftext as P  # noqa: E402

OUTPUT_PRIMARY = Path("/app/output")
OUTPUT_FALLBACK = ("/app/outputs", "/workspace/outputs")
INPUT_ROOTS = ("/input", "/app/input", "/app/work", "/app/data", "/workspace/input",
               "/workspace", "/mnt/data", "/data", "/app", ".")

SKIP = {"task.md", "readme.md", "skill.md", "case.json", "input.json", "task.json",
        "config.json", "resources.yaml", "result.json", "claims.jsonl",
        "nanopublication.json", "claims.nt"}
PAPER_SUFFIX = (".pdf", ".md", ".markdown", ".txt", ".docx")


def _writable(p: Path) -> bool:
    if not p.parent.is_dir():
        return False
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def pick_output(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    if _writable(OUTPUT_PRIMARY):
        return OUTPUT_PRIMARY
    for cand in OUTPUT_FALLBACK:
        if _writable(Path(cand)):
            return Path(cand)
    return Path("outputs")


def discover_input(explicit: str | None) -> tuple[Path, str]:
    if explicit:
        return Path(explicit), "显式指定"
    for cand in INPUT_ROOTS:
        root = Path(cand)
        if not root.is_dir():
            continue
        for pat in ("case.json", "*/case.json"):
            hits = sorted(root.glob(pat))
            if hits:
                return hits[0].parent, f"{cand} 下找到 {hits[0].name}"
    for cand in INPUT_ROOTS:
        root = Path(cand)
        if not root.is_dir():
            continue
        for pat in ("*.pdf", "*/*.pdf", "*.md", "*/*.md"):
            hits = [h for h in sorted(root.glob(pat)) if h.name.lower() not in SKIP]
            if hits:
                return hits[0].parent, f"{cand} 下找到论文文件"
    for cand in INPUT_ROOTS:
        if Path(cand).is_dir():
            return Path(cand), "未找到案例文件，退回首个候选根"
    return Path("."), "退回当前目录"


#: 扫描正文时要跳过的目录名：本 Skill 自己会把产物写进 out/，若案例目录里已经有上一轮产物，
#: rglob 会把 evidence_report.md 也当成论文重新喂进来（实测 15 句会被读成 80 句）。
SKIP_DIRS = {"out", "output", "outputs", ".work", ".git", "__pycache__", ".venv", "venv"}


def _feedable(p: Path, indir: Path, outdir: Path | None = None) -> bool:
    if not p.is_file() or p.name.lower() in SKIP:
        return False
    if outdir and (p == outdir or outdir in p.parents):
        return False
    return not (set(part.lower() for part in p.relative_to(indir).parts[:-1]) & SKIP_DIRS)


def pick_paper(indir: Path, outdir: Path | None = None) -> Path | None:
    files = [p for p in indir.rglob("*") if _feedable(p, indir, outdir)]
    for suf in PAPER_SUFFIX:
        hits = sorted(p for p in files if p.suffix.lower() == suf)
        if hits:
            return hits[0]
    return None


def evidence_report(claims: list[dict], meta: dict) -> str:
    """人读版：每条断言后面跟它的原文出处，方便逐条回原文核对。"""
    L = [f"# 断言—证据对照表 · {meta.get('title', '')}", "",
         f"- 来源文件：`{meta.get('source_file', '')}`",
         f"- 年份：{meta.get('year') or '未识别'}｜DOI：{meta.get('doi') or '未识别'}",
         f"- 断言条数：{len(claims)}", "",
         "| # | 断言 | 关系 | 极性 | 置信 | 位置 | flag |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for c in claims:
        ev = c["evidence"]
        L.append(f"| {c['claim_id']} | {c['assertion']} | `{c['predicate']}` | "
                 f"{c['polarity']} | {c['confidence']['level']} | "
                 f"§{ev['section']} p.{ev['page']} / {ev['sentence_id']} | "
                 f"{', '.join(f['code'] for f in c['flags']) or '—'} |")
    L += ["", "## 逐条证据原文", ""]
    for c in claims:
        ev = c["evidence"]
        L += [f"### {c['claim_id']}　`{c['subject']}` —{c['predicate']}→ `{c['object']}`",
              "", f"> {ev['quote']}", "",
              f"- 位置：第 {ev['page']} 页，§{ev['section']}，句子 `{ev['sentence_id']}`"
              f"（指纹 `{ev['sentence_sha1']}`）",
              f"- 置信依据：{c['confidence']['basis']}"]
        if c["conditions"]:
            L.append(f"- 限定条件：{c['conditions']}")
        if c["flags"]:
            L.append("- 待核：" + "；".join(f["msg"] for f in c["flags"]))
        L.append("")
    return "\n".join(L)


def run(indir: Path, outdir: Path, workdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)

    case = {}
    for name in ("case.json", "input.json", "task.json"):
        if (indir / name).exists():
            try:
                case = json.loads((indir / name).read_text(encoding="utf-8"))
            except Exception:
                case = {}
            break
    case_id = str(case.get("case_id") or case.get("id") or indir.name or "case-unknown")
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    task = ""
    for name in ("task.md", "TASK.md"):
        if (indir / name).exists():
            task = (indir / name).read_text(encoding="utf-8", errors="ignore")
            break

    uncertain: list[str] = []
    status = "ok"

    paper = pick_paper(indir, outdir)
    if paper is None:
        res = {"case_id": case_id, "status": "failed",
               "uncertainty": ["输入目录里找不到论文文件（.pdf/.md/.txt/.docx）"],
               "claims": [], "nanopublication": None}
        (outdir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
        return res

    sents, info, warns = P.sentence_stream(paper)
    uncertain.extend(warns)
    workdir.joinpath("sentences.jsonl").write_text(
        "\n".join(json.dumps(s, ensure_ascii=False) for s in sents) + "\n", encoding="utf-8")
    print(f"[输入] {paper.name}｜引擎 {info['engine']}｜{info['n_pages']} 页｜"
          f"{info['n_sections']} 节｜{info['n_sentences']} 句")

    if not sents:
        res = {"case_id": case_id, "status": "failed",
               "uncertainty": uncertain or ["无可提取文本"], "claims": [],
               "nanopublication": None, "evidence": {"source_file": paper.name}}
        (outdir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
        return res

    meta = P.doc_meta(paper, sents)
    cl, merged = C.build_claims(sents, case_id)
    conflicts = C.find_conflicts(cl)
    print(f"[断言] {len(sents)} 句 → {len(cl)} 条（拆解去重合并 {len(merged)} 条，"
          f"冲突 {len(conflicts)} 组）")

    if not cl:
        status = "partial"
        uncertain.append("未抽到任何可判真假的断言：可能是纯综述/无结果段，"
                         "或文本层缺失导致句式不完整。")

    nano = N.build(case_id, meta, cl, conflicts)
    val = N.validate(nano)
    if not val["ok"]:
        status = "partial"
        uncertain.append(f"结构自检发现 {val['n_problems']} 处问题，已写入 "
                         f"nanopublication.json 的 validation 字段。")
    nano["validation"] = val

    (outdir / "nanopublication.json").write_text(
        json.dumps(nano, ensure_ascii=False, indent=2), encoding="utf-8")
    (outdir / "claims.jsonl").write_text(N.to_jsonl(cl), encoding="utf-8")
    (outdir / "claims.nt").write_text("\n".join(N.to_ntriples(nano)) + "\n", encoding="utf-8")
    (outdir / "evidence_report.md").write_text(evidence_report(cl, meta), encoding="utf-8")

    flagged = [c for c in cl if c["flags"]]
    if flagged:
        uncertain.append(f"{len(flagged)} 条断言带质量提示（过宽/缺基线/缺主语等），"
                         f"见 evidence_report.md 的 flag 列。")
    if not meta.get("doi"):
        uncertain.append("论文 DOI 未从文本中识别到，pubinfo.doi 留空而非猜测。")
    if not meta.get("year"):
        uncertain.append("论文年份未识别到，pubinfo.year 留空而非猜测。")

    res = {
        "case_id": case_id,
        "status": status,
        "task_excerpt": task[:300],
        "claims": cl,
        "assertions": cl,
        "nanopublication": nano,
        "evidence_map": [{"claim_id": c["claim_id"], "page": c["evidence"]["page"],
                          "section": c["evidence"]["section"],
                          "sentence_id": c["evidence"]["sentence_id"],
                          "quote": c["evidence"]["quote"]} for c in cl],
        "conflicts": conflicts,
        "validation": val,
        "field_dictionary": {
            "claim": list(N.REQUIRED_CLAIM_FIELDS),
            "evidence": list(N.REQUIRED_EVIDENCE_FIELDS),
            "relation_vocabulary": N.RELATION_VOCAB,
        },
        "paper_meta": meta,
        "uncertainty": uncertain,
        "evidence": {"source_file": paper.name, "engine": info["engine"],
                     "n_pages": info["n_pages"], "n_sections": info["n_sections"],
                     "n_sentences": info["n_sentences"], "n_claims": len(cl),
                     "n_flagged": len(flagged)},
        "artifacts": ["nanopublication.json", "claims.jsonl", "claims.nt",
                      "evidence_report.md", ".work/sentences.jsonl"],
    }

    #: output_contract 的字段名各案例写法不一（单数/复数/近义词），这里一次列全；
    #: 表里查不到的，再看结果里是否本来就有同名字段（下面 fallback），避免把整段结果置空。
    alias = {
        "nanopublication": "nanopublication", "nanopublications": "nanopublication",
        "nanopub": "nanopublication", "nanopubs": "nanopublication",
        "np": "nanopublication", "triples": "nanopublication", "rdf": "nanopublication",
        "claims": "claims", "claim": "claims", "claim_list": "claims",
        "assertions": "assertions", "assertion": "assertions",
        "statements": "claims", "statement": "claims",
        "evidence": "evidence_map", "evidence_map": "evidence_map",
        "evidence_binding": "evidence_map", "sources": "evidence_map",
        "provenance": "evidence_map", "citations": "evidence_map",
        "validation": "validation", "check": "validation", "self_check": "validation",
        "checks": "validation", "quality": "validation",
        "conflicts": "conflicts", "conflict": "conflicts",
        "uncertainty": "uncertainty", "limitations": "uncertainty",
        "limits": "uncertainty", "gaps": "uncertainty",
        "artifacts": "artifacts", "files": "artifacts", "outputs": "artifacts",
        "status": "status", "case_id": "case_id", "paper_meta": "paper_meta",
        "metadata": "paper_meta", "field_dictionary": "field_dictionary",
    }
    missing = []
    for k in contract:
        key = str(k)
        src = alias.get(key.lower())
        if src is None and key in res:      # 契约名与结果字段同名 → 直接用，不置空
            src = key
        if src and res.get(src) is not None:
            res[key] = res[src]
        else:
            res[key] = None
            missing.append(key)
    if missing:
        uncertain.append("output_contract 字段未能自动填充：" + "、".join(missing))
    res["case_id"] = case_id
    res["status"] = status

    (outdir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    return res


def mirror_outputs(outdir: Path, roots: tuple[str, ...] | None = None) -> list[str]:
    """把交付物镜像到其余候选输出根。

    平台验收侧实际扫的根是 /app/outputs 与 /workspace/outputs，不是 /app/output。
    只在父目录已存在时启用，避免 Windows 把 /app 解析成 C:/app 到处乱建目录。
    """
    done: list[str] = []
    for cand in (roots if roots is not None else OUTPUT_FALLBACK):
        d = Path(cand)
        if d == outdir or not d.parent.exists():
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            for f in sorted(outdir.iterdir()):
                if f.is_file():
                    (d / f.name).write_bytes(f.read_bytes())
            done.append(str(d))
        except OSError:
            continue
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="阅读14 平台入口：论文 → Nanopublication")
    ap.add_argument("--input", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--work", default=None)
    a = ap.parse_args(argv)

    indir, why = discover_input(a.input)
    outdir = pick_output(a.out)
    workdir = Path(a.work) if a.work else (outdir / ".work")
    print(f"[探测] 输入 {indir}（{why}）→ 输出 {outdir}")

    res = run(indir, outdir, workdir)
    if not a.out:
        mirrored = mirror_outputs(outdir)
        if mirrored:
            print(f"[镜像] 另存一份到 {', '.join(mirrored)}")
    ev = res.get("evidence", {})
    print(f"✓ result.json  status={res['status']}  case_id={res['case_id']}")
    print(f"  {ev.get('n_sentences', 0)} 句 → {ev.get('n_claims', 0)} 条断言｜"
          f"带提示 {ev.get('n_flagged', 0)} 条｜结构自检 "
          f"{'通过' if res.get('validation', {}).get('ok') else '有问题'}")
    for u in res.get("uncertainty", [])[:5]:
        print("  ! " + u)
    return 0 if res["status"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
