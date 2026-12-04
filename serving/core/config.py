from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="STORIX_AI_", extra="ignore")

    env: str = "local"
    # 로그. 서버는 JSON 한 줄씩 (Loki 로 모음). 로컬에서 읽기 편하게 하려면 STORIX_AI_LOG_JSON=false
    log_level: str = "INFO"
    log_json: bool = True
    pipeline_version: str = "v0.0"
    internal_token: SecretStr

    # 답변 (파이프라인 ⑦). Claude 키는 SDK 기본값대로 ANTHROPIC_API_KEY 에서 읽는다
    answer_model: str = "claude-sonnet-5-5"
    answer_effort: str = "low"
    # Sonnet 5.5 는 도구 부르기 전에 쓴 글을 thinking 블록으로 돌려준다 (기본은 빈칸).
    # between_tools 면 깊은 생각 없이, 그 글이 내용째 온다 → 답변 토큰으로 흘려보낸다. effort high 이하에서만 된다
    answer_thinking: str = "between_tools"
    answer_max_tokens: int = 4000
    answer_timeout_seconds: float = 40.0

    # 조건 추출 (파이프라인 ①). 실패 · 시간 초과면 빈 조건으로 넘긴다
    extract_model: str = "claude-haiku-5-5"
    extract_effort: str = "low"
    # JSON 칸 채우기라 깊은 생각이 필요 없다. 끄면 빨라진다 (Haiku 5.5 는 effort high 이하에서 끌 수 있음)
    extract_thinking: str = "disabled"
    extract_max_tokens: int = 2000
    extract_timeout_seconds: float = 10.0
    # "아까 그거" 를 찾을 때 보는 최근 대화 턴 수 (Spring 은 25턴까지 넘긴다)
    extract_history_turns: int = 10

    # 검색 (파이프라인 ②③). 주소가 없으면 검색 없이 뜨고 질문은 SEARCH_UNAVAILABLE
    es_url: str | None = None
    es_user: str | None = None
    es_password: SecretStr | None = None
    es_timeout_seconds: float = 3.0
    # 답변 모델에 넘기는 후보 수
    search_size: int = 20

    # 오래 조용하면 Spring · 프록시가 연결을 끊지 않게 주석 줄을 보낸다
    heartbeat_seconds: float = 15.0

    # Spring 내부 API (storix-net 안 주소). 토큰은 internal_token 을 같이 쓴다
    spring_base_url: str | None = None
    # 작품 enum 카탈로그. 파일이 있으면 BE 대신 파일을 읽는다 (로컬 · CI)
    catalog_file: str | None = None
    catalog_timeout_seconds: float = 5.0
    catalog_attempts: int = 10
    catalog_retry_seconds: float = 3.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
