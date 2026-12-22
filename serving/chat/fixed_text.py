"""Claude 를 부르지 않고 서버가 그대로 내보내는 고정 문구 (AI-09b).

- 앱 화면에 그대로 보이는 글이라 바꾸면 기획 · 디자인과 맞춘다
- 평가 세트의 범위 밖 · 결과 없음 질문이 이 문구를 기준으로 채점한다
- 원본은 기획 문서 AI 작품 검색 도입 > 02 상황별 응답 문구
- 오류 문구는 여기 없다. Spring 이 오류 코드를 받아 앱 문구로 바꾼다
"""

# 검색 후보가 0개 (NO_RESULT, 기획 02 2-4). 사용자가 말한 조건이 여럿이면 하나를 고르게, 하나뿐이면 다른 특징을 묻는다
NO_RESULT_TEXT = "말씀하신 조건에 맞는 작품을 찾지 못했어요."
NO_RESULT_PICK_ONE = "{clues} 중 꼭 포함하고 싶은 조건 하나를 골라 주실래요?"
NO_RESULT_ASK_MORE = "다른 특징이 기억나면 알려 주세요."


def no_result_text(clues: tuple[str, ...]) -> str:
    """clues 는 사용자가 말한 조건(소재 · 분위기 키워드)을 말한 순서대로."""
    follow = NO_RESULT_PICK_ONE.format(clues=", ".join(clues)) if len(clues) >= 2 else NO_RESULT_ASK_MORE
    return f"{NO_RESULT_TEXT} {follow}"


# 작품 찾기와 상관없는 질문 · 프롬프트 조작 (OFF_TOPIC, 기획 02 2-1 고정 문구). ① 조건 추출이 판단하면 답변 모델을 부르지 않는다
OFF_TOPIC_TEXT = "저는 스토릭스에서 웹툰과 웹소설을 찾는 일을 도와드려요. 찾고 싶은 작품을 알려 주세요."

# 질문에서 19금을 직접 달라고 했는데 성인 인증 전 (기획 02 2-3 고정 문구). 검색 · 추천 없이 이것만
ADULT_REQUIRED_TEXT = "성인 인증이 필요한 질문이에요. 프로필 설정 탭에서 성인 인증을 먼저 해 주세요."

# 성인 인증은 했지만 19금 작품 추천을 꺼 둔 채 19금을 직접 요청 (기획 02 확인 필요 사항의 제안 문구)
ADULT_SETTING_OFF_TEXT = "19금 작품 추천이 꺼져 있어요. 대화창 설정에서 켜면 추천받을 수 있어요."

# 제목으로 찾는 작품이 작품 DB 에 없음 (WORK_NOT_FOUND). 앱의 작품 추가 요청으로 이어진다
WORK_NOT_FOUND_TEXT = "말씀하신 작품을 STORIX 에서 찾지 못했어요. 작품 추가를 요청해 주시면 확인해 볼게요."
