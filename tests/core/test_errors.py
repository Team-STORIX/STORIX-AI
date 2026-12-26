import logging

from fastapi.testclient import TestClient

from serving.core.logs import bound

TOKEN = {"X-Internal-Token": "test-token"}
SECRET_QUESTION = "비밀질문-원문-1234"


def test_wrong_token_has_error_body(client):
    response = client.get("/internal/ping", headers={"X-Internal-Token": "wrong"})
    assert response.status_code == 401
    assert response.json() == {"code": "INVALID_REQUEST", "message": "인증 토큰이 맞지 않아요"}


def test_unknown_path_has_error_body(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.json()["code"] == "INVALID_REQUEST"


def test_invalid_body_returns_field_names_without_input(client, caplog):
    body = {"chatId": 1, "messageId": 2, "userId": 3, "question": SECRET_QUESTION}  # policy 빠짐
    with caplog.at_level(logging.WARNING, logger="serving.core.errors"):
        response = client.post("/internal/search/stream", json=body, headers=TOKEN)

    assert response.status_code == 422
    data = response.json()
    assert data["code"] == "INVALID_REQUEST"
    assert data["fields"] == ["body.policy"]
    assert SECRET_QUESTION not in response.text
    assert all(SECRET_QUESTION not in str(getattr(r, "fields", "")) for r in caplog.records)


def test_question_too_long_does_not_echo_text(client):
    body = {"chatId": 1, "messageId": 2, "userId": 3, "question": SECRET_QUESTION * 100,
            "policy": {"adultDefault": False, "adultVerified": False}}
    response = client.post("/internal/search/stream", json=body, headers=TOKEN)
    assert response.status_code == 422
    assert response.json()["fields"] == ["body.question"]
    assert SECRET_QUESTION not in response.text


def test_unexpected_error_is_internal_and_logged_with_trace_id(client, caplog):
    seen = {}

    def boom():
        seen.update(bound())
        raise RuntimeError("터짐")

    client.app.add_api_route("/test-boom", boom)
    raw = TestClient(client.app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="serving.core.errors"):
        response = raw.get("/test-boom", headers={"X-Trace-Id": "eval-Q1"})

    assert response.status_code == 500
    assert response.json() == {"code": "INTERNAL", "message": "서버 오류예요"}
    assert seen.get("traceId") == "eval-Q1"
    assert any(r.exc_info and "터짐" in str(r.exc_info[1]) for r in caplog.records)


def test_too_long_trace_id_is_ignored(client):
    seen = {}

    def peek():
        seen.update(bound())
        return {}

    client.app.add_api_route("/test-peek", peek)
    client.get("/test-peek", headers={"X-Trace-Id": "x" * 129})
    assert "traceId" not in seen
