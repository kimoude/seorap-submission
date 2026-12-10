from datetime import date, timedelta
import re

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
    review_date = (date.today() + timedelta(days=1 if task == "quiz" else 3 if task == "assignment" else 2)).isoformat()
    if task == "quiz":
        return dict(kind="review", text="만든 문제를 내일 풀어보며 복습해 보세요.",
                    date=review_date, state="suggested")
    texts = [" ".join((source["title"], source.get("text", ""))) for source in sources]
    if not texts:
        texts = [" ".join((item.get("title", ""), item.get("summary", ""),
                          item.get("category", ""), *item.get("tags", [])))]
    normalized = [" ".join(value.lower().split()) for value in texts]
    for aliases, next_topic, next_text, summary_topic, summary_text in TOPICS:
        if task != "assignment" and all(any(alias in value for alias in aliases) for value in normalized):
            query, message = (summary_topic, summary_text) if task == "key_points" else (next_topic, next_text)
            return dict(kind="topic", text=message, query=query, date=review_date, state="suggested")

    titles = [source["title"] for source in sources] or [item.get("title", "")]
    topic = re.sub(r"\.(txt|md|pdf|docx?|pptx?|xlsx?|hwpx?|csv)$", "", titles[0], flags=re.I).strip()
    topic = re.sub(r"^\d+\s*주차\s*[-·:]?\s*", "", topic).strip()
    tags = [tag for tag in item.get("tags", []) if len(tag.strip()) >= 2]
    if topic.lower() in ("", "자료", "강의", "요약", "제목 없는 메모"):
        topic = next(iter(tags), "")
    if not topic:
        return None
    topic = topic[:70]
    if task == "key_points":
        message = f"‘{topic}’의 요약을 덮고 핵심 개념을 설명해 보세요. 설명이 막힌 개념은 원문에서 예제를 찾아 정리하세요."
    elif task == "assignment":
        message = f"‘{topic}’ 과제 답안에서 근거가 약한 주장을 골라 원문과 비교하고, 적용 사례 하나를 더 찾아보세요."
    else:
        message = f"‘{topic}’에서 핵심 개념을 하나 고르고, 그 개념을 실제로 적용하는 예제를 찾아 비교해 보세요."
    return dict(kind="topic", text=message, query=topic, date=review_date, state="suggested")
