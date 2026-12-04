#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
nano.py — 断言 → Nanopublication（四图结构）+ N-Triples + JSONL，纯标准库。

Nanopublication 的标准形态是「一个包四个图」：

    Head          指向另外三个图，并声明本包的类型
    Assertion     断言本体：只放「可判真假」的陈述，不放出处、不放解释
    Provenance    出处：这条断言由哪段原文、哪一页、哪一句得来
    PublicationInfo  这份产出由谁、何时、基于哪篇论文生成

把四者分开的意义是**可反驳**：有人不同意断言，可以只否掉 Assertion，
保留 Provenance 里「原文确实这么写」的事实。全塞一个字段就做不到了。

导出三份：
    nanopublication.json   四图结构 + @context，字段名固定，可直接 json.load
    claims.nt              N-Triples 每行一条三元组，rdflib / jena 直接吃
    claims.jsonl           一行一条断言，方便批处理与 diff
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from claims import TRANSITIVE

#: @context。用稳定的公开前缀，不用临时命名空间，别人拿到就能解析。
CONTEXT = {
    "np": "http://purl.org/np/",
    "this": "http://purl.org/nanopub/temp/mynanopub#",
    "prov": "http://www.w3.org/ns/prov#",
    "dcterms": "http://purl.org/dc/terms/",
    "sio": "http://semanticscience.org/resource/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "vocab": "http://purl.org/np/vocab/",
    "hasSubject": {"@id": "sio:SIO_000332"},
    "hasRelation": {"@id": "sio:SIO_000253"},
    "hasObject": {"@id": "sio:SIO_000628"},
    "rel": {"@id": "vocab:relation/", "@type": "@id"},
    "value": {"@id": "prov:value"},
    "derivedFrom": {"@id": "prov:wasDerivedFrom", "@type": "@id"},
    "page": {"@id": "vocab:page", "@type": "xsd:integer"},
    "section": {"@id": "vocab:section"},
    "sentenceId": {"@id": "vocab:sentenceId"},
    "sentenceSha1": {"@id": "vocab:sentenceSha1"},
    "confidenceLevel": {"@id": "vocab:confidenceLevel"},
    "confidenceBasis": {"@id": "vocab:confidenceBasis"},
    "polarity": {"@id": "vocab:polarity"},
    "conditions": {"@id": "vocab:conditions"},
    "doi": {"@id": "dcterms:identifier"},
    "title": {"@id": "dcterms:title"},
    "year": {"@id": "dcterms:issued"},
    "sourceFile": {"@id": "vocab:sourceFile"},
    "created": {"@id": "dcterms:created", "@type": "xsd:dateTime"},
    "creator": {"@id": "dcterms:creator"},
    "assertion": {"@id": "np:hasAssertion", "@type": "@id"},
    "provenance": {"@id": "np:hasProvenance", "@type": "@id"},
    "pubinfo": {"@id": "np:hasPublicationInfo", "@type": "@id"},
}

