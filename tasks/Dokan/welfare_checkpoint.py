"""Safety checks for an interrupted welfare-guild session."""

from datetime import date, datetime, timedelta, timezone

from module.exception import RequestHumanTakeover, TaskEnd
from module.config.utils import device_activity_key


ACTIVE_STAGES = frozenset({'map', 'dokan', 'abandon', 'selecting', 'gather',
                           'closing', 'waiting', 'login', 'battle', 'mail'})


class WelfarePaused(TaskEnd):
    """福利寮任务被关闭：只暂停断点并正常结束本任务。

    不能抛 RequestHumanTakeover：调度器会无条件优先执行 Dokan 断点，而 Dokan 又因任务
    被关闭而拒绝执行，两者互锁会让脚本每次启动都在 0.5 秒内 exit(1)，被前端反复拉起。
    """


def welfare_task_enabled(config) -> bool:
    """福利寮断点是否允许继续：福利寮模式与 Dokan 调度需要同时开启。"""
    dokan = getattr(config, 'dokan', None)
    if dokan is None:
        return False
    return bool(getattr(dokan.dokan_config, 'welfare_guild', False)
                and getattr(dokan.scheduler, 'enable', False))


def _offline_wait_unresolved(progress, now):
    """缺失关闭确认或有效计时的离线断点必须继续保护，不能猜测已等够。"""
    if progress.stage == 'closing':
        return True
    if progress.stage != 'waiting':
        return False
    try:
        closed_at = datetime.fromisoformat(progress.closed_at)
        if closed_at.tzinfo is None or progress.wait_seconds not in (120, 480):
            return True
        return now < closed_at + timedelta(seconds=progress.wait_seconds)
    except (TypeError, ValueError, OverflowError):
        return True


def _stale_welfare_reason(config):
    progress = getattr(getattr(config, 'dokan', None), 'welfare_progress', None)
    if not progress or not progress.stage:
        return ''
    now = datetime.now(timezone.utc)
    if _offline_wait_unresolved(progress, now):
        return ''
    # 正在战斗、重登或等待放弃确认的现场不能仅凭日期或设备设置自动丢弃。
    if progress.stage not in ('map', 'selecting', 'waiting'):
        return ''
    # 旧流程本就禁止跨日恢复；失效记录也不应继续占用设备。
    try:
        if date.fromisoformat(progress.day) < now.astimezone(timezone(timedelta(hours=8))).date():
            return '断点已跨日'
    except (TypeError, ValueError):
        pass
    if progress.serial and progress.serial != device_activity_key(config):
        return '设备配置已切换'
    return ''


def reset_stale_welfare(config):
    """只由断点所属配置清理失效阶段，保留其余记录供核对。"""
    reason = _stale_welfare_reason(config)
    if not reason:
        return False
    from module.logger import logger

    progress = config.dokan.welfare_progress
    stage = progress.stage
    progress.stage = ''
    config.save()
    logger.warning(f'福利寮断点失效，已释放设备：配置={config.config_name}，阶段={stage}，原因={reason}')
    return True


def pending_welfare(config, serial=None):
    dokan = getattr(config, 'dokan', None)
    progress = getattr(dokan, 'welfare_progress', None)
    if not progress or not progress.stage or _stale_welfare_reason(config):
        return False
    # 未指定设备时只恢复当前绑定设备，避免换设备后优先执行旧设备断点。
    return progress.serial == (device_activity_key(config) if serial is None else serial)


def validate_welfare(config):
    progress = config.dokan.welfare_progress
    if progress.stage not in ACTIVE_STAGES:
        raise RequestHumanTakeover('福利寮进度状态异常，请核对后处理')
    if not welfare_task_enabled(config):
        raise WelfarePaused('福利寮任务被关闭，已暂停未完成的道馆断点（重新启用 Dokan 后继续）')
    if progress.serial != device_activity_key(config) or not progress.character:
        raise RequestHumanTakeover('福利寮设备或角色信息不一致，请核对')
    if progress.login_character != config.restart.login_character_config.character:
        raise RequestHumanTakeover('福利寮登录角色已更改，请核对')
    if progress.wait_seconds not in (120, 480):
        raise RequestHumanTakeover('福利寮等待记录异常，请核对')


def protect_other_sessions(config_name, serial):
    """Do not let another OAS instance take over a paused welfare device."""
    from module.config.config import Config
    from module.config.utils import read_file
    from module.server.config_manager import ConfigManager

    for name in ConfigManager.all_script_files():
        if name == config_name:
            continue
        # 只为存在断点的实例构造完整模型，避免每轮调度重复解析所有任务。
        try:
            data = read_file(ConfigManager.config_path(name))
        except FileNotFoundError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get('dokan'), dict):
            continue
        if not (data['dokan'].get('welfare_progress') or {}).get('stage'):
            continue
        other = Config(name)
        if not pending_welfare(other, serial):
            continue
        progress = other.dokan.welfare_progress
        enabled = other.dokan.dokan_config.welfare_guild and other.dokan.scheduler.enable
        # 选馆前后的暂停记录可交还设备；战斗和离线等待仍须保护现场。
        if not enabled and progress.stage in ('map', 'selecting'):
            continue
        raise RequestHumanTakeover(
            f'该设备有其他实例尚未完成的福利寮道馆：配置「{name}」，阶段「{progress.stage}」，'
            '请回原配置核对并处理该道馆进度后再切换'
        )
