"""답변(⑦) 프롬프트. 글은 prompts/ 에 두고 여기서는 읽어서 조립만 한다 (AI-09a).

- prompts/system.md: 역할 · 규칙. 고정이라 프롬프트 캐시가 걸린다. 날짜 · 요청별 값은 넣지 않는다
- prompts/user_turn.jinja: 질문마다 바뀌는 후보 · 검색 조건 · 대화 맥락 · 정책
"""

from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from schemas.search import ChatContext, SearchPolicy
from schemas.tools import RecommendWorksInput
from serving.search.service.state import Candidate

PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
RECOMMEND_TOOL_NAME = "recommend_works"


def _read(name: str) -> str:
    # 텍스트 모드로 읽어서 Windows 체크아웃(CRLF)이어도 줄바꿈이 \n 으로 같다. 바이트가 바뀌면 캐시가 깨진다
    with open(PROMPTS_DIR / name, encoding="utf-8") as f:
        return f.read()


SYSTEM_PROMPT = _read("system.md")


@cache
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(PROMPTS_DIR),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=False,
        autoescape=False,  # 모델에 보내는 글이라 HTML 이스케이프하지 않는다
    )


def recommend_tool() -> dict:
    return {
        "name": RECOMMEND_TOOL_NAME,
        "description": "후보 목록에서 고른 추천 작품을 순위대로 넘긴다. 맞는 작품이 없으면 빈 배열",
        # 스트리밍이라 입력 조각을 바로 받는다. 서버 검증이 꺼지므로 받은 쪽에서 다시 검증한다
        "eager_input_streaming": True,
        "input_schema": RecommendWorksInput.model_json_schema(by_alias=True),
    }


def conditions_line(context: ChatContext) -> list[str]:
    """사용자가 붙인 조건 한 줄. 조건 추출 프롬프트가 쓴다 (답변은 user_turn.jinja 에 같은 줄이 있다)."""
    return ["", f"[사용자가 붙인 조건] {' / '.join(context.conditions)}"] if context.conditions else []


def user_turn(question: str, candidates: list[Candidate], context: ChatContext, policy: SearchPolicy,
              summary: str = "") -> str:
    return _env().get_template("user_turn.jinja").render(
        question=question, candidates=candidates, context=context, policy=policy, summary=summary
    )
