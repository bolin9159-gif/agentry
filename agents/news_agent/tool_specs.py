TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "list_recent_digests",
            "description": "Show how many items were sent each day in the past N days, grouped by source. Useful for 'how active was news this week'.",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": "integer", "default": 7}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_recent_news",
            "description": "Substring case-insensitive search across recently-sent news titles.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "days":    {"type": "integer", "default": 14},
                    "limit":   {"type": "integer", "default": 20},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_fresh_rss",
            "description": "Live RSS fetch (not from DB). Pass category='tech' (Hacker News, The Verge) or 'world' (BBC, Guardian). Use this to peek at current headlines BEFORE the next 07:00 digest.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category":  {"type": "string", "enum": ["tech", "world"]},
                    "max_items": {"type": "integer", "default": 6},
                },
                "required": ["category"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "re_summarize",
            "description": "Re-summarise a given title+content via LLM with optional custom style (e.g., 'one bullet only', 'aimed at non-tech reader').",
            "parameters": {
                "type": "object",
                "properties": {
                    "title":   {"type": "string"},
                    "content": {"type": "string"},
                    "style":   {"type": "string"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_sources",
            "description": "Show configured RSS feed URLs and schedule (read-only config peek).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_api_usage",
            "description": "Show NVIDIA Build API usage we've tracked locally for the past N days (across all our agents). NVIDIA does not expose 'remaining credits'; this is our cumulative tally.",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": "integer", "default": 7}},
            },
        },
    },
]
