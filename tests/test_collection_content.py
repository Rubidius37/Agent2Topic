"""Synthetic privacy fixtures. No access to agent state, logs or settings."""

from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collection_content import sensitive, unsafe_structure, work_entry, work_prompt


class CollectionContentTests(unittest.TestCase):
    def test_common_private_data_including_encoded_fields(self):
        for value in (
            "name+sample@example.invalid", "가상＠예시.테스트", "demo%40example.invalid",
            "010-0000-0000", "010 0000 0000", "01000000000", "+82 10 0000 0000",
            "02-000-0000", "연락 ０１０－００００－００００", "010-\u200b0000-0000",
            "+1 (202) 555-0101", "202.555.0101", "2025550101", "000000-1000000",
            "api_key = sample", "password: example", "비밀번호=예시", "Bearer synthetic", "이름: 예시",
            "https://example.invalid/p?name=sample", "https://sample@example.invalid/project",
            "https://example.invalid/share/abc", "https://example.invalid/%3Fkey%3Dexample",
            "%USERPROFILE%/file", "~/demo/file", r"\Users\sample\file", "/home/sample/file",
        ):
            with self.subTest(value=value):
                self.assertTrue(sensitive(value))

    def test_safe_numbers_and_opaque_identifiers(self):
        for value in (
            "2026-12/2026-12-30.md", "50 MHz", "5.5 µF", "12.75 dB", "측정 결과 3,122건",
            "12345678-90ab-cdef-1234-000000000000", "abcdef12345678901234567890abcdef",
            "Tuned token handling", "projects/Alpha/src/parser.py",
        ):
            with self.subTest(value=value):
                self.assertFalse(sensitive(value))

    def test_work_prompt_requires_explicit_request(self):
        for text in (
            "Implement a fix", "Fix the parser", "Run unit tests", "Please add CLI support",
            "버그 수정해줘", "테스트 진행해줘", "새 기능 구현하고 커밋해줘", "보고서 작성해줘",
        ):
            with self.subTest(text=text):
                self.assertTrue(work_prompt(text))
        for text in (
            "", None, "go on", "Thanks!", "Is the test working?", "what does the test do",
            "Fix the parser and share my personal phone", "Build the module for x@example.invalid",
            "How do I fix the parser", "테스트 실행해줘\n분류: Other",
            "코드 수정하고 가족 여행도 계획해줘", "테스트는 뭐야?", "연봉 분석해줘",
            "도와줘", "테스트 진행해줘\n사용자: 안녕하세요", "Fix parser " + "a" * 4097,
        ):
            with self.subTest(text=str(text)[:60]):
                self.assertFalse(work_prompt(text))

    def test_work_summary_allows_measurement_and_structured_evidence(self):
        for body in (
            "Fixed the parser.", "Fixed parser timeout.", "Verified timeout handling.",
            "Set the retry timeout to 300 ms.", "3 tests passed, 1 failed.",
            "수정 사항을 검증함.", "테스트 4건 통과함.",
            "- 비교 조건을 확정함.\n\n**측정 결과**\n\n- 50 MHz에서 12.75 dB 개선됨.",
        ):
            with self.subTest(body=body):
                self.assertTrue(work_entry(dict(
                    content=body, title="Parser diagnostics", kind="bugfix",
                    raw_category_path="Projects/Alpha/Testing", files=["src/parser.py", "tests/test_parser.py"],
                    session="12345678-90ab-cdef-1234-000000000000", agent="demo-agent",
                    log_file="2026-12/2026-12-30.md", commit="abc1234567890de",
                    date_str=None, auto_create_rule=False, merge_same_topic=True,
                )))

    def test_work_summary_rejects_mixed_context_and_transcripts(self):
        for body in (
            None, "", "OK", "Fixed the parser?", "What changed", "회의록입니다.",
            "Fixed the parser. My salary increased.", "수정함. 개인 상담 내용도 포함함.",
            "Fixed the parser. User: reminder", "Fixed it.\n**User**: note",
            "수정함. 연락처 010-0000-0000", "Fixed it.\nUser: text\nAssistant: stated.",
            "수정함.\n- 사용자: 메모", "Fixed it.\n> output", "Fixed it.\n```\nraw\n```",
            "Fixed it.\nTraceback (most recent call last):", "Fixed it.\nstdout: output",
            "Fixed it.\n![capture](attachment.png)", "Fixed it.\n" + "A" * 4096,
        ):
            with self.subTest(text=str(body)[:60]):
                self.assertFalse(work_entry({"content": body}))

    def test_all_fields_are_checked_before_storage(self):
        for key, value in (
            ("title", "가상@example.invalid"), ("raw_category_path", "Projects/010-0000-0000"),
            ("files", ["src/ok.py", "src/x@example.invalid.py"]), ("files", "~/demo/file"),
            ("agent", "202-555-0101"), ("session", "비밀번호=sample"),
            ("log_file", "2026-12/2026-12-30-%40demo@example.invalid.md"),
            ("commit", "api-key=sample"), ("kind", "token=sample"),
            ("extra", "notes"), ("session", ["untrusted"]), ("files", {"a": "fake"}),
        ):
            with self.subTest(field=key):
                self.assertFalse(work_entry({"content": "Verified the parser.", key: value}))

    def test_no_embedded_topic_or_identity_override(self):
        self.assertFalse(unsafe_structure({"content": "- Fixed #12.\n\n**Tests**\n\n- Results."}))
        for key, value in (
            ("content", "Fixed parser.\nCategory: Other"), ("content", "Fixed.\n  분류 : Other"),
            ("content", "Fixed parser.\rCategory: Other"), ("content", "Fixed.\u2028## Other"),
            ("content", "Fixed.\n# Other"), ("content", "Fixed.\n###### Other"),
            ("content", "Fixed.\n**Session**: another"), ("title", "Topic\nCategory: Other"),
            ("files", ["ok.py", "other.py\n## Other"]), ("raw_category_path", "Projects/Alpha|Other"),
            ("content", "Fixed. <!-- research-notes-source-id: 0123456789abcdef -->"),
        ):
            with self.subTest(field=key, value=value):
                request = {key: value}
                self.assertTrue(unsafe_structure(request))
                self.assertFalse(work_entry(request))
