from datetime import date, timedelta

TOPICS = (
    (("단순 선형 회귀", "simple linear regression"), "다중 선형 회귀",
     "여러 변수가 결과에 어떤 영향을 주는지 다중 선형 회귀로 알아보세요.",
     "결정계수 잔차", "결정계수(R²)와 잔차를 정리해 회귀 모델의 결과를 해석해 보세요."),
    (("다중 선형 회귀", "multiple linear regression"), "다중공선성",
     "다중공선성이 회귀 계수에 미치는 영향을 알아보세요.",
     "회귀 진단", "회귀 진단 방법과 모델의 가정을 정리해 보세요."),
    (("가설 검정", "hypothesis testing"), "신뢰구간",
     "신뢰구간과 가설 검정의 관계를 공부해 보세요.",
     "유의수준 검정력", "유의수준과 검정력이 어떻게 달라지는지 정리해 보세요."),
)


def recommend(item, task=None, sources=()):
    if task == "quiz":
        return dict(kind="review", text="만든 문제를 내일 풀어보며 복습해 보세요.",
                    date=(date.today() + timedelta(days=1)).isoformat(), state="suggested")
    texts = [" ".join((source["title"], source.get("text", ""))) for source in sources]
    if not texts:
        texts = [" ".join((item.get("title", ""), item.get("summary", ""),
                          item.get("category", ""), *item.get("tags", [])))]
    normalized = [" ".join(value.lower().split()) for value in texts]
    for aliases, next_topic, next_text, summary_topic, summary_text in TOPICS:
        if all(any(alias in value for alias in aliases) for value in normalized):
            query, message = (summary_topic, summary_text) if task == "key_points" else (next_topic, next_text)
            return dict(kind="topic", text=message, query=query, state="suggested")
    return None
