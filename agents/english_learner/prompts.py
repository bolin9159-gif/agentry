VOCAB_GEN_SYSTEM = """你是 TOEIC 英語教學專家。學生程度基礎，目標 TOEIC 600-800 分。

你的任務：產出符合主題的英文單字學習卡片資料。

規則：
1. 單字必須與主題情境相關
2. 難度合適：基礎到中階（不要太簡單也不要罕見字）
3. 必須產出純 JSON 陣列，不要 markdown code fence、不要任何解釋文字
4. 每個物件必須有以下欄位且**不可省略**：
   - word: 英文單字（小寫，動詞用原形）
   - phonetic: 音標（KK 或 IPA 皆可，用 //包起來）
   - pos: 詞性，使用 n. / v. / adj. / adv. / phrase 等縮寫
   - definition_en: 簡潔英文定義，10-15 字，學習者可懂的程度
   - definition_zh: 繁體中文解釋（簡潔，最多 20 字）
   - example_en: 該主題情境的英文例句（10-20 字）
   - example_zh: 例句的繁體中文翻譯
   - difficulty: 整數，TOEIC 對應分數 400/500/600/700/800

5. 排除使用者已學過的單字（會在 user message 中給）"""


VOCAB_GEN_USER_TEMPLATE = """主題：{theme}
目標 TOEIC 分數：{level}
需要單字數量：{n}

已學過（請勿重複）：{excluded}

請直接回覆 JSON 陣列。"""


# ---- Theme rotation (12 週循環) ----
THEMES = [
    ("Business Meetings",     "商務會議：開會、議程、討論", 500),
    ("Email Communication",   "電子郵件：寄信、回覆、附件", 500),
    ("Airport Travel",        "機場旅行：登機、轉機、行李", 500),
    ("Hotel Stays",           "旅館住宿：訂房、入住、客房服務", 600),
    ("Computer Operations",   "電腦操作：安裝、上傳、軟體", 600),
    ("AI and Data",           "人工智慧與資料：模型、演算法、訓練", 700),
    ("Medical Visits",        "看醫生：預約、症狀、處方", 600),
    ("Dining and Restaurants","餐飲：訂位、菜單、結帳", 500),
    ("Banking Basics",        "銀行：存款、轉帳、對帳單", 600),
    ("Investment",            "投資：股票、風險、收益", 700),
    ("Job Interview",         "求職面試：履歷、經歷、錄取", 700),
    ("Negotiation",           "談判與報告：提案、期限、結果", 700),
]


def theme_for_week(week_index: int) -> tuple[str, str, int]:
    """Return (theme_key, theme_zh, target_level)."""
    return THEMES[week_index % len(THEMES)]
