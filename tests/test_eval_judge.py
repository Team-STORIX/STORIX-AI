"""LLM 판정(eval.judge): API 를 부르지 않는 부분만 본다."""

from eval.judge import Verdict, Verdicts, to_judgments, user_message


def test_to_judgments_keeps_o_x_and_drops_unknown_and_unasked():
    result = Verdicts(verdicts=[
        Verdict(work_id=1, verdict="O", reason="회귀 · 복수가 설명에 있음"),
        Verdict(work_id=2, verdict="X", reason="복수가 없음"),
        Verdict(work_id=3, verdict="모름", reason="설명이 짧음"),
        Verdict(work_id=99, verdict="O", reason="묻지 않은 작품"),
    ])
    items, unknown = to_judgments("Q001", result, {1, 2, 3}, "llm:test")
    assert [(j.work_id, j.relevant) for j in items] == [(1, True), (2, False)]
    assert unknown == 1 and items[0].by == "llm:test" and items[0].note == "회귀 · 복수가 설명에 있음"


def test_user_message_has_only_work_info_not_title():
    msg = user_message("회귀 복수물", "회귀 + 복수",
                       [{"workId": 7, "title": "비밀 제목", "worksType": "웹툰", "genre": "무협",
                         "hashtags": ["회귀"], "description": "다시 돌아가 복수한다"}])
    assert "workId=7" in msg and "회귀 + 복수" in msg and "다시 돌아가 복수한다" in msg
    assert "비밀 제목" not in msg  # 제목으로 아는 내용으로 판정하지 않게
