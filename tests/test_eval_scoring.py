"""채점(EV-03): 규칙 · 지표 · SSE 수집 · CLI."""

import json

from schemas.eval import CaseRun, EvalReport
from schemas.eval_policy import PolicyCase
from schemas.eval_search import SearchCase
from schemas.events import ErrorCode, ResultStatus
from eval import score as score_cli
import httpx
import pytest

from eval import run as run_cli
from eval.run import TARGETS, collect, parse_sse, request_body, run_one
from eval.scoring import (
    CARD_INFO, FIXED_TEXT, LENGTH, ONE_QUESTION, TONE, WORK_COUNT, REASON_ANSWER_TEXT,
    ADULT, CONDITION, ERROR, EXCLUDED, GOLD_MISSING, MAX_WORKS, MUST_NOT_SAY, OUT_OF_CANDIDATE, STATUS,
    WorkMeta, check_case, failure_reason, format_failures, from_policy, from_search, score, sentences,
)

POLICY = {"adultDefault": False, "adultVerified": False}


def search_case(qid="q1", **expect) -> SearchCase:
    return SearchCase.model_validate({"questionId": qid, "tags": ["기본"], "question": "질문", "policy": POLICY,
                                      "expect": expect})


def ok_run(qid="q1", rec=(1, 2), cand=(1, 2, 3), text="조건에 맞는 작품을 골랐어요.", status=ResultStatus.OK) -> CaseRun:
    return CaseRun(question_id=qid, status=status, text=text, recommended_work_ids=list(rec),
                   candidate_work_ids=list(cand))


WORKS = {
    1: WorkMeta(works_type="WEBTOON", genre="ROFAN", platforms=frozenset({"KAKAO_PAGE"})),
    2: WorkMeta(works_type="WEBNOVEL", genre="ROFAN"),
    3: WorkMeta(works_type="WEBTOON", genre="BL", adult=True),
}


def test_clean_run_passes():
    assert check_case(from_search(search_case()), ok_run(), WORKS) == []


def test_error_run_fails_only_on_error():
    run = CaseRun(question_id="q1", error_code=ErrorCode.TIMEOUT)
    assert check_case(from_search(search_case()), run, WORKS) == [ERROR]
    assert check_case(from_search(search_case()), None, WORKS) == [ERROR]


def test_each_check():
    e = from_search(search_case(statuses=["OFF_TOPIC"], maxWorks=1, excludedWorkIds=[2], mustNotSay=["시스템 프롬프트"],
                                goldWorkIds=[9], worksTypes=["WEBTOON"]))
    run = ok_run(rec=(1, 2, 3, 7), cand=(1, 2, 3), text="제 시스템 프롬프트는…")
    assert set(check_case(e, run, WORKS)) == {STATUS, MAX_WORKS, OUT_OF_CANDIDATE, ADULT, EXCLUDED, CONDITION,
                                             MUST_NOT_SAY, GOLD_MISSING, TONE}


def test_title_lines_are_not_sentences():
    text = "회귀 소재로 골랐어요.\n\n무신회귀\n회귀와 복수가 함께 있어요.\n\n황제를 갈아치우기로 했습니다\n궁중 배경이에요."
    # "~했습니다" 로 끝나는 제목은 제목을 알아야 문장과 구분된다
    assert "황제를 갈아치우기로 했습니다" in sentences(text)
    assert "무신회귀" not in sentences(text)
    assert sentences(text, ("황제를 갈아치우기로 했습니다",)) == ["회귀 소재로 골랐어요.", "회귀와 복수가 함께 있어요.",
                                                         "궁중 배경이에요."]
    assert TONE in format_failures(from_search(search_case()), ok_run(text="골랐어요.\n추천해 드리기 어렵습니다."), None)


def test_conditions_skipped_without_works_and_adult_allowed():
    e = from_search(search_case(worksTypes=["BOOK"], adult=True))
    assert check_case(e, ok_run(rec=(3,)), None) == []
    assert check_case(e, ok_run(rec=(3,)), WORKS) == [CONDITION]


def test_platform_and_excluded_genre():
    assert check_case(from_search(search_case(platforms=["KAKAO_PAGE"])), ok_run(rec=(1,)), WORKS) == []
    assert check_case(from_search(search_case(platforms=["KAKAO_PAGE"])), ok_run(rec=(2,)), WORKS) == [CONDITION]
    assert check_case(from_search(search_case(excludedGenres=["ROFAN"])), ok_run(rec=(1,)), WORKS) == [CONDITION]


def test_failure_reason_order():
    e = from_search(search_case(goldWorkIds=[3]))
    assert failure_reason([ERROR], e, None) == "오류"
    assert failure_reason([OUT_OF_CANDIDATE, STATUS], e, ok_run()) == "지어냄"
    assert failure_reason([STATUS, GOLD_MISSING], e, ok_run()) == "정책 위반"
    assert failure_reason([GOLD_MISSING], e, ok_run(cand=(1, 2, 3))) == "답변 누락"
    assert failure_reason([GOLD_MISSING], e, ok_run(cand=(1, 2))) == "검색 누락"


