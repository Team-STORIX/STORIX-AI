# indexing

작품 전체 색인 스크립트. 설계는 [docs/indexing.md](../docs/architecture/indexing.md). 작품 하나씩 바로 반영하는 증분 색인 API 는 서버 쪽 `serving/indexing/` (문서 모양은 같다)

| 파일 | 내용 |
| --- | --- |
| `works_ai_index.json` | `works_ai` 매핑 (필터 필드 · nori 텍스트 필드) |
| `es_index.py` | 인덱스 만들기 `works_ai_<버전>`, 별칭 `works_ai` 옮기기 |
| `full_index.py` | 전체 색인: 작품 덤프 → IndexWork(한글 enum → 이름) → ES → 건수 확인 → 별칭 교체 |

ES 테스트는 `STORIX_AI_TEST_ES_URL=http://localhost:9200 uv run pytest` (nori 플러그인 필요). 없으면 건너뛴다

전체 재색인 · 배포는 비공개 레포 STORIX-AI-Hub 가 이 코드를 고정된 커밋으로 가져다 쓴다.
