import logging
import os
import re
import signal
import sys
from collections import defaultdict
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

import prompts
import storage
import usage_tracker
from llm_client import LLMClient
from sources import Item, fetch_arxiv, fetch_category
from telegram_sender import TelegramSender

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("main")

CATEGORY_LABEL = {
    "tech":  "🔧 科技",
    "world": "🌍 世界",
    "arxiv": "📚 學術",
}


def _norm_title(t: str) -> set[str]:
    t = t.lower()
    t = re.sub(r"[^\w\s一-鿿]", " ", t)
    return {w for w in t.split() if len(w) > 2}


def _title_similar(a: str, b: str, threshold: float) -> bool:
    sa, sb = _norm_title(a), _norm_title(b)
    if not sa or not sb:
        return False
    return len(sa & sb) / len(sa | sb) >= threshold


def dedup_by_title(items: list[Item], threshold: float) -> list[Item]:
    kept: list[Item] = []
    dropped = 0
    for it in items:
        if any(_title_similar(it.title, k.title, threshold) for k in kept):
            dropped += 1
            continue
        kept.append(it)
    if dropped:
        log.info("Title dedup removed %d items", dropped)
    return kept


def select_diverse_top(items: list[Item], n: int) -> list[Item]:
    """Round-robin pick across sources to keep diversity."""
    pool: dict[str, list[Item]] = defaultdict(list)
    order: list[str] = []
    for it in items:
        if it.source not in pool:
            order.append(it.source)
        pool[it.source].append(it)
    result: list[Item] = []
    while len(result) < n:
        progressed = False
        for src in order:
            if pool[src] and len(result) < n:
                result.append(pool[src].pop(0))
                progressed = True
        if not progressed:
            break
    return result


def run_digest():
    tech_feeds  = [u for u in os.environ.get("TECH_RSS_FEEDS", "").split(",") if u.strip()]
    world_feeds = [u for u in os.environ.get("WORLD_RSS_FEEDS", "").split(",") if u.strip()]
    max_tech    = int(os.environ.get("DIGEST_MAX_TECH", "3"))
    max_world   = int(os.environ.get("DIGEST_MAX_WORLD", "3"))
    include_arxiv = os.environ.get("DIGEST_INCLUDE_ARXIV", "false").lower() == "true"
    threshold   = float(os.environ.get("DIGEST_DEDUP_THRESHOLD", "0.6"))

    per_source_pool = 5  # over-fetch then trim
    tech_items  = fetch_category(tech_feeds, "tech", per_source_pool)
    world_items = fetch_category(world_feeds, "world", per_source_pool)
    arxiv_items: list[Item] = []
    if include_arxiv:
        for q in [q for q in os.environ.get("ARXIV_QUERIES", "").split(",") if q.strip()]:
            arxiv_items.extend(fetch_arxiv(q, 3))

    log.info("Fetched: tech=%d, world=%d, arxiv=%d",
             len(tech_items), len(world_items), len(arxiv_items))

    # Cross-category title dedup (rare but possible: same story in tech + world)
    all_items = dedup_by_title(tech_items + world_items + arxiv_items, threshold)

    # Split back by category, take top N each with source diversity
    by_cat: dict[str, list[Item]] = defaultdict(list)
    for it in all_items:
        by_cat[it.category].append(it)

    selected: list[Item] = []
    selected.extend(select_diverse_top(by_cat["tech"],  max_tech))
    selected.extend(select_diverse_top(by_cat["world"], max_world))
    if include_arxiv:
        selected.extend(by_cat["arxiv"][:max_tech])

    log.info("Selected for digest: %d items", len(selected))

    new_items = [i for i in selected if not storage.is_sent(i.item_id)]
    skipped = len(selected) - len(new_items)
    log.info("%d new, %d already sent (skipped)", len(new_items), skipped)

    if not new_items:
        TelegramSender().send(
            f"📭 {datetime.now():%Y-%m-%d %H:%M} 摘要：沒有新內容（{skipped} 條已推過）"
        )
        return

    llm = LLMClient()
    summaries: list[tuple[Item, str]] = []
    for it in new_items:
        try:
            user_msg = prompts.SUMMARIZE_USER_TEMPLATE.format(
                title=it.title, content=it.summary or "(無內文)"
            )
            s = llm.chat(prompts.SUMMARIZE_SYSTEM, user_msg, max_tokens=150)
        except Exception as e:
            log.warning("LLM failed for %s: %s", it.title[:50], e)
            s = "(摘要失敗)"
        if s.strip().upper().startswith("SKIP"):
            log.info("LLM marked SKIP: %s", it.title[:50])
            storage.mark_sent(it.item_id, it.source, it.title, it.url)
            continue
        summaries.append((it, s))

    if not summaries:
        TelegramSender().send(
            f"🗑 {datetime.now():%Y-%m-%d %H:%M} 摘要：所有新內容都被判定為無實質資訊"
        )
        return

    TelegramSender().send(_format_digest(summaries))
    for it, _ in summaries:
        storage.mark_sent(it.item_id, it.source, it.title, it.url)
    log.info("Sent %d summaries, marked as delivered", len(summaries))


