"""증분 색인 도메인 예외."""


class IndexUnavailable(Exception):
    """ES 에 연결되지 않아 색인을 할 수 없을 때. 503 SEARCH_UNAVAILABLE 로 끝나고 Spring 이 다시 보낸다."""
