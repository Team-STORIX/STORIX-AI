# 임베딩 모델 비교 (AI-03a)

> 상위: [eval](../README.md) · 설계: [색인과 임베딩](../../docs/architecture/indexing.md)

같은 작품 · 같은 질문으로 후보 모델마다 검색 품질 · 메모리 · 속도를 재서 ES 에 넣을 임베딩 모델을 고른다.
벡터 검색만 비교한다. BM25 · 필터 · 재순위는 넣지 않는다.

## 후보

ES kNN 1단계에 넣을 단일 벡터 모델 중 상업적 사용이 되는 라이선스만. 점수는 MTEB(kor, v2) 검색 평균 nDCG@10 (KURE-v2 모델 카드의 저자 비교표)

| 키 | 모델 | 크기 · 차원 | 라이선스 | 고른 이유 |
| --- | --- | --- | --- | --- |
| `bge-m3` | BAAI/bge-m3 | 568M · 1024 | MIT | 기준선. 문서의 기존 후보. 0.7509 |
| `kure-v1` | nlpai-lab/KURE-v1 | 568M · 1024 | MIT | bge-m3 한국어 검색 미세조정. 0.7616 |
| `arctic-ko` | dragonkue/snowflake-arctic-embed-l-v2.0-ko | 568M · 1024 | Apache-2.0 | 1B 미만 단일 벡터 중 최고. 0.7653 |
| `qwen3-0.6b` | Qwen/Qwen3-Embedding-0.6B | 596M · 1024 | Apache-2.0 | 다른 계열(디코더) 최신 다국어. 차원을 줄여 써도 됨 |
| `e5-small` | intfloat/multilingual-e5-small | 118M · 384 | MIT | 가장 가벼운 기준. 서버 메모리 하한 |

`--models` 로 더 볼 수 있는 것: `e5-base`(278M · 768), `bge-m3-ko`(568M · 1024)

뺀 것

- KURE-v2 (154M, MTEB(kor) 0.8160): 토큰마다 벡터를 만드는 late-interaction(ColBERT) 모델이라 ES kNN 1단계에 바로 못 넣는다. 후보 20개 재순위(AI-12) 후보로 둔다
- jina-embeddings-v3: 비상업 라이선스(CC BY-NC)
- 4B · 8B 모델: 서버 메모리(4GB)에 못 올린다
- 유료 API(Voyage · OpenAI · Cohere 등): 질문마다 비용이 들고 작품 데이터를 밖으로 보낸다. 로컬 모델로 부족할 때 다시 본다

568M 모델은 fp32 로 메모리 2GB 이상이라 서버에서는 양자화 · ONNX 가 필요하다 (AI-03b). 여기서는 품질을 먼저 비교한다.

## 채점 방식

1. **작품 찾기 질문 (자동 채점)**: 작품을 하나 고르고, 제목은 기억 안 나는 독자가 칠 질문을 Claude 가 설명을 보고 거꾸로 쓴다. 정답이 그 작품 하나라 사람이 정답을 채우지 않아도 된다. 작품마다 `정상` · `대충`(띄어쓰기 · 구어체 · 오타) 두 개
   - 정답 작품이 몇 번째에 나오는지: hit@1 · 5 · 10 · 20, MRR@10. hit@20 은 파이프라인이 Claude 에 넘기는 후보 20개 안에 들었는지
   - 질문이 30개보다 적으면 리포트에 경고. 기본값은 작품 150개 × 2 = 300개
   - 95% 구간(질문을 다시 뽑아 구한 범위)과 1위 모델과의 같은 질문 비교를 같이 낸다. 구간이 겹치고 비교 비율이 0.95 미만이면 차이가 우연일 수 있다
2. **눈 비교 (사람)**: 평가 질문 중 작품을 추천해야 하는 질문의 모델별 상위 5개 제목을 `draft_top5.csv` 로 나란히 본다. `results.json` 의 `draft_top10_ids` 는 모델마다 상위 10개 작품 ID 라, 여러 모델 결과를 모아 정답 판정 후보로 쓸 수 있다
3. **비용**: 모델 파일 크기 · 불러온 뒤 메모리 · 질문 하나 임베딩 시간(p50 · p95) · 작품 임베딩 속도

한계: 질문이 작품 설명을 보고 만들어져서 설명과 단어가 겹치는 쪽에 유리하다. 장르 · 분위기처럼 넓은 질문은 1번으로 못 재서 2번으로 본다.

## 실행

```bash
uv sync --group embedding        # torch CPU 빌드 · sentence-transformers. 서빙 이미지에는 안 들어감
```

모델은 Hugging Face 캐시(`HF_HOME`)에 받는다. 다섯 개 합쳐 약 8GB 라 C 드라이브가 부족하면 `HF_HOME` 을 다른 드라이브로 둔다.

1. 작품 덤프를 받는다: works-fetch 스킬 (`hub/scripts/works-fetch.sh`). `~/storix-data/works/prod/<팩>/works.jsonl` 에 풀린다
2. 작품 찾기 질문 만들기. `ANTHROPIC_API_KEY` 필요

   ```bash
   uv run --group embedding python -m eval.embedding.make_queries \
       --works ~/storix-data/works/prod/<팩>/works.jsonl --out eval/datasets/embedding/queries.jsonl --n 150
   ```

3. 비교. 처음에는 `--corpus-size 3000` 처럼 작품 수를 줄여서 시간을 본 뒤 전체로 돌린다

   ```bash
   uv run --group embedding python -m eval.embedding.compare \
       --works ~/storix-data/works/prod/<팩>/works.jsonl \
       --queries eval/datasets/embedding/queries.jsonl \
       --draft eval/datasets/embedding/draft_questions.jsonl
   ```

   - `--models kure-v1,e5-small` 처럼 일부만 볼 수 있다
   - 작품 벡터는 `data/embeddings/` 에 저장해서 같은 모델 · 같은 작품이면 다시 계산하지 않는다
   - `--threads 2` 로 서버 코어 수에 맞춰 질문 임베딩 시간을 볼 수 있다

결과: `eval/results/embedding/<시각>-<embed_text>/report.md` · `results.json` · `draft_top5.csv`

## 커밋하지 않는 것

작품 덤프(레포 밖 `~/storix-data`), 작품 벡터(`data/`), 질문(`eval/datasets/`), 결과(`eval/results/`), 벡터(`*.npy`) 는 모두 .gitignore 대상이다. PR 에는 리포트의 숫자 표만 옮긴다.

## embed_text 조합 (AI-04b)

모델 비교는 v0 로 하고, 같은 모델에서 `--embed-text` 로 조합만 바꿔 AI-04b 규칙을 고른다. 조합은 `works.py` 의 `EMBED_TEXTS`

| 값 | 작품 글 |
| --- | --- |
| `v0` (기본) | 장르 · 작품 유형 · 해시태그 · 설명. 제목 없음 (제목 검색은 BM25 몫) |
| `desc` | 설명만 |
| `tags_desc` | 해시태그 + 설명 |
| `title_v0` | 제목 + v0 |

작품 찾기 질문은 제목을 쓰지 않으므로 `title_v0` 가 나아지는지는 눈 비교 질문으로 같이 본다. 결과 폴더 이름 끝에 조합이 붙는다.