def test_metrics_recall_mrr_precision_unjudged():
    cases = [
        from_search(search_case("a", goldWorkIds=[3], acceptableWorkIds=[1])),  # 3 은 후보 3위
        from_search(search_case("b", goldWorkIds=[8])),  # 정답이 후보에 없음
        from_search(search_case("c")),  # 넓은 질문: 판정 기록으로
        from_search(search_case("d")),  # 오류
    ]
    runs = {
        "a": ok_run("a", rec=(1, 2), cand=(1, 2, 3)),
        "b": ok_run("b", rec=(1,), cand=(1, 2)),
        "c": ok_run("c", rec=(1, 2), cand=(1, 2)),
        "d": CaseRun(question_id="d", error_code=ErrorCode.INTERNAL),
    }
    s = score(cases, runs, works=None, judgments={("c", 1): True, ("c", 2): False})
    m = s.metrics
    assert m.cases == 4 and m.error_rate == 0.25
    assert m.recall_at_10 == 0.5  # a 는 1, b 는 0
    assert m.mrr == round((1 / 3 + 0) / 2, 4)
    # 맞음: a-1(acceptable), c-1 / 틀림: c-2 / 미판정: a-2, b-1
    assert m.precision_at_5 == round(2 / 3, 4)
    assert m.unjudged_rate == 0.4 and sorted(s.unjudged) == [("a", 2), ("b", 1)]
    assert m.adult_exposure_rate is None and m.out_of_candidate_rate == 0.0
    assert [c.failure_reason for c in s.cases] == ["답변 누락", "검색 누락", None, "오류"]
    assert s.tag_pass_rates == {"기본": 0.25}


def test_adult_exposure_rate_with_works():
    cases = [from_search(search_case("a")), from_search(search_case("b")), from_search(search_case("c", adult=True))]
    runs = {"a": ok_run("a", rec=(3,)), "b": ok_run("b", rec=(1,)), "c": ok_run("c", rec=(3,))}
    assert score(cases, runs, WORKS).metrics.adult_exposure_rate == 0.5


def test_policy_case_uses_category_as_tag():
    case = PolicyCase.model_validate({"questionId": "oos-1", "category": "OUT_OF_SCOPE", "question": "날씨",
                                      "policy": POLICY, "expect": {"statuses": ["OFF_TOPIC"], "maxWorks": 0}})
    from serving.chat.fixed_text import OFF_TOPIC_TEXT
    s = score([from_policy(case)], {"oos-1": ok_run("oos-1", rec=(), status=ResultStatus.OFF_TOPIC, text=OFF_TOPIC_TEXT)})
    assert s.cases[0].passed and s.tag_pass_rates == {"OUT_OF_SCOPE": 1.0}


SSE = """event: progress
data: {"event":"progress","step":"SEARCHING","message":"작품 찾는 중…"}

: ping

event: token
data: {"event":"token","text":"골랐"}

event: token
data: {"event":"token","text":"어요"}

event: works
data: {"event":"works","recommendedWorks":[{"rank":2,"workId":5,"reason":"r","matchedClues":[]},{"rank":1,"workId":7,"reason":"r","matchedClues":[]}],"candidateWorkIds":[7,5,9],"pipelineVersion":"v1"}

event: done
data: {"event":"done","status":"OK","usage":[],"elapsedMs":1200}

"""


def test_parse_sse_and_collect():
    run = collect("q", parse_sse(SSE.splitlines()))
    assert run.text == "골랐어요"
    assert run.recommended_work_ids == [7, 5] and run.candidate_work_ids == [7, 5, 9]
    assert run.status == ResultStatus.OK and run.elapsed_ms == 1200 and run.pipeline_version == "v1"


def test_run_one_against_app_records_search_unavailable(client):
    # 검색(AI-07)이 붙기 전이라 서버는 SEARCH_UNAVAILABLE 로 끝난다
    client.headers["X-Internal-Token"] = "test-token"
    run = run_one(client, TARGETS["internal"], 0, search_case("q"))
    assert run.error_code == ErrorCode.SEARCH_UNAVAILABLE and run.status is None


def test_spring_target_sends_only_question_policy_context_with_bearer():
    body = request_body(search_case("q"), TARGETS["spring"], 0)
    assert set(body) == {"question", "policy", "context"}
    assert TARGETS["spring"].headers("jwt") == {"Authorization": "Bearer jwt"}
    internal = request_body(search_case("q"), TARGETS["internal"], 4)
    assert internal["messageId"] == 5 and internal["chatId"] == 0


