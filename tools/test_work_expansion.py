"""Checks for the 2026-12-25 work-document import."""

from collections import Counter
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from expand_work import STAGE, Page, load, procedure_text, read_front_matter, unitkey
from work_examples_stage import examples
from work_specs_stage import extract


def records(name):
    with (STAGE / name).open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


class WorkExpansionTests(unittest.TestCase):
    def test_scope_coverage(self):
        duties = load("stage1")
        self.assertEqual({unitkey(v) for v in duties}, {unitkey(v) for v in load("units")})
        self.assertEqual(sum(v["candidate_kind"] == "numbered_duty" for v in duties), 2810)
        pages = {page for v in duties for page in v["pdf_pages"]}
        self.assertEqual(pages, set(range(29, 298)))

    def test_sources_cover_all_registered_documents(self):
        events = records("등록근거.tsv")
        pages = {row["문서 ID"] for row in records("manifest.tsv")}
        self.assertEqual(pages, {row["문서 ID"] for row in events})
        accepted = [row for row in events if row["단계"] == "2"]
        self.assertEqual(len(accepted) + len(records("보류와통합.tsv")), len(load("stage2")))
        ocr = {v["file"] for v in load("stage2") if v.get("source_quality") == "ocr"}
        self.assertFalse({row["원본"] for row in accepted} & ocr)
        self.assertTrue(all("조" in row["위치"] for row in accepted))

    def test_deleted_article_and_active_sentence(self):
        self.assertEqual(procedure_text("제11조 삭제 <2013.8.27>."), "")
        self.assertEqual(procedure_text("[제목개정 2021. 10. 28.]."), "")
        text = "이력은 임의로 수정·삭제할 수 없다."
        self.assertEqual(procedure_text(text), text)

    def test_examples_have_only_one_work_per_original_notice(self):
        cases = [pair for row in examples() for pair in row["examples"]]
        tasks = Counter(target for _, target in cases)
        self.assertEqual(len(tasks), 361)
        self.assertNotIn("task_bn-0008251", tasks)
        self.assertNotIn("task_0000061218", tasks)
        self.assertNotIn("notice_2015122300021233", {notice for notice, _ in cases})
        self.assertEqual(max(tasks.values()), 1)

    def test_incomplete_spec_is_held(self):
        heading = dict(cont_level=2, table_content="제출물", group_title="1.4 제출물")
        table = dict(cont_level=3, cont_type_cd="abTB01", full_content="<table></table>")
        self.assertTrue(extract([heading, table])[0]["skip"])

    def test_repeat_enrichment_preserves_text_and_single_footnote(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            p = Page("work", "업무 시험", "경영지원", None, "proc")
            p.aliases = {"업무시험", "다른 이름", "다른이름"}
            ref = p.source(dict(file="자료.pdf", locator="제1조", citation="업무편람 제1조."))
            p.intro = "공개자료 시험이다." + p.marker([ref])
            p.body("세부 사항", ["처리 절차"], [ref])
            p.existing = p.render(base)
            m, _ = read_front_matter(p.existing)
            self.assertEqual(len(m["aliases"]), 1)
            before = p.existing.read_bytes()
            self.assertEqual(before, p.render(base).read_bytes())
