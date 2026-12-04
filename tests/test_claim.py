#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""nano-claims 回归测试。

    python tests/test_claim.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG / "scripts"))

import claims as C  # noqa: E402
import nano as N  # noqa: E402
import pdftext as P  # noqa: E402
import run_case  # noqa: E402

FIX = HERE / "fixtures"
PAPER = FIX / "sample_paper.md"

SENT = {"sid": "s0001", "section": "Experiments", "page": 2, "sha1": "abc123def"}


def one(text, idx=1):
    return C.to_claim(text, "single", SENT, idx, "demo")


class T1PdfText(unittest.TestCase):
    def test_sections_from_markdown_headings(self):
        pages, engine, _ = P.extract_pages(PAPER)
        self.assertEqual(engine, "plain-text")
        secs = P.sections_from_pages(pages)
        names = [s["heading"] for s in secs]
        self.assertIn("Introduction", names)
        self.assertIn("Experiments", names)
        self.assertGreaterEqual(len(secs), 4)

    def test_sentence_stream_has_anchors(self):
        sents, info, _ = P.sentence_stream(PAPER)
        self.assertGreaterEqual(len(sents), 10)
        for s in sents:
            self.assertTrue(s["sid"].startswith("s"))
            self.assertTrue(s["section"])
            self.assertEqual(len(s["sha1"]), 12)
            self.assertGreaterEqual(s["page"], 1)

    def test_sha1_is_stable_across_runs(self):
        a, _, _ = P.sentence_stream(PAPER)
        b, _, _ = P.sentence_stream(PAPER)
        self.assertEqual([x["sha1"] for x in a], [x["sha1"] for x in b])

    def test_missing_file_does_not_crash(self):
        pages, engine, warns = P.extract_pages(FIX / "nope.pdf")
        self.assertEqual(engine, "none")
        self.assertTrue(warns)

    def test_paginate(self):
        self.assertEqual(len(P._paginate("a" * 10, per=4)), 3)
        self.assertEqual(P._paginate(""), [])

    def test_doc_meta_never_invents(self):
        sents, _, _ = P.sentence_stream(PAPER)
        meta = P.doc_meta(PAPER, sents)
        self.assertEqual(meta["source_file"], "sample_paper.md")
        self.assertIsInstance(meta["title"], str)


class T2Decompose(unittest.TestCase):
    def test_causal(self):
        parts = C.decompose("引入跨栏注意力使错误率降低了 37%，因此该机制值得推广。")
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0][1], "causal-premise")
        self.assertEqual(parts[1][1], "causal-conclusion")

    def test_parallel(self):
        parts = C.decompose("方法 A 提升了召回率；方法 B 降低了延迟。")
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(h == "parallel" for _, h in parts))

    def test_continuation_two_predicates(self):
        parts = C.decompose("本方法准确率达到 92.4%，显著优于按坐标排序的基线。")
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(h == "continuation" for _, h in parts))

    def test_anaphor_sentence(self):
        parts = C.decompose("现有工具在处理跨栏图表时普遍出错，这一缺口尚未被系统研究。")
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[1][1], "anaphor")

    def test_single(self):
        parts = C.decompose("该模型依赖几何坐标。")
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0][1], "single")

    def test_empty(self):
        self.assertEqual(C.decompose("   "), [])


class T3PredicateMapping(unittest.TestCase):
    CASES = [
        ("本方法优于基线", "outperforms"),
        ("准确率降低了 37%", "reduces"),
        ("召回率提升了 12%", "improves"),
        ("达到 92.4% 的准确率", "achieves"),
        ("该模型依赖几何坐标", "requires"),
        ("本文采用图神经网络", "uses"),
        ("该机制适用于三栏版面", "applies-to"),
        ("本文提出一种新方法", "proposes"),
        ("实验结果表明效果显著", "reports"),
        ("现有工具普遍出错", "fails"),
    ]

    def test_mapping(self):
        for text, want in self.CASES:
            c = one(text)
            self.assertIsNotNone(c, f"{text} 应能抽出断言")
            self.assertEqual(c["predicate"], want, f"{text} → {c['predicate']}")

    def test_more_specific_wins_over_reports(self):
        c = one("实验显示本方法优于基线")
        self.assertEqual(c["predicate"], "outperforms", "具体谓词优先于 reports")

    def test_shi_forces_causes(self):
        c = one("引入注意力机制使错误率降低了 37%")
        self.assertEqual(c["predicate"], "causes")
        self.assertIn("注意力", c["subject"])

    def test_use_in_word_not_taken_as_cause(self):
        """「使用」里的「使」不是使役动词，不能把谓词抢成 causes。"""
        c = one("该研究使用跨栏注意力降低错误率")
        self.assertNotEqual(c["predicate"], "causes")

    def test_relation_vocab_is_controlled(self):
        for _text, want in self.CASES:
            self.assertIn(want, C.PRED_SET)
            self.assertIn(want, N.RELATION_VOCAB, "受控词表必须有定义")


