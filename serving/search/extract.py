"""① 조건 추출 단계. 추출기(ConditionExtractor)를 불러 state.conditions 를 채운다.

프롬프트는 search/prompt.py, Claude(Haiku) 구현은 search/client/claude_extractor.py.
추출이 실패하면 빈 조건으로 넘기고 검색은 질문 원문으로 돈다.
19금은 빈 조건이면 Spring 이 넘긴 챗봇 설정을 쓰므로 정책이 풀리지 않는다.
"""

from serving.search.models import SearchState
from serving.search.ports import ConditionExtractor


async def extract(state: SearchState, extractor: ConditionExtractor) -> SearchState:
    result = await extractor.extract(state.request.question, state.request.context)
    state.conditions = result.conditions
    state.usage.extend(result.usage)
    return state