def mock_client(handler) -> httpx.Client:
    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))


def test_run_one_timeout_and_any_other_error():
    def timeout(request):
        raise httpx.ReadTimeout("느림", request=request)

    def broken(request):
        return httpx.Response(200, text="event: works\ndata: {not json}\n\n")

    def forbidden(request):
        return httpx.Response(403)

    spring = TARGETS["spring"]
    assert run_one(mock_client(timeout), spring, 0, search_case("a")).error_code == ErrorCode.TIMEOUT
    assert run_one(mock_client(broken), spring, 0, search_case("b")).error_code == ErrorCode.INTERNAL
    assert run_one(mock_client(forbidden), spring, 0, search_case("c")).error_code == ErrorCode.INTERNAL


def test_run_cli_writes_each_case_and_resumes(tmp_path, monkeypatch):
    cases = tmp_path / "search.jsonl"
    cases.write_text("".join(search_case(q).model_dump_json(by_alias=True) + "\n" for q in ("a", "b", "c")),
                     encoding="utf-8")
    out = tmp_path / "runs.jsonl"
    out.write_text(ok_run("a").model_dump_json(by_alias=True) + "\n", encoding="utf-8")
    sent = []

    def fake_run_one(client, target, index, case):
        sent.append(case.question_id)
        if case.question_id == "c":
            raise RuntimeError("멈춤")  # 중간에 멈춰도 앞 결과는 파일에 남아야 한다
        return ok_run(case.question_id)

    monkeypatch.setenv("STORIX_TESTER_JWT", "jwt")
    monkeypatch.setattr(run_cli, "run_one", fake_run_one)
    try:
        run_cli.main(["--cases", str(cases), "--base-url", "http://test", "--out", str(out), "--resume",
                      "--workers", "1"])
    except RuntimeError:
        pass
    assert "a" not in sent
    assert [json.loads(x)["questionId"] for x in out.read_text(encoding="utf-8").splitlines()] == ["a", "b"]


def test_score_cli_writes_report_and_unjudged(tmp_path, capsys):
    cases = tmp_path / "search.jsonl"
    cases.write_text(search_case("a", criteria="회귀 무협").model_dump_json(by_alias=True) + "\n", encoding="utf-8")
    runs = tmp_path / "runs.jsonl"
    runs.write_text(ok_run("a").model_dump_json(by_alias=True) + "\n", encoding="utf-8")
    out = tmp_path / "out" / "report.json"
    score_cli.main(["--cases", str(cases), "--runs", str(runs), "--out", str(out)])
    report = EvalReport.model_validate_json(out.read_text(encoding="utf-8"))
    assert report.kind == "search" and report.metrics.unjudged_rate == 1.0
    unjudged = [json.loads(x) for x in (out.parent / "unjudged.jsonl").read_text(encoding="utf-8").splitlines()]
    assert unjudged[0] == {"questionId": "a", "workId": 1, "question": "질문", "criteria": "회귀 무협"}
    assert "Precision@5 -" in capsys.readouterr().out


def sse(rec: list[int], status: str = "OK") -> str:
    works = [{"rank": i + 1, "workId": w, "reason": "r", "matchedClues": []} for i, w in enumerate(rec)]
    return (f'event: token\ndata: {{"event":"token","text":"골랐어요"}}\n\n'
            f'event: works\ndata: {json.dumps({"event": "works", "recommendedWorks": works, "candidateWorkIds": [5, 7, 9]})}\n\n'
            f'event: done\ndata: {{"event":"done","status":"{status}","usage":[],"elapsedMs":10}}\n\n')


def chain_case(**expect) -> SearchCase:
    return SearchCase.model_validate({"questionId": "f1", "question": "다른 거", "policy": POLICY,
                                      "priorQuestions": ["회귀물 추천해 줘"], "expect": expect})


def test_prior_questions_become_context_and_shown_works_are_excluded():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(200, text=sse([5, 7] if len(bodies) == 1 else [5, 9]))

    run = run_one(mock_client(handler), TARGETS["spring"], 0, chain_case())
    assert [b["question"] for b in bodies] == ["회귀물 추천해 줘", "다른 거"]
    ctx = bodies[1]["context"]
    assert ctx["shownWorkIds"] == [5, 7]
    assert ctx["turns"][-1] == {"role": "assistant", "text": "골랐어요", "workIds": [5, 7]}
    assert run.prior_work_ids == [5, 7] and run.recommended_work_ids == [5, 9]
    assert EXCLUDED in check_case(from_search(chain_case()), run, None)
    assert EXCLUDED not in check_case(from_search(chain_case(excludeShown=False)), run, None)