def _format_digest(summaries: list[tuple[Item, str]]) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    by_cat: dict[str, list[tuple[Item, str]]] = defaultdict(list)
    for it, s in summaries:
        by_cat[it.category].append((it, s))

    lines = [f"📰 每日摘要 {today}", f"共 {len(summaries)} 則", ""]
    for cat in ("tech", "world", "arxiv"):
        group = by_cat.get(cat, [])
        if not group:
            continue
        lines.append(f"━━━ {CATEGORY_LABEL.get(cat, cat)} ━━━")
        for idx, (it, s) in enumerate(group, 1):
            lines.append(f"{idx}. {it.title}")
            lines.append(f"   {s}")
            lines.append(f"   來源：{it.source}")
            lines.append(f"   🔗 {it.url}")
            lines.append("")
    return "\n".join(lines).rstrip()


def daily_usage_report():
    """Send NVIDIA API usage summary to Telegram (called by scheduler)."""
    try:
        detailed = os.environ.get("USAGE_REPORT_DETAILED", "true").lower() == "true"
        days     = int(os.environ.get("USAGE_REPORT_DAYS", "7"))
        data = usage_tracker.stats(days=days)
        msg  = usage_tracker.format_summary(data, detailed=detailed)
        TelegramSender().send(msg)
        log.info("Daily usage report sent (%d days, detailed=%s)", days, detailed)
    except Exception as e:
        log.exception("Daily usage report failed: %s", e)


def _install_signal_handlers(scheduler: BlockingScheduler):
    def shutdown(signum, _frame):
        log.info("Received signal %s, shutting down...", signum)
        scheduler.shutdown(wait=False)
        sys.exit(0)
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)


def main():
    load_dotenv()
    storage.init_db()
    usage_tracker.init()
    log.info("DB initialised. Previously sent: %d items", storage.count_sent())

    if os.environ.get("DIGEST_RUN_ON_START", "false").lower() == "true":
        log.info("Running once on startup...")
        try:
            run_digest()
        except Exception as e:
            log.exception("Initial digest run failed: %s", e)

    cron_expr  = os.environ.get("DIGEST_SCHEDULE_CRON", "0 7 * * *")
    usage_cron = os.environ.get("USAGE_REPORT_CRON", "5 7 * * *")  # 5 min after digest
    tz = os.environ.get("TZ", "UTC")
    log.info("Scheduling daily digest: cron='%s' tz=%s", cron_expr, tz)
    log.info("Scheduling daily usage report: cron='%s' tz=%s", usage_cron, tz)

    scheduler = BlockingScheduler(timezone=tz)
    scheduler.add_job(
        run_digest,
        CronTrigger.from_crontab(cron_expr, timezone=tz),
        id="daily_digest", max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        daily_usage_report,
        CronTrigger.from_crontab(usage_cron, timezone=tz),
        id="daily_usage_report", max_instances=1, coalesce=True,
    )
    _install_signal_handlers(scheduler)
    scheduler.start()


if __name__ == "__main__":
    main()
