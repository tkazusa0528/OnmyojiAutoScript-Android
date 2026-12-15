# This Python file uses the following encoding: utf-8
"""
调度器推送数据的统一构造

OASX 概览的「运行中 / 队列中 / 等待中」完全依赖服务端经 WebSocket 推送的
schedule 数据。原版只在建立连接、点刷新、改 next_run 时推一次，脚本没在跑
的时候界面就一直停在旧状态（甚至会残留一个「运行中」的假任务）。

这里的口径：
- 只有脚本进程真的在跑，才把队列首个任务算作「运行中」；
- 其余 pending 全部进「队列中」；
- waiting 按 next_run 升序进「等待中」。
"""
from typing import Any

from module.logger import logger


def _item(func) -> dict:
    return {"name": func.command, "next_run": str(func.next_run)}


def build_schedule_payload(config, running: bool = False) -> dict[str, Any]:
    """
    构造一份调度器快照

    Args:
        config: module.config.config.Config 实例
        running: 脚本进程是否真的处于运行状态
    """
    try:
        config.update_scheduler()
    except Exception as e:
        # 例如一个任务都没启用时 update_scheduler 之后的 get_next 会抛，
        # 但这里只要求更新 pending/waiting，失败就退回上一次的缓存
        logger.warning(f'[{getattr(config, "config_name", "?")}] update scheduler failed: {e}')

    pending = list(getattr(config, 'pending_task', []) or [])
    waiting = list(getattr(config, 'waiting_task', []) or [])

    running_item: dict = {}
    queue = pending
    if running and pending:
        running_item = _item(pending[0])
        queue = pending[1:]

    waiting.sort(key=lambda func: func.next_run)
    return {
        "running": running_item,
        "pending": [_item(func) for func in queue],
        "waiting": [_item(func) for func in waiting],
    }