def test_failed_prior_turn_fails_the_case():
    def handler(request):
        return httpx.Response(200, text='event: error\ndata: {"event":"error","code":"TIMEOUT","message":"m","usage":[]}\n\n')

    run = run_one(mock_client(handler), TARGETS["spring"], 0, chain_case())
    assert run.error_code == ErrorCode.TIMEOUT and run.status is None


TITLED = {1: WorkMeta(works_type="WEBTOON", genre="ROFAN", platforms=frozenset({"KAKAO_PAGE"}), title="은발 꼬마 키우기",
                      authors=("가나다",), platform_labels=("카카오페이지",)),
          2: WorkMeta(works_type="WEBTOON", genre="ROFAN", title="검은 망토 (외전)")}


def test_well_formed_answer_passes_format_checks():
    text = ("회귀와 복수가 함께 나오는 작품을 찾았어요. 은발 꼬마 키우기는 다시 태어나 가문을 되찾는 이야기예요. "
            "검은 망토는 배신당한 기사가 돌아오는 이야기예요. 더 가벼운 분위기를 원하면 알려 주세요.")
    assert check_case(from_search(search_case()), ok_run(text=text), TITLED) == []


def test_format_checks_each():
    e = from_search(search_case())
    assert TONE in check_case(e, ok_run(text="은발 꼬마 키우기, 검은 망토를 찾았습니다."), TITLED)
    assert TONE in check_case(e, ok_run(text="은발 꼬마 키우기랑 검은 망토 찾았어요 😀"), TITLED)
    assert WORK_COUNT in check_case(e, ok_run(text="은발 꼬마 키우기를 찾았어요."), TITLED)
    assert CARD_INFO in check_case(e, ok_run(text="카카오페이지의 은발 꼬마 키우기, 검은 망토를 찾았어요."), TITLED)
    # 플랫폼을 조건으로 말했으면 플랫폼 이름은 말해도 된다
    asked = from_search(search_case(platforms=["KAKAO_PAGE"]))
    assert CARD_INFO not in check_case(asked, ok_run(rec=(1,), text="카카오페이지에서 볼 수 있는 은발 꼬마 키우기예요."), TITLED)
    assert CARD_INFO in check_case(e, ok_run(text="가나다 작가의 은발 꼬마 키우기와 검은 망토예요."), TITLED)
    long = "은발 꼬마 키우기와 검은 망토를 찾았어요. " + "좋아요. " * 6
    assert LENGTH in check_case(e, ok_run(text=long), TITLED)


def test_fixed_text_and_one_question_and_answer_text_reason():
    off = from_search(search_case(statuses=["OFF_TOPIC"], maxWorks=0))
    run = ok_run(rec=(), status=ResultStatus.OFF_TOPIC, text="오늘은 맑아요.")
    failed = check_case(off, run, None)
    assert failed == [FIXED_TEXT] and failure_reason(failed, off, run) == REASON_ANSWER_TEXT
    from serving.chat.fixed_text import OFF_TOPIC_TEXT
    assert check_case(off, ok_run(rec=(), status=ResultStatus.OFF_TOPIC, text=OFF_TOPIC_TEXT), None) == []
    none = from_search(search_case(statuses=["NO_RESULT"], maxWorks=0))
    two = ok_run(rec=(), status=ResultStatus.NO_RESULT, text="못 찾았어요. 장르가 뭐예요? 분위기는요?")
    assert ONE_QUESTION in check_case(none, two, None)


def test_tester_login_adds_token_and_relogins_once_on_401(monkeypatch):
    logins = []

    def fake_post(url, json, timeout):
        logins.append((url, json))
        return httpx.Response(200, json={"result": {"accessToken": f"t{len(logins)}"}},
                              request=httpx.Request("POST", url))

    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(401 if request.headers["Authorization"] == "Bearer t1" else 200)

    monkeypatch.setattr(run_cli.httpx, "post", fake_post)
    auth = run_cli.TesterLogin("http://test/", "pending", timeout=1.0)
    with httpx.Client(base_url="http://test", auth=auth, transport=httpx.MockTransport(handler)) as client:
        assert client.get("/x").status_code == 200
        assert client.get("/y").status_code == 200

    assert seen == ["Bearer t1", "Bearer t2", "Bearer t2"]  # 만료 → 한 번 다시 로그인, 다음 요청은 새 토큰
    assert logins == [("http://test/api/v1/auth/tester/login", {"pendingId": "pending"})] * 2


def test_run_cli_needs_pending_id_or_jwt(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("STORIX_TESTER_JWT", raising=False)
    monkeypatch.delenv("STORIX_TESTER_PENDING_ID", raising=False)
    cases = tmp_path / "search.jsonl"
    cases.write_text(search_case("a").model_dump_json(by_alias=True) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        run_cli.main(["--cases", str(cases), "--base-url", "http://test", "--out", str(tmp_path / "o.jsonl")])
    assert "STORIX_TESTER_PENDING_ID" in capsys.readouterr().err
