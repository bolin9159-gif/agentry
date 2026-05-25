"""OpenAI-compatible tool/function schemas exposed to the LLM."""

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "list_open_mrs",
            "description": "List currently open merge requests in the default monitored GitLab project.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_mr_details",
            "description": "Fetch metadata (title, author, branches, state, description) of one merge request.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mr_iid": {"type": "integer", "description": "MR IID (the number after !)"},
                },
                "required": ["mr_iid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_mr_diff",
            "description": "Fetch the actual diff (per-file changes) of a merge request. Use this before reviewing or commenting on changes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mr_iid": {"type": "integer"},
                },
                "required": ["mr_iid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_mr_comments",
            "description": "Fetch existing non-system comments (notes) on an MR.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mr_iid": {"type": "integer"},
                },
                "required": ["mr_iid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "post_mr_comment",
            "description": (
                "Post a new comment (note) to an MR. WRITE ACTION — only call after the user has "
                "explicitly asked you to comment, approve, or leave feedback. Confirm content first if unclear."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "mr_iid": {"type": "integer"},
                    "body":   {"type": "string", "description": "Markdown comment body."},
                },
                "required": ["mr_iid", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_file_content",
            "description": "Read the raw content of a file in the repo at a given ref (branch or commit SHA, default 'main').",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "ref":       {"type": "string", "description": "branch/tag/sha", "default": "main"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_api_usage",
            "description": "Show NVIDIA Build API usage we've tracked locally for the past N days (across all agents). NVIDIA does not expose 'remaining credits'; this is our cumulative tally.",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": "integer", "default": 7}},
            },
        },
    },
]
