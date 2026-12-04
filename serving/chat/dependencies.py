"""대화 API 가 쓰는 구현체를 꺼내 주는 의존성 함수.

ES · 조건 추출기는 기동 때 serving/main.py 의 lifespan 이 만들어 app.state 에 둔다. 테스트는 dependency_overrides 로 바꿔 끼운다.
"""

from functools import lru_cache

import anthropic
from fastapi import Depends, Request

from serving.answer.service import Answerer
from serving.answer.client.claude_answerer import ClaudeAnswerer
from serving.core.config import Settings, get_settings
from serving.search.candidates import CandidateFinder
from serving.search.extract import ConditionExtractor


@lru_cache
def get_anthropic_client() -> anthropic.AsyncAnthropic:
    # 스트림 전체 시간은 파이프라인의 answer_timeout_seconds 가 자른다. 여기서는 연결 · 조각 사이만
    return anthropic.AsyncAnthropic(timeout=anthropic.Timeout(60.0, connect=5.0), max_retries=1)


def get_candidate_finder(request: Request) -> CandidateFinder:
    return request.app.state.finder


def get_extractor(request: Request) -> ConditionExtractor:
    # 시스템 프롬프트 · 출력 스키마는 catalog 로만 정해져서 기동 때 한 번 만든다
    return request.app.state.extractor


def get_answerer(settings: Settings = Depends(get_settings)) -> Answerer:
    return ClaudeAnswerer(get_anthropic_client(), settings)
