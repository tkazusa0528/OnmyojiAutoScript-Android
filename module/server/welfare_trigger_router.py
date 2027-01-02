# This Python file uses the following encoding: utf-8
"""福利寮外部通知触发 Webhook 路由。

挂载在 `/webhook/welfare_dokan/*`，与 `/android/*` 宿主薄控制面解耦；
复用 `LanAuthMiddleware`（本机回环 `127.0.0.1` 自动放行，非回环走 `X-OAS-Token` / `token`）。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from module.logger import logger
from module.server.api_logger import ApiLoggingRoute
from module.server.main_manager import mm
from module.server.script_process import ScriptProcess, ScriptState
from module.server.welfare_trigger import (
    DEFAULT_WINDOW_MINUTES,
    clear_trigger,
    parse_announcement_target_time,
    read_trigger,
    write_trigger,
)

welfare_trigger_app = APIRouter(
    prefix='/webhook/welfare_dokan',
    tags=['welfare_trigger'],
    route_class=ApiLoggingRoute,
)

TEMPLATE_CONFIG = 'template'


class WelfareTriggerRequest(BaseModel):
    source: str = Field(default='wechat', description='通知来源标识，如 oasa_wechat / manual_test')
    title: str = Field(default='', description='通知标题（通常为微信群名）')
    content: str = Field(default='', description='通知正文内容')
    scripts: list[str] = Field(default_factory=lambda: ['all'], description='目标配置名列表，["all"] 表示全部适用实例')
    delay_seconds: int = Field(default=0, ge=0, le=3600, description='无解析时间时的延迟秒数')
    window_minutes: int | None = Field(default=None, ge=5, le=180, description='覆盖外部触发有效重试窗口（分钟）')
    auto_start: bool = Field(default=True, description='当目标实例处于 INACTIVE 态时是否自动启动脚本进程')
    preempt: bool = Field(default=True, description='当目标实例正在运行其他常规任务时是否在安全点软抢占直接插队')
    allow_start_from_warning: bool = Field(default=False, description='上次异常停在 WARNING 态时是否允许自动重新拉起')
    parse_time_from_content: bool = Field(default=True, description='是否从公告正文解析未来开馆时间（提前 1 分钟触发）')


def _available_configs() -> list[str]:
    return [
        name for name in mm.all_script_files()
        if name != TEMPLATE_CONFIG and not str(name).startswith('.')
    ]


def _resolve_target_scripts(requested: list[str]) -> list[str]:
    available = _available_configs()
    if not available:
        return []
    normalized = [str(item).strip() for item in (requested or []) if str(item).strip()]
    if not normalized or 'all' in [item.lower() for item in normalized]:
        # 优先选择所有已启用福利寮或正在运行中的配置；若均未启用则回退到所有可用配置
        selected: list[str] = []
        for name in available:
            try:
                cfg = mm.config_cache(name)
                welfare = cfg.model.welfare_dokan
                if welfare.scheduler.enable or welfare.dokan_config.external_trigger_only:
                    selected.append(name)
            except Exception as exc:
                logger.warning(f'[WelfareTrigger] skip unreadable config {name}: {exc}')
        return selected or available

    available_set = set(available)
    return [name for name in dict.fromkeys(normalized) if name in available_set]


def _process_state(script_name: str) -> tuple[ScriptProcess | None, str]:
    proc = mm.script_process.get(script_name)
    if proc is None:
        return None, 'inactive'
    raw = getattr(proc, '_process', None)
    alive = raw is not None and raw.is_alive()
    if proc.state == ScriptState.RUNNING and alive:
        return proc, 'running'
    if proc.state == ScriptState.WARNING:
        return proc, 'warning'
    return proc, 'inactive'


@welfare_trigger_app.post('/trigger')
async def trigger_welfare_dokan(payload: WelfareTriggerRequest) -> dict[str, Any]:
    targets = _resolve_target_scripts(payload.scripts)
    if not targets:
        raise HTTPException(status_code=404, detail='No matching OAS script config available')

    now = datetime.now().astimezone()
    parsed_target: datetime | None = None
    time_parsed = False
    if payload.parse_time_from_content:
        parsed_target, time_parsed = parse_announcement_target_time(payload.content, now=now)
    if parsed_target is None:
        parsed_target = now + timedelta(seconds=payload.delay_seconds)

    results: list[dict[str, Any]] = []
    for name in targets:
        try:
            cfg = mm.config_cache(name)
            welfare = cfg.model.welfare_dokan
        except Exception as exc:
            logger.warning(f'[WelfareTrigger] failed to load config {name}: {exc}')
            results.append({'script': name, 'status': 'config_error', 'detail': str(exc)})
            continue

        proc, state_code = _process_state(name)
        active_stage = getattr(welfare.welfare_progress, 'stage', '') or ''
        if active_stage and state_code != 'running':
            # 进程未运行时，先应用 reset_checkpoint / 过期断点清理，避免与「下次启动才清理」形成死锁
            from tasks.WelfareDokan.welfare_checkpoint import reset_stale_welfare
            if reset_stale_welfare(cfg):
                active_stage = getattr(welfare.welfare_progress, 'stage', '') or ''

        if active_stage:
            if state_code == 'inactive' and payload.auto_start:
                if name not in mm.script_process:
                    mm.script_process[name] = ScriptProcess(name)
                await mm.script_process[name].start()
                logger.info(
                    f'[WelfareTrigger] [{name}] resumed inactive process for active welfare stage={active_stage}'
                )
                results.append({
                    'script': name,
                    'status': 'resumed_welfare_checkpoint',
                    'stage': active_stage,
                })
                continue
            logger.info(
                f'[WelfareTrigger] [{name}] already in welfare stage={active_stage}, skip writing signal'
            )
            results.append({
                'script': name,
                'status': 'already_in_welfare',
                'stage': active_stage,
            })
            continue

        if state_code == 'warning' and not payload.allow_start_from_warning:
            logger.warning(
                f'[WelfareTrigger] [{name}] is in WARNING state, refuse auto-start without explicit override'
            )
            results.append({
                'script': name,
                'status': 'skipped_warning',
                'detail': 'Script is in WARNING state (human takeover required)',
            })
            continue

        window_minutes = (
            payload.window_minutes
            if payload.window_minutes is not None
            else getattr(welfare.dokan_config, 'external_trigger_window_minutes', DEFAULT_WINDOW_MINUTES)
        )
        effective_preempt = bool(
            payload.preempt and getattr(welfare.dokan_config, 'external_trigger_preempt', True)
        )

        signal_data, deduplicated = write_trigger(
            name,
            source=payload.source,
            title=payload.title,
            content=payload.content,
            target_at=parsed_target,
            window_minutes=window_minutes,
            preempt=effective_preempt,
            now=now,
        )
        if deduplicated:
            logger.info(f'[WelfareTrigger] [{name}] deduplicated trigger source={payload.source}')
            results.append({
                'script': name,
                'status': 'deduplicated',
                'trigger_id': signal_data.get('trigger_id'),
                'deadline_at': signal_data.get('deadline_at'),
            })
            continue

        if state_code == 'running':
            # 运行中绝不调用 start()（start 非幂等会先强杀子进程），交由子进程消费 Sidecar 信号插队
            logger.info(
                f'[WelfareTrigger] [{name}] queued Sidecar signal for running process '
                f'(preempt={effective_preempt}, target={signal_data.get("target_at")})'
            )
            results.append({
                'script': name,
                'status': 'queued_running_preempt' if effective_preempt else 'queued_running',
                'trigger_id': signal_data.get('trigger_id'),
                'target_at': signal_data.get('target_at'),
                'deadline_at': signal_data.get('deadline_at'),
            })
            continue

        if payload.auto_start:
            if name not in mm.script_process:
                mm.script_process[name] = ScriptProcess(name)
            await mm.script_process[name].start()
            status_name = 'started_from_warning' if state_code == 'warning' else 'started_from_inactive'
            logger.info(
                f'[WelfareTrigger] [{name}] wrote Sidecar signal and started process ({status_name})'
            )
            results.append({
                'script': name,
                'status': status_name,
                'trigger_id': signal_data.get('trigger_id'),
                'target_at': signal_data.get('target_at'),
                'deadline_at': signal_data.get('deadline_at'),
            })
        else:
            results.append({
                'script': name,
                'status': 'queued_inactive',
                'trigger_id': signal_data.get('trigger_id'),
                'target_at': signal_data.get('target_at'),
                'deadline_at': signal_data.get('deadline_at'),
            })

    return {
        'ok': True,
        'time_parsed': time_parsed,
        'parsed_target_at': parsed_target.isoformat(),
        'results': results,
    }


@welfare_trigger_app.get('/status')
async def welfare_trigger_status(script: str = '') -> dict[str, Any]:
    names = [script] if script else _available_configs()
    items: list[dict[str, Any]] = []
    for name in names:
        if name == TEMPLATE_CONFIG:
            continue
        _, state_code = _process_state(name)
        items.append({
            'script': name,
            'process_state': state_code,
            'signal': read_trigger(name, auto_clean_expired=True),
        })
    return {'ok': True, 'items': items}


@welfare_trigger_app.delete('/signal')
async def clear_welfare_trigger_signal(script: str = '') -> dict[str, Any]:
    names = [script] if script else _available_configs()
    cleared: list[str] = []
    for name in names:
        if name == TEMPLATE_CONFIG:
            continue
        clear_trigger(name)
        cleared.append(name)
    return {'ok': True, 'cleared': cleared}