class T4ClaimFields(unittest.TestCase):
    def test_subject_object_split(self):
        c = one("本方法在三栏 PDF 上的阅读顺序恢复准确率达到 92.4%")
        self.assertIn("本方法", c["subject"])
        self.assertIn("92.4%", c["object"])

    def test_condition_extracted_from_subject(self):
        c = one("在三栏版面数据集上达到 92.4% 的准确率")
        self.assertIn("三栏", c["conditions"])
        self.assertEqual(c["subject"], "", "条件从句不该被当成主语")

    def test_leading_condition_clause(self):
        c = one("在双栏版面上，本方法的准确率可能略有下降")
        self.assertIn("双栏", c["conditions"])
        self.assertNotIn("在双栏", c["subject"])

    def test_trailing_adverbs_stripped(self):
        c = one("本方法的准确率可能略有下降")
        self.assertEqual(c["subject"], "本方法的准确率")

    def test_negation_polarity(self):
        c = one("该机制无法适用于加密字体文档")
        self.assertEqual(c["polarity"], "negative")

    def test_polarity_not_glued_to_subject(self):
        neg = C.to_claim("该方法未提升准确率", "single", SENT, 1, "d")
        pos = C.to_claim("该方法提升了准确率", "single", SENT, 2, "d")
        self.assertEqual(neg["subject"], "该方法")
        self.assertEqual(pos["subject"], "该方法")
        self.assertEqual(len(C.find_conflicts([pos, neg])), 1)

    def test_cite_marker_stripped_from_edges(self):
        c = one("现有工具在处理跨栏图表时普遍出错[3]")
        self.assertNotIn("[3]", c["subject"])
        self.assertNotIn("[3]", c["object"])
        self.assertIn("[3]", c["evidence"]["quote"], "证据原文保留引用编号以保真")

    def test_transitive_without_object_dropped(self):
        self.assertIsNone(one("本方法优于"))

    def test_intransitive_kept(self):
        c = one("准确率显著下降")
        self.assertEqual(c["object"], "")
        self.assertEqual(c["predicate"], "reduces")

    def test_pure_reporting_frame_dropped(self):
        self.assertIsNone(one("实验结果显示"))

    def test_correlates_splits_subject_object(self):
        c = one("跨栏注意力机制与版面复杂度正相关")
        self.assertEqual(c["subject"], "跨栏注意力机制")
        self.assertEqual(c["object"], "版面复杂度")

    def test_required_fields_present(self):
        c = one("本方法在三栏数据集上达到 92.4%")
        for f in N.REQUIRED_CLAIM_FIELDS:
            self.assertIn(f, c)
        for f in N.REQUIRED_EVIDENCE_FIELDS:
            self.assertIn(f, c["evidence"])

    def test_confidence_levels(self):
        self.assertEqual(one("本方法达到 92.4% 的准确率")["confidence"]["level"], "high")
        self.assertIn(one("本方法可能达到较高准确率")["confidence"]["level"],
                      {"medium", "low"})
        self.assertEqual(one("该机制显著优于其他方法")["confidence"]["level"], "medium")


