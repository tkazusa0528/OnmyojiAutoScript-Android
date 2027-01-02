# This Python file uses the following encoding: utf-8
"""福利寮外部通知触发 Sidecar 信号模块。

使用独立于 `config/{name}.json` 的 Sidecar 文件（`config/.welfare_trigger_{name}.json`）传递
外部触发信号，避免：
1. 福利寮离线等待阶段（`welfare_wait.py`）因主配置 `mtime_ns` 变动触发 `RequestHumanTakeover`；
2. 子进程任务收尾 `_clear_running_task()` 全量写回主配置时覆盖父进程写入的触发状态。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from filelock import FileLock

from module.logger import logger

BEIJING_TZ = timezone(timedelta(hours=8))
DEFAULT_WINDOW_MINUTES = 30
DEDUP_WINDOW_SECONDS = 180
PREEMPT_CHECK_INTERVAL_SECONDS = 2.0

# 禁止被外部福利寮信号中途抢占的任务（自身、常规道馆、重启与登录恢复）
NON_PREEMPTABLE_TASKS = frozenset({'WelfareDokan', 'Dokan', 'Restart', 'GotoMain'})

_TIME_COLON_RE = re.compile(r'(?<!\d)([01]?\d|2[0-3])\s*[:：]\s*([0-5]\d)(?!\d)')
_TIME_CN_HALF_RE = re.compile(r'(?<!\d)([01]?\d|2[0-3])\s*[点時时]\s*半')
_TIME_CN_MIN_RE = re.compile(r'(?<!\d)([01]?\d|2[0-3])\s*[点時时]\s*([0-5]?\d)\s*分?')
_TIME_CN_HOUR_RE = re.compile(r'(?<!\d)([01]?\d|2[0-3])\s*[点時时](?:\s*整)?(?!\d)')

_preempt_check_cache: dict[str, tuple[float, bool]] = {}


def _config_dir() -> Path:
    return Path.cwd() / 'config'


def signal_path(script_name: str) -> Path:
    safe_name = Path(str(script_name)).name
    return _config_dir() / f'.welfare_trigger_{safe_name}.trigger'


def _lock_path(script_name: str) -> Path:
    return Path(f'{signal_path(script_name)}.lock')


def _now_local() -> datetime:
    return datetime.now().astimezone()


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_now_local().tzinfo)
    return dt


def compute_content_hash(source: str, title: str, content: str) -> str:
    raw = f'{source.strip()}|{title.strip()}|{content.strip()}'.encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:16]


def parse_announcement_target_time(
    content: str,
    now: datetime | None = None,
    lead_seconds: int = 60,
) -> tuple[datetime | None, bool]:
    """从公告正文中解析当日未来开馆时间（如 19:45、20点10分、19点半）。

    仅当解析出的时间落在未来 5 分钟至 6 小时之内时才视为预约时间并提前 `lead_seconds` 秒；
    否则返回 `(None, False)` 表示立刻触发。
    """
    text = str(content or '')
    if not text.strip():
        return None, False
    current = now if now is not None else _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)

    hour = minute = None
    for pattern, mode in (
        (_TIME_COLON_RE, 'hm'),
        (_TIME_CN_HALF_RE, 'half'),
        (_TIME_CN_MIN_RE, 'hm'),
        (_TIME_CN_HOUR_RE, 'h'),
    ):
        match = pattern.search(text)
        if not match:
            continue
        hour = int(match.group(1))
        if mode == 'hm':
            minute = int(match.group(2))
        elif mode == 'half':
            minute = 30
        else:
            minute = 0
        break

    if hour is None or minute is None:
        return None, False

    candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    delta = (candidate - current).total_seconds()
    if 300 <= delta <= 6 * 3600:
        target = candidate - timedelta(seconds=max(0, lead_seconds))
        if target < current:
            target = current
        return target, True
    return None, False


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix='.welfare_trigger_tmp_',
            suffix='.json',
            delete=False,
            mode='w',
            encoding='utf-8',
        ) as tmp:
            tmp_name = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def read_trigger(script_name: str, *, auto_clean_expired: bool = True) -> dict[str, Any] | None:
    path = signal_path(script_name)
    if not path.exists():
        return None
    try:
        with FileLock(str(_lock_path(script_name)), timeout=5):
            if not path.exists():
                return None
            data = json.loads(path.read_text(encoding='utf-8'))
    except Exception as exc:
        logger.warning(f'Failed to read welfare trigger signal for {script_name}: {exc}')
        return None

    if not isinstance(data, dict):
        if auto_clean_expired:
            clear_trigger(script_name)
        return None

    deadline = _parse_iso(data.get('deadline_at'))
    now = _now_local()
    if deadline is None or now >= deadline:
        if auto_clean_expired:
            clear_trigger(script_name)
        return None
    return data


def write_trigger(
    script_name: str,
    *,
    source: str = 'wechat',
    title: str = '',
    content: str = '',
    target_at: datetime | None = None,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
    preempt: bool = True,
    now: datetime | None = None,
) -> tuple[dict[str, Any], bool]:
    """写入 Sidecar 信号。若命中 180 秒内容哈希防抖则返回 `(existing, True)`。"""
    current = now if now is not None else _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)

    effective_target = target_at if target_at is not None else current
    if effective_target.tzinfo is None:
        effective_target = effective_target.replace(tzinfo=current.tzinfo)
    effective_window = max(5, min(int(window_minutes or DEFAULT_WINDOW_MINUTES), 180))
    deadline = effective_target + timedelta(minutes=effective_window)
    content_hash = compute_content_hash(source, title, content)

    path = signal_path(script_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(_lock_path(script_name)), timeout=5):
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(existing, dict) and existing.get('content_hash') == content_hash:
                    created_at = _parse_iso(existing.get('created_at'))
                    existing_deadline = _parse_iso(existing.get('deadline_at'))
                    if (
                        created_at is not None
                        and existing_deadline is not None
                        and current < existing_deadline
                        and (current - created_at).total_seconds() < DEDUP_WINDOW_SECONDS
                    ):
                        return existing, True
            except Exception:
                pass

        payload = {
            'trigger_id': str(uuid.uuid4()),
            'source': source,
            'title': title,
            'content': content,
            'content_hash': content_hash,
            'target_at': effective_target.isoformat(),
            'deadline_at': deadline.isoformat(),
            'preempt': bool(preempt),
            'created_at': current.isoformat(),
        }
        _atomic_write_json(path, payload)

    _preempt_check_cache.pop(script_name, None)
    return payload, False


def clear_trigger(script_name: str) -> None:
    path = signal_path(script_name)
    _preempt_check_cache.pop(script_name, None)
    if not path.exists():
        return
    try:
        with FileLock(str(_lock_path(script_name)), timeout=5):
            path.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning(f'Failed to clear welfare trigger signal for {script_name}: {exc}')


def is_trigger_due(script_name: str, now: datetime | None = None) -> bool:
    data = read_trigger(script_name, auto_clean_expired=True)
    if not data:
        return False
    current = now if now is not None else _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)
    target = _parse_iso(data.get('target_at'))
    deadline = _parse_iso(data.get('deadline_at'))
    if target is None or deadline is None:
        return False
    return target <= current < deadline


def get_active_deadline(script_name: str, now: datetime | None = None) -> datetime | None:
    data = read_trigger(script_name, auto_clean_expired=True)
    if not data:
        return None
    deadline = _parse_iso(data.get('deadline_at'))
    if deadline is None:
        return None
    current = now if now is not None else _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)
    if current >= deadline:
        clear_trigger(script_name)
        return None
    return deadline


def get_pending_target_time(script_name: str, now: datetime | None = None) -> datetime | None:
    """若存在未到时的预约信号，返回其本地 naive `datetime`，供空闲等待缩短唤醒上限。"""
    data = read_trigger(script_name, auto_clean_expired=True)
    if not data:
        return None
    target = _parse_iso(data.get('target_at'))
    if target is None:
        return None
    current = now if now is not None else _now_local()
    if current.tzinfo is None:
        current = current.replace(tzinfo=_now_local().tzinfo)
    if target <= current:
        return current.astimezone().replace(tzinfo=None)
    return target.astimezone().replace(tzinfo=None)


def should_preempt_for_welfare(config, current_task: str = '') -> bool:
    """检查当前常规任务是否应在安全点让出给 WelfareDokan 直接插队。"""
    if config is None:
        return False
    config_name = getattr(config, 'config_name', '')
    if not config_name:
        return False
    running_task = current_task or getattr(getattr(config, 'model', None), 'running_task', '') or ''
    if running_task in NON_PREEMPTABLE_TASKS:
        return False

    welfare = getattr(getattr(config, 'model', None), 'welfare_dokan', None)
    if welfare is None:
        return False
    if getattr(getattr(welfare, 'welfare_progress', None), 'stage', ''):
        return False
    dokan_cfg = getattr(welfare, 'dokan_config', None)
    if dokan_cfg is not None and not getattr(dokan_cfg, 'external_trigger_preempt', True):
        return False

    mono = time.monotonic()
    cached = _preempt_check_cache.get(config_name)
    if cached is not None and (mono - cached[0]) < PREEMPT_CHECK_INTERVAL_SECONDS:
        return cached[1]

    data = read_trigger(config_name, auto_clean_expired=True)
    result = bool(data and data.get('preempt', True) and is_trigger_due(config_name))
    _preempt_check_cache[config_name] = (mono, result)
    return result
