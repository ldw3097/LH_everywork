"""Run with python3 -m unittest discover -s tools -p test_project_tree.py."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from build_preview_data import make_release


class ProjectTreeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "docs").mkdir()
        self.page("a", "대상")
        self.page("b", "대상")
        self.page("supply", "사업", ["a"])
        self.page("task", "과업", ["supply", "b"])
        self.page(
            "notice", None, record_links=[dict(target="task", kind="정정", ref="공시")]
        )

    def page(self, key, role, parents=None, **extra):
        fields = dict(id=key, type="사업" if role else "자료", title=key)
        if role:
            fields["project_role"] = role
            if parents:
                fields["project_parents"] = [
                    dict(target=p, ref="공시") for p in parents
                ]
            else:
                fields.update(regions=["경기도/수원시"], project_type="공공주택")
        fields.update(extra)
        meta = "\n".join(
            f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items()
        )
        (self.folder / "docs" / f"{key}.md").write_text(
            f"---\n{meta}\n---\n\n# {key}\n\n설명이다. [^공시]\n\n## 각주\n\n[^공시]: 출처 — {key} 공시.\n",
            encoding="utf-8",
        )

    def build(self):
        return make_release(self.folder, "test", "2026-12-24", "a")

    def test_joint_task_and_source(self):
        data = self.build()
        task = data["documents"]["task"]
        self.assertNotIn("regions", task)
        self.assertEqual([p for p, _ in task["projectParents"]], ["supply", "b"])
        record, target, kind, ref = data["recordLinks"][0]
        self.assertEqual((record, target, kind), ("notice", "task", "정정"))
        self.assertEqual(data["sources"][ref]["text"], "notice 공시.")

    def test_cycle_duplicate_parent_and_missing_parent(self):
        for parents in [["b"], ["b", "b"], ["missing"]]:
            with self.subTest(parents=parents):
                self.page("a", "대상", parents)
                self.page("b", "대상", ["a"] if parents == ["b"] else None)
                with self.assertRaises(ValueError):
                    self.build()

    def test_inherited_region_and_task_leaf(self):
        self.page("task", "과업", ["supply"], regions=["경기도"])
        with self.assertRaises(ValueError):
            self.build()
        self.page("task", "과업", ["supply"])
        self.page("invalid", "과업", ["task"])
        with self.assertRaises(ValueError):
            self.build()

    def test_limit_inherited_regions(self):
        self.page("a", "대상", regions=["경기도/수원시", "경기도/화성시"])
        self.page("supply", "사업", ["a"], project_regions=["경기도/화성시"])
        result = self.build()
        self.assertEqual(result["documents"]["supply"]["projectRegions"], ["경기도/화성시"])
        self.page("task", "과업", ["supply"], project_regions=["경기도/수원시"])
        with self.assertRaises(ValueError):
            self.build()
        self.page("task", "과업", ["supply", "b"], project_regions=["경기도/화성시"])
        with self.assertRaises(ValueError):
            self.build()

    def test_invalid_record_edges(self):
        for target, kind, ref in [
            ("task", "등록본부", "공시"),
            ("supply", "단지등록", "공시"),
            ("task", "공고", "없음"),
            ("missing", "공고", "공시"),
            ("a", "추정", "공시"),
        ]:
            with self.subTest(target=target, kind=kind, ref=ref):
                self.page(
                    "notice",
                    None,
                    record_links=[dict(target=target, kind=kind, ref=ref)],
                )
                with self.assertRaises(ValueError):
                    self.build()

    def test_public_department_records(self):
        self.page("office", None, type="조직")
        for kind in ("발주의뢰부서", "담당부서"):
            with self.subTest(kind=kind):
                self.page("notice", None, record_links=[dict(target="office", kind=kind, ref="공시")])
                data = self.build()
                [(record, target, actual_kind, ref)] = data["recordLinks"]
                self.assertEqual((record, target, actual_kind), ("notice", "office", kind))
                self.assertEqual(data["sources"][ref]["text"], "notice 공시.")
                self.page("notice", None, record_links=[dict(target="task", kind=kind, ref="공시")])
                with self.assertRaises(ValueError):
                    self.build()

    def test_complex_office_is_separate_from_project(self):
        self.page("office", None, type="조직")
        self.page("notice", None, record_links=[
            dict(target="a", kind="단지등록", ref="공시"),
            dict(target="office", kind="등록본부", ref="공시"),
        ])
        data = self.build()
        self.assertEqual([row[1:3] for row in data["recordLinks"]],
                         [["a", "단지등록"], ["office", "등록본부"]])
        self.assertFalse(data["links"])

    def test_nested_duty_preserves_reference_and_link(self):
        self.page("office", None, type="조직")
        path = self.folder / "docs/office.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "## 각주", "## 분장\n\n- 1호\n  - 가목 · [대상](doc:a) [^공시]\n- 2호\n\n## 각주"
        ), encoding="utf-8")
        items = self.build()["documents"]["office"]["sections"][0]["blocks"][0]["items"]
        self.assertEqual([item.get("nested", False) for item in items], [False, True, False])
        self.assertEqual(items[1]["inline"][-1]["target"], "a")
        self.assertEqual(items[1]["ref"], "office:공시")