class T5QualityChecks(unittest.TestCase):
    def test_overbroad(self):
        c = C.check_claims([one("所有版面分析方法都必须解决栏间顺序问题")])[0]
        self.assertIn("overbroad", [f["code"] for f in c["flags"]])

    def test_overbroad_suppressed_by_condition(self):
        c = C.check_claims([one("在三栏版面条件下，所有方法都必须解决栏间顺序问题")])[0]
        self.assertNotIn("overbroad", [f["code"] for f in c["flags"]])

    def test_no_baseline(self):
        c = C.check_claims([one("本方法显著优于基线")])[0]
        self.assertIn("no-baseline", [f["code"] for f in c["flags"]])

    def test_no_baseline_suppressed_by_number(self):
        c = C.check_claims([one("本方法显著优于基线，提升了 12%")])[0]
        self.assertNotIn("no-baseline", [f["code"] for f in c["flags"]])

    def test_inherited_subject_flagged(self):
        sents = [{"sid": "s1", "section": "S", "page": 1, "sha1": "x",
                  "text": "本方法准确率达到 92.4%，显著优于基线。"}]
        cl, _ = C.build_claims(sents, "d")
        sec = [c for c in cl if c["predicate"] == "outperforms"][0]
        self.assertTrue(sec.get("subject_inherited"))
        self.assertIn("subject-inherited", [f["code"] for f in sec["flags"]])

    def test_dedupe(self):
        a = C.to_claim("本方法达到 92.4%", "single", SENT, 1, "d")
        b = C.to_claim("本方法达到 92.4%", "single", SENT, 2, "d")
        kept, merged = C.dedupe([a, b])
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(merged), 1)
        self.assertEqual(kept[0]["claim_id"], "d-c001")

    def test_char_offset_points_into_sentence(self):
        """偏移写死 0 会让按字符截取证据的人截错位置。"""
        sents = [{"sid": "s1", "section": "R", "page": 1, "sha1": "x",
                  "text": "本方法达到 92.4%，显著优于基线。"}]
        cl, _ = C.build_claims(sents, "d")
        sec = [c for c in cl if c["predicate"] == "outperforms"][0]
        off = sec["evidence"]["char_offset_in_sentence"]
        self.assertGreater(off, 0)
        self.assertEqual(sents[0]["text"][off:off + 4], "显著优于")

    def test_incomplete_causal_pair_relabelled(self):
        """结论子句抽不出谓词时，剩下的前提不能再挂着 causal-premise 标签。"""
        sents = [{"sid": "s1", "section": "R", "page": 1, "sha1": "x",
                  "text": "引入注意力使错误率降低了 37%，因此该机制值得推广。"}]
        cl, _ = C.build_claims(sents, "d")
        self.assertEqual(len(cl), 1)
        self.assertEqual(cl[0]["decomposition"], "single")
        self.assertIn("causal-pair-incomplete", [f["code"] for f in cl[0]["flags"]])


class T6NanoExport(unittest.TestCase):
    def setUp(self):
        sents = [{"sid": "s1", "section": "Results", "page": 2, "sha1": "abc",
                  "text": "本方法在三栏数据集上达到 92.4%，显著优于基线。"}]
        self.claims, _ = C.build_claims(sents, "demo")
        self.nano = N.build("demo", {"title": "T", "year": "2024", "doi": "10.1/x",
                                     "source_file": "t.md"}, self.claims, [])

    def test_four_graphs(self):
        for k in ("head", "assertion", "provenance", "pubinfo"):
            self.assertIn(k, self.nano)
        self.assertEqual(self.nano["head"]["assertion"], self.nano["assertion"]["@id"])

    def test_assertion_and_provenance_same_length(self):
        self.assertEqual(len(self.nano["assertion"]["statements"]),
                         len(self.nano["provenance"]["records"]))

    def test_provenance_carries_page_and_fingerprint(self):
        r = self.nano["provenance"]["records"][0]
        self.assertEqual(r["page"], 2)
        self.assertEqual(r["sentenceSha1"], "abc")
        self.assertTrue(r["value"])

    def test_validate_ok(self):
        self.assertTrue(N.validate(self.nano)["ok"])

    def test_validate_catches_bad_relation(self):
        bad = json.loads(json.dumps(self.nano))
        bad["assertion"]["statements"][0]["hasRelation"] = "made-up"
        self.assertFalse(N.validate(bad)["ok"])

    def test_ntriples(self):
        nt = N.to_ntriples(self.nano)
        self.assertTrue(all(x.endswith(" .") for x in nt))
        self.assertTrue(any("relation/" in x for x in nt))

    def test_jsonl_roundtrip(self):
        lines = N.to_jsonl(self.claims).strip().splitlines()
        self.assertEqual(len(lines), len(self.claims))
        self.assertEqual(json.loads(lines[0])["claim_id"], self.claims[0]["claim_id"])

    def test_ids_stable(self):
        again = N.build("demo", {"title": "T"}, self.claims, [])
        self.assertEqual([s["@id"] for s in again["assertion"]["statements"]],
                         [s["@id"] for s in self.nano["assertion"]["statements"]])


