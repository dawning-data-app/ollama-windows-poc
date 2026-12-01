"""Fixed business questions for the Viya Job."""

from dataclasses import dataclass


@dataclass(frozen=True)
class QuestionPrompt:
    question_id: str
    text: str


QUESTION_PROMPTS: tuple[QuestionPrompt, ...] = (
    QuestionPrompt(
        "Q1",
        "限定 2026 年 1 月，查詢 2026Energy演唱會 的廠商、活動類型與租用起訖日。",
    ),
    QuestionPrompt(
        "Q2",
        "限定 2026 年 7–8 月，查詢 2026台北羽球公開賽 的廠商，列出各段租期、各段天數和合計天數。",
    ),
    QuestionPrompt(
        "Q3",
        "按 1–10 月各月檔的原始資料列逐列計數，列出各類型筆數、總筆數和筆數最多的月份。",
    ),
    QuestionPrompt(
        "Q4",
        "找出 8 月至少有兩筆租用紀錄涵蓋的日期，列出各日的筆數與活動名稱。",
    ),
    QuestionPrompt(
        "Q5",
        "找出 7 月未被任何租用紀錄涵蓋的日期區間及總天數，說明能否確認可租。",
    ),
    QuestionPrompt(
        "Q6",
        "先確認資料涵蓋期間，再回答 2026/11/14–11/15 是否有租用紀錄、是否可租。",
    ),
)
