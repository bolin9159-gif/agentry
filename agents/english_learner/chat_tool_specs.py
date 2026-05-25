TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_word",
            "description": "Look up an English word: definition (EN + ZH), phonetic, part of speech, an example sentence. Also checks if the user already has this word in their vocab DB.",
            "parameters": {
                "type": "object",
                "properties": {
                    "word": {"type": "string", "description": "the English word to look up"},
                },
                "required": ["word"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "translate",
            "description": "Translate text between English and Traditional Chinese.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text":   {"type": "string"},
                    "target": {"type": "string", "enum": ["zh", "en"], "description": "zh = translate INTO Chinese, en = INTO English"},
                },
                "required": ["text", "target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "quiz_me",
            "description": "Generate N multiple-choice questions from the user's vocab. Returns question + 4 choices + practice_id for each. THE CORRECT ANSWER IS NOT RETURNED — only stored server-side. Wait for user to pick, then call submit_answer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "num": {"type": "integer", "default": 3, "description": "number of questions, max 8"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "practice_cloze",
            "description": "Generate N fill-in-the-blank exercises. Returns BLANKED sentences with a practice_id for each. THE ANSWER AND TRANSLATION ARE NOT RETURNED — they are stored server-side. The user must guess; only call reveal_answer or practice_translation when the user explicitly asks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "num": {"type": "integer", "default": 2, "description": "number of cloze items, max 5"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_answer",
            "description": "Check the user's guess for an active practice (cloze or mcq). Returns {correct: true|false, practice_id, kind}. If user says something that's clearly their attempted answer, call this.",
            "parameters": {
                "type": "object",
                "properties": {
                    "answer":      {"type": "string", "description": "the user's guess"},
                    "practice_id": {"type": "integer", "description": "optional; if omitted, defaults to the most-recent unanswered practice"},
                },
                "required": ["answer"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reveal_answer",
            "description": "Reveal the correct answer for a practice — only call when user explicitly says 「給答案」「我放棄」「I give up」「show me the answer」 etc.",
            "parameters": {
                "type": "object",
                "properties": {
                    "practice_id": {"type": "integer", "description": "optional; defaults to most-recent"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "practice_translation",
            "description": "Return the Chinese translation of a practice sentence — only call when user explicitly asks for the translation 「翻譯」「中文意思」「中文是什麼」.",
            "parameters": {
                "type": "object",
                "properties": {
                    "practice_id": {"type": "integer", "description": "optional; defaults to most-recent"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_grammar",
            "description": "Analyse the grammar of an English sentence — point out errors, explain tense / structure / common mistakes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sentence": {"type": "string"},
                },
                "required": ["sentence"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "my_progress",
            "description": "Show the user's current learning stats: total words learned, accuracy, days completed, current week theme.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_vocab",
            "description": "Add a new word to the user's SRS vocab queue. Will be available for daily review starting today.",
            "parameters": {
                "type": "object",
                "properties": {
                    "word":          {"type": "string"},
                    "definition_zh": {"type": "string", "description": "Chinese definition (optional, will be generated if missing)"},
                    "example_en":    {"type": "string", "description": "example sentence (optional)"},
                },
                "required": ["word"],
            },
        },
    },
]