class T7RunCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nc_"))
        self.out = self.tmp / "out"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_end_to_end(self):
        res = run_case.run(FIX, self.out, self.out / ".work")
        self.assertEqual(res["status"], "ok")
        for name in ("result.json", "nanopublication.json", "claims.jsonl",
                     "claims.nt", "evidence_report.md"):
            self.assertTrue((self.out / name).exists(), f"缺 {name}")
        self.assertGreaterEqual(res["evidence"]["n_claims"], 8)
        self.assertTrue(res["validation"]["ok"])

    def test_every_claim_has_page_and_quote(self):
        res = run_case.run(FIX, self.out, self.out / ".work")
        for c in res["claims"]:
            self.assertTrue(c["evidence"]["quote"])
            self.assertGreaterEqual(c["evidence"]["page"], 1)
            self.assertTrue(c["evidence"]["section"])

    def test_empty_dir_fails(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        res = run_case.run(empty, self.out, self.out / ".work")
        self.assertEqual(res["status"], "failed")
        d = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(d["status"], "failed")

    def test_contract_fields_filled(self):
        d = self.tmp / "c"
        d.mkdir()
        shutil.copy(PAPER, d / "paper.md")
        (d / "case.json").write_text(json.dumps({
            "case_id": "c-001",
            "output_contract": {"claims": None, "evidence": None, "nanopublication": None,
                                "uncertainty": None, "case_id": None, "status": None},
        }), encoding="utf-8")
        res = run_case.run(d, self.out, self.out / ".work")
        self.assertEqual(res["case_id"], "c-001")
        self.assertTrue(res["claims"])
        self.assertIsNotNone(res["nanopublication"])
        self.assertIsNotNone(res["uncertainty"])

    def test_pdf_input_without_text_fails_honestly(self):
        d = self.tmp / "badpdf"
        d.mkdir()
        (d / "paper.pdf").write_bytes(b"%PDF-1.4 not really a pdf")
        res = run_case.run(d, self.out, self.out / ".work")
        self.assertEqual(res["status"], "failed")
        self.assertTrue(res["uncertainty"])


class T8ResourceLimits(unittest.TestCase):
    def test_package_limits(self):
        files = [p for p in PKG.rglob("*") if p.is_file()
                 and not any(x in p.parts for x in (".git", "_run", "__pycache__"))]
        self.assertLessEqual(len(files), 50)
        total = 0
        for p in files:
            self.assertLessEqual(p.stat().st_size, 500 * 1024, f"{p.name} 超 500KB")
            self.assertFalse(p.is_symlink())
            total += p.stat().st_size
        self.assertLessEqual(total, 2 * 1024 * 1024)

    def test_text_only(self):
        for p in PKG.rglob("*"):
            if p.is_file() and "tests" in p.parts:
                self.assertIn(p.suffix.lower(), {".py", ".md", ".txt", ".json"},
                              f"{p.name} 不是文本资源")


class TContractAndIdempotency(unittest.TestCase):
    """两个踩过的坑：契约字段被置空、以及重跑把上一轮产物当输入吞回去。"""

    def test_contract_plural_keys_filled(self):
        import run_case
        with tempfile.TemporaryDirectory() as d:
            inp = Path(d, "in")
            out = Path(d, "out")
            inp.mkdir()
            (inp / "case.json").write_text(
                '{"case_id": "cx", "output_contract": '
                '["nanopublications", "claims", "evidence", "validation", "status"]}',
                encoding="utf-8")
            (inp / "paper.md").write_text(
                "# T\n\n## Abstract\n\n本文提出一种跨栏注意力的阅读顺序恢复方法。\n",
                encoding="utf-8")
            res = run_case.run(inp, out, out / ".work")
            for k in ("nanopublications", "claims", "evidence", "validation"):
                self.assertIsNotNone(res.get(k), f"契约字段 {k} 被置空了")
            self.assertEqual(res["nanopublications"], res["nanopublication"])

    def test_rerun_does_not_eat_own_output(self):
        import run_case
        with tempfile.TemporaryDirectory() as d:
            inp = Path(d, "in")
            out = inp / "out"
            inp.mkdir()
            (inp / "case.json").write_text('{"case_id": "cx"}', encoding="utf-8")
            body = "# T\n\n## Abstract\n\n本文提出一种方法。第二个断言在这里。\n"
            (inp / "paper.md").write_text(body, encoding="utf-8")
            first = run_case.run(inp, out, out / ".work")
            second = run_case.run(inp, out, out / ".work")
            self.assertEqual(len(first["claims"]), len(second["claims"]),
                             "重跑时把 out/ 里的 evidence_report.md 也当成了论文")



if __name__ == "__main__":
    unittest.main(verbosity=2)