#: 受控词表的完整定义：给别人复用时不用猜 relation 是什么意思。
RELATION_VOCAB = {
    "proposes": "提出某个方法、模型或框架（主体通常是作者/本文）",
    "outperforms": "方法或系统在指定指标上优于对照对象",
    "improves": "使某项指标或效果变好（不蕴含与谁比较）",
    "reduces": "使某项指标或数量变少",
    "achieves": "达到某个具体数值或状态",
    "causes": "前者是后者的原因",
    "enables": "前者使后者成为可能",
    "requires": "前者依赖后者才成立",
    "applies-to": "前者适用于后者所指的范围或场景",
    "addresses": "前者处理或解决后者所指的问题",
    "fails": "前者在后者所指情形下失败或失效（一元断言，宾语可为空）",
    "uses": "前者采用后者作为方法、数据或工具",
    "correlates": "两者存在统计相关（不蕴含因果）",
    "part-of": "前者是后者的组成部分",
    "compares": "将两者并置比较（未断言优劣）",
    "reports": "仅报告/声称某现象，未给方向性结论",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(s: str) -> str:
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", s or "").strip("-")
    return s or "x"


def build(case_id: str, meta: dict, claims: list[dict], conflicts: list[dict],
          creator: str = "nano-claims") -> dict:
    """组装四图结构。ID 全部由 case_id 派生，重复运行结果稳定（可 diff）。"""
    ns = f"this:{slug(case_id)}"
    paper_id = f"{ns}-paper"
    head_id = f"{ns}-head"

    assertion = {"@id": f"{ns}-assertion", "@type": "np:Assertion", "statements": []}
    provenance = {"@id": f"{ns}-provenance", "@type": "np:Provenance", "records": []}

    for c in claims:
        sid = f"{ns}-{c['claim_id']}"
        assertion["statements"].append({
            "@id": sid,
            "@type": "sio:Statement",
            "text": c["assertion"],
            "hasSubject": c["subject"],
            "rel": f"vocab:relation/{c['predicate']}",
            "hasRelation": c["predicate"],
            "hasObject": c["object"],
            "polarity": c["polarity"],
            "conditions": c["conditions"] or None,
            "confidenceLevel": c["confidence"]["level"],
            "confidenceBasis": c["confidence"]["basis"],
            "flags": [f["code"] for f in c["flags"]],
        })
        ev = c["evidence"]
        provenance["records"].append({
            "@id": f"{sid}-ev",
            "@type": "prov:Entity",
            "derivedFrom": paper_id,
            "value": ev["quote"],
            "page": ev["page"],
            "section": ev["section"],
            "sentenceId": ev["sentence_id"],
            "sentenceSha1": ev["sentence_sha1"],
            "wasAttributedTo": sid,
        })

    pubinfo = {
        "@id": f"{ns}-pubinfo",
        "@type": "np:PublicationInfo",
        "created": _now(),
        "creator": creator,
        "title": meta.get("title", ""),
        "year": meta.get("year", "") or None,
        "doi": meta.get("doi", "") or None,
        "sourceFile": meta.get("source_file", ""),
        "n_claims": len(claims),
        "n_conflicts": len(conflicts),
    }
    head = {
        "@id": head_id,
        "@type": "np:Nanopublication",
        "assertion": assertion["@id"],
        "provenance": provenance["@id"],
        "pubinfo": pubinfo["@id"],
        "n_claims": len(claims),
    }
    return {
        "@context": CONTEXT,
        "case_id": case_id,
        "head": head,
        "assertion": assertion,
        "provenance": provenance,
        "pubinfo": pubinfo,
        "relation_vocabulary": RELATION_VOCAB,
        "conflicts": conflicts,
    }


def _esc(s: str) -> str:
    return (str(s).replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\r", ""))


def to_ntriples(nano: dict) -> list[str]:
    """N-Triples：每行 `<s> <p> "o" .`。不给前缀，全用绝对 IRI，任何解析器都能读。"""
    base = "http://purl.org/nanopub/temp/mynanopub#"
    out: list[str] = []

    def t(s: str, p: str, o: str, literal: bool = False) -> None:
        so = f'"{_esc(o)}"' if literal else f"<{o}>"
        out.append(f"<{s}> <{p}> {so} .")

    head = nano["head"]["@id"].split(":", 1)[1]
    out.append(f"<{base}{head}> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
               "<http://purl.org/nanopub/Nanopublication> .")
    t(f"{base}{head}", "http://purl.org/nanopub/hasAssertion",
      base + nano["assertion"]["@id"].split(":", 1)[1])
    t(f"{base}{head}", "http://purl.org/nanopub/hasProvenance",
      base + nano["provenance"]["@id"].split(":", 1)[1])
    t(f"{base}{head}", "http://purl.org/nanopub/hasPublicationInfo",
      base + nano["pubinfo"]["@id"].split(":", 1)[1])

    for st in nano["assertion"]["statements"]:
        nid = base + st["@id"].split(":", 1)[1]
        out.append(f"<{nid}> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
                   "<http://semanticscience.org/resource/SIO_000455> .")
        t(nid, "http://semanticscience.org/resource/SIO_000332", st["hasSubject"], True)
        t(nid, "http://semanticscience.org/resource/SIO_000253", st["hasRelation"], True)
        t(nid, "http://semanticscience.org/resource/SIO_000628", st["hasObject"], True)
        t(nid, "http://purl.org/dc/terms/description", st["text"], True)
        t(nid, "http://purl.org/np/vocab/polarity", st["polarity"], True)
        t(nid, "http://purl.org/np/vocab/confidenceLevel", st["confidenceLevel"], True)
        # 直接三元组：下游想当知识图谱用时不必再拼 SIO 结构
        if st["hasSubject"] and st["hasObject"]:
            t(base + slug(st["hasSubject"]),
              f"http://purl.org/np/vocab/relation/{st['hasRelation']}",
              base + slug(st["hasObject"]))

    for r in nano["provenance"]["records"]:
        eid = base + r["@id"].split(":", 1)[1]
        out.append(f"<{eid}> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
                   "<http://www.w3.org/ns/prov#Entity> .")
        t(eid, "http://www.w3.org/ns/prov#value", r["value"], True)
        out.append(f'<{eid}> <http://purl.org/np/vocab/page> '
                   f'"{r["page"]}"^^<http://www.w3.org/2001/XMLSchema#integer> .')
        t(eid, "http://purl.org/np/vocab/section", r["section"], True)
        t(eid, "http://purl.org/np/vocab/sentenceSha1", r["sentenceSha1"], True)
        t(eid, "http://www.w3.org/ns/prov#wasDerivedFrom", base + "paper")
    return out


def to_jsonl(claims: list[dict]) -> str:
    return "\n".join(json.dumps(c, ensure_ascii=False) for c in claims) + "\n"


#: 字段字典：既是给人看的说明，也是 validate() 的依据。两处共用一个真相。
REQUIRED_CLAIM_FIELDS = ("claim_id", "assertion", "subject", "predicate", "object",
                         "polarity", "evidence", "confidence")
REQUIRED_EVIDENCE_FIELDS = ("quote", "page", "section", "sentence_id", "sentence_sha1")


def validate(nano: dict) -> dict:
    """读得懂：结构自检。缺字段就报，且报出是哪条断言缺哪个字段。"""
    problems: list[dict] = []
    for k in ("@context", "head", "assertion", "provenance", "pubinfo"):
        if k not in nano:
            problems.append({"where": "root", "missing": k})
    heads = nano.get("head", {})
    for k in ("assertion", "provenance", "pubinfo"):
        if k not in heads:
            problems.append({"where": "head", "missing": k})

    n_pairs = len(nano.get("assertion", {}).get("statements", []))
    n_prov = len(nano.get("provenance", {}).get("records", []))
    if n_pairs != n_prov:
        problems.append({"where": "graph", "missing": "断言数与证据数不一致",
                         "assertions": n_pairs, "provenance": n_prov})

    for st in nano.get("assertion", {}).get("statements", []):
        rel = st.get("hasRelation")
        if rel not in RELATION_VOCAB:
            problems.append({"where": st.get("@id"), "missing": "relation 不在受控词表内",
                             "value": rel})
        if not st.get("hasSubject"):
            problems.append({"where": st.get("@id"), "missing": "hasSubject"})
        # 只有二元关系必须有宾语；「准确率下降」这类一元断言宾语本就为空
        if not st.get("hasObject") and rel in TRANSITIVE:
            problems.append({"where": st.get("@id"), "missing": "hasObject"})

    for r in nano.get("provenance", {}).get("records", []):
        for f in ("value", "page", "sentenceSha1"):
            if r.get(f) in (None, ""):
                problems.append({"where": r.get("@id"), "missing": f})
    return {"ok": not problems, "n_problems": len(problems), "problems": problems[:20],
            "n_assertions": n_pairs, "n_provenance": n_prov}


def selftest() -> int:
    ok = True

    def chk(c, label):
        nonlocal ok
        print(("  ✓ " if c else "  ✗ ") + label)
        ok = ok and c

    claims = [{
        "claim_id": "demo-c001", "assertion": "A 优于 B", "subject": "A",
        "predicate": "outperforms", "object": "B", "polarity": "positive",
        "conditions": "",
        "evidence": {"quote": "A 优于 B", "page": 2, "section": "Results",
                     "sentence_id": "s0003", "sentence_sha1": "deadbeef"},
        "confidence": {"level": "high", "basis": "带数值"}, "flags": [],
    }]
    nano = build("demo", {"title": "T", "year": "2024", "doi": "10.1/x",
                          "source_file": "t.pdf"}, claims, [])
    print("内置用例：")
    chk(nano["head"]["assertion"] == nano["assertion"]["@id"], "head 指向 assertion 图")
    chk(len(nano["assertion"]["statements"]) == 1, "一条断言进一个图")
    chk(nano["assertion"]["statements"][0]["rel"] == "vocab:relation/outperforms",
        "谓词映射到受控词表 IRI")
    v = validate(nano)
    chk(v["ok"], "结构自检通过")
    nt = to_ntriples(nano)
    chk(any("<http://purl.org/np/vocab/relation/outperforms>" in x for x in nt),
        "N-Triples 里有直接关系三元组")
    chk(all(x.endswith(" .") for x in nt), "N-Triples 每行以 ' .' 结尾")

    bad = json.loads(json.dumps(nano))
    bad["assertion"]["statements"][0]["hasObject"] = ""
    chk(not validate(bad)["ok"], "缺宾语被判为结构问题")
    print("  ✓" if ok else "  ✗", "selftest", "通过" if ok else "失败")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(selftest())
