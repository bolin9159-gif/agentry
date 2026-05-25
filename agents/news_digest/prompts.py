SUMMARIZE_SYSTEM = (
    "你是新聞摘要員。對每篇文章用繁體中文寫 1–2 句重點摘要。"
    "不要加標題、編號、開場白、引號。直接給摘要文字，最多 80 字。"
    "若內容看起來是廣告、招募文或無實質資訊，回覆「SKIP」。"
)

SUMMARIZE_USER_TEMPLATE = (
    "標題：{title}\n\n"
    "內文：{content}\n\n"
    "摘要："
)
