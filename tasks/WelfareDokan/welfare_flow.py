"""Welfare-guild preparation, game closure, and battle-resume flow."""

import time
import re
from datetime import datetime, timedelta, timezone

from module.atom.ocr import RuleOcr
from module.exception import RequestHumanTakeover
from module.logger import logger
from tasks.Component.Login.service import LoginService
from tasks.Dokan import page as pages
from tasks.Dokan.exception import DokanFinishedError, DokanNotStartedError, DokanAbandonPendingError
from tasks.WelfareDokan.welfare_checkpoint import validate_welfare, WelfarePaused
from module.config.utils import device_activity_key
from tasks.WelfareDokan.welfare_preset import validate_welfare_preset
from tasks.WelfareDokan.welfare_wait import close_for_welfare, wait_for_welfare


def _role(task, expected=None):
    # Exclude the progress bar and the nameplate decoration on the right.
    rule = RuleOcr(roi=(128, 28, 140, 28), area=(128, 28, 140, 28),
                   mode='Single', method='Default', keyword='', name='welfare_role')
    counts = {}
    for attempt in range(5):
        task.screenshot()
        value = rule.ocr(task.device.image).strip(' \t\r\n“”‘’，。,.')
        if value:
            counts[value] = counts.get(value, 0) + 1
            if counts[value] >= 3 and (expected is None or value == expected):
                return value
        if attempt < 4:
            time.sleep(0.3)
    for value, count in counts.items():
        if count >= 3:
            return value
    raise RequestHumanTakeover('无法稳定确认当前角色')


def _save(task, stage):
    task.config.welfare_dokan.welfare_progress.stage = stage
    task.config.save()


def _has_welfare_marker(task):
    remaining = RuleOcr(roi=(1090, 193, 150, 45), area=(1090, 193, 150, 45),
                        mode='Single', method='Default', keyword='', name='welfare_remaining')
    return bool(re.search(r'\d+人', remaining.ocr(task.device.image)))


def _master_phase(task) -> tuple[bool, bool]:
    """检测当前画面是否处于道馆馆主战第一阵容或第二阵容。"""
    first = task.appear(task.I_RYOU_DOKAN_BATTLE_MASTER_FIRST)
    second = task.appear(task.I_RYOU_DOKAN_BATTLE_MASTER_SECOND)
    return first, second


def _has_dokan_battle_marker(task) -> bool:
    """确认当前准备/战斗界面属于道馆（馆员人数标识或馆主阵容标识）。"""
    first, second = _master_phase(task)
    return first or second or _has_welfare_marker(task)


def _in_welfare_battle(task):
    return '自动' in task.O_BATTLE_AUTO.ocr(task.device.image) and _has_dokan_battle_marker(task)


def _is_in_courtyard(task) -> bool:
    """判断当前是否位于庭院主页（兼容底部卷轴闭合与活动栏展开态）。"""
    return (
        task.appear(task.I_MAIN_GOTO_SHIKIGAMI_RECORDS)
        or task.appear(task.I_MAIN_GOTO_SHIKIGAMI_RECORDS_TRIAL)
        or task.appear(task.I_ACT_LIST_EXPAND)
        or task.appear(task.I_MAIN_SCROLL_CLOSE)
        or task.appear(task.I_CHECK_MAIN)
    )


def _select(task):
    progress = task.conf.welfare_progress
    task.goto_page(pages.page_dokan_map)
    task.screenshot()
    found = task.appear(task.I_RYOU_DOKAN_FOUND_DOKAN)
    if not found and not task.appear(task.I_RYOU_DOKAN_FINDING_DOKAN):
        raise RequestHumanTakeover('无法确认道馆地图状态')
    # No unused opportunities does not mean the last selected Dokan has ended.
    if not found:
        count = task.update_remain_attack_count()
        if count not in (0, 1, 2):
            raise RequestHumanTakeover('无法确认剩余道馆挑战机会')
        if progress.stage == 'selecting':
            # 仅当剩余次数仍为满额 2 次时，才能 100% 确定选馆中断未消耗任何挑战机会；
            # 若为 1 次或 0 次，无法区分是否刚消耗了机会，必须人工核对以免多消耗机会。
            if count == 2:
                logger.warning('道馆选择中断但剩余挑战机会仍为 2 次，安全重置后重试')
                _save(task, 'map')
            else:
                raise RequestHumanTakeover('道馆选择途中中断，请先核对是否已消耗挑战机会')
        if count <= 2 - task.conf.attack_count_config.daily_attack_count:
            raise DokanFinishedError
        if not task.conf.dokan_config.try_start_dokan:
            raise DokanNotStartedError
        if datetime.now().weekday() == 0:
            task.creat_dokan()
        _save(task, 'selecting')
        # 选馆中断时保留 selecting，恢复后核对机会，不重复提交。
        dokan_found = task.find_dokan()
        if not dokan_found:
            _save(task, 'map')
            raise DokanNotStartedError
    progress.wait_seconds = 480
    progress.closed_at = ''
    task.switch_member_soul_done = False
    task.switch_owner_soul_done = False
    task.attack_priority_selected = False
    task.dokan_owner_battle = False
    task.first_master_killed = False
    _save(task, 'dokan')
    task.goto_page(pages.page_dokan)


def _handle_master_in_welfare(task, second: bool) -> bool:
    """处理福利寮流程中进入馆主准备/战斗界面的分支：不打则退战斗转放弃，要打则在线完成。"""
    task.dokan_owner_battle = True
    task.first_master_killed = task.first_master_killed or second
    count = task.conf.attack_count_config.attack_dokan_master_count()
    if count <= 0 or (second and count <= 1):
        logger.info('福利寮检测到馆主阶段且当前配置无需继续攻打馆主，退出战斗转放弃突破')
        task.exit_battle()
        _save(task, 'abandon')
        return True
    logger.info('福利寮检测到馆主阶段且配置允许攻打馆主，切换为在线战斗执行')
    task.run_general_battle(task.conf.dokan_owner_battle_conf, battle_key='dokan_owner')
    _save(task, 'dokan')
    return True


def _battle(task):
    progress = task.conf.welfare_progress
    _save(task, 'battle')
    timer = time.monotonic() + 1500
    stable = 0
    while time.monotonic() < timer:
        task.device.stuck_record_clear()
        task.screenshot()
        first, second = _master_phase(task)
        if task.appear(task.I_PREPARE_HIGHLIGHT):
            if first or second:
                _handle_master_in_welfare(task, second)
                return
            if not _has_welfare_marker(task):
                raise RequestHumanTakeover('准备界面不是可确认的道馆战斗')
            stable = 0
            if task.appear_then_click(task.I_PREPARE_HIGHLIGHT, interval=2):
                logger.info('福利寮已尝试点击准备，等待确认战斗开始')
        elif _in_welfare_battle(task):
            if first or second:
                _handle_master_in_welfare(task, second)
                return
            stable += 1
            if stable >= 2:
                close_for_welfare(task.config, task.device, progress.wait_seconds)
                return
        else:
            stable = 0
            if task.appear(task.I_RYOU_DOKAN_CENTER_TOP) or task.appear(task.I_RYOU_DOKAN_TOPPA_RANK):
                _save(task, 'dokan')
                return
        time.sleep(1)
    raise RequestHumanTakeover('等待道馆准备或战斗确认超时')


def _login(task):
    progress = task.conf.welfare_progress
    if task.device.app_is_alive(strict=True):
        task.screenshot()
        if task.appear(task.I_PREPARE_HIGHLIGHT) or _in_welfare_battle(task):
            progress.wait_seconds = 120
            _save(task, 'battle')
            return
        if _is_in_courtyard(task):
            if task.appear(task.I_CHECK_TOWN) or _role(task, expected=progress.character) != progress.character:
                raise RequestHumanTakeover('已运行游戏的角色或页面与记录不一致')
            _save(task, 'abandon')
            return
        raise RequestHumanTakeover('重登前游戏已运行，请核对当前现场')
    else:
        task.device.app_start()
        task.device.wait_app_start_ready()
    login = LoginService(config=task.config, device=task.device)
    login.app_handle_login(preserve_battle=True)
    if login.battle_resume_prompt:
        logger.info('福利寮检测到继续战斗提示，已尝试确认并等待返回战斗')
        progress.wait_seconds = 120
        _save(task, 'battle')
        return
    # A successful login without a resume prompt must reach the original role.
    for _ in range(2):
        task.screenshot()
        if not _is_in_courtyard(task):
            raise RequestHumanTakeover('登录后无法确认庭院和战斗状态')
        if task.appear(login.I_CANCEL_BATTLE) or task.appear(task.I_CHECK_TOWN):
            raise RequestHumanTakeover('登录后仍有未处理的页面或战斗提示')
        time.sleep(0.5)
    if _role(task, expected=progress.character) != progress.character:
        raise RequestHumanTakeover('重登后角色与开始时不一致')
    _save(task, 'abandon')


def _current_dokan_page(task):
    """识别福利寮流程用到的页面，显式包含 dokan 与 global 分类避免漏检死循环。"""
    return task.detect_page_in('dokan', 'global', 'welfare_dokan')


def _abandon(task):
    """Resolve the current Dokan after returning to the courtyard."""
    deadline = time.monotonic() + 120
    abandon_submitted = False
    while time.monotonic() < deadline:
        task.device.stuck_record_clear()
        task.screenshot()
        if task.appear(task.I_RYOU_DOKAN_FINDING_DOKAN):
            _save(task, 'map')
            return
        cur = _current_dokan_page(task)
        if task.appear(task.I_RYOU_DOKAN_FOUND_DOKAN) and cur != pages.page_dokan:
            task.goto_page(pages.page_dokan)
            continue
        if cur in (pages.page_battle_prepare, pages.page_battle):
            logger.info('福利寮放弃阶段检测到仍在战斗/备战中，先交给 _battle 收尾')
            _battle(task)
            continue
        try:
            if task.appear(task.I_RYOU_DOKAN_TOPPA_RANK):
                task.click(task.C_DOKAN_TOPPA_RANK_CLOSE_AREA, interval=1.0)
            elif (task.appear(task.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY)
                  or task.appear(task.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN)
                  or task.appear(task.I_RYOU_DOKAN_ABANDONED_TOPPA_ABANDONED)):
                task.run_on_dokan()
            elif task.appear(task.I_DOKAN_ABANDONED_TOPPA):
                if not abandon_submitted:
                    try:
                        task.abandoned_toppa()
                        abandon_submitted = True
                    except DokanAbandonPendingError as exc:
                        abandon_submitted = getattr(exc, 'submitted', True)
                        logger.info('福利寮放弃突破尚未完成，继续等待并检查投票')
            elif (task.appear(task.I_RYOU_DOKAN_TODAY_ATTACK_COUNT)
                  or task.appear(task.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE)):
                task.run_on_dokan()
            else:
                task.goto_page(pages.page_dokan_map)
        except DokanAbandonPendingError as exc:
            abandon_submitted = abandon_submitted or getattr(exc, 'submitted', True)
            logger.info('福利寮放弃突破尚未完成，继续等待并检查投票')
        time.sleep(1)
    raise RequestHumanTakeover('福利寮放弃突破或再战结果未确认，保留当前进度')


def run_welfare(task):
    from tasks.WelfareDokan.welfare_checkpoint import reset_stale_welfare

    reset_stale_welfare(task.config)
    progress = task.conf.welfare_progress
    if task.conf.attack_count_config.daily_attack_count not in (1, 2):
        raise RequestHumanTakeover('福利寮每日场次数配置无效')
    if not progress.stage:
        from module.server.welfare_trigger import get_active_deadline
        has_external_trigger = get_active_deadline(task.config.config_name) is not None
        if task.conf.dokan_config.external_trigger_only and not has_external_trigger:
            logger.info('WelfareDokan external_trigger_only enabled and no active trigger signal, defer')
            task.next_run(skip_today=False, is_dokan_activated=False)
            return
        if task.conf.dokan_config.monday_to_thursday and datetime.now().weekday() >= 4 and not has_external_trigger:
            task.next_run(skip_today=True)
            return
        if not task.config.script.error.handle_error:
            raise RequestHumanTakeover('福利寮需要允许自动关闭和启动游戏，请先启用异常处理')
        validate_welfare_preset(task.conf.dokan_member_switch_soul)
        task.screenshot()
        if task.detect_page_in(pages.page_battle, pages.page_battle_prepare, include_global=False):
            raise RequestHumanTakeover('当前已有战斗且无福利寮断点，请先核对现场')
        task.goto_page(pages.page_main)
        progress.character = _role(task)
        progress.serial = device_activity_key(task.config)
        progress.login_character = task.config.restart.login_character_config.character
        progress.day = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        progress.wait_seconds = 480
        progress.closed_at = ''
        task.conf.attack_count_config.init_attack_count(callback=task.config.save)
        _save(task, 'map')
    try:
        while progress.stage:
            validate_welfare(task.config)
            if progress.day and progress.day != datetime.now(timezone(timedelta(hours=8))).date().isoformat():
                raise RequestHumanTakeover('福利寮跨日，请核对道馆剩余次数和当前状态')
            if progress.stage in ('map', 'selecting'):
                _select(task)
            elif progress.stage in ('dokan', 'gather'):
                task.screenshot()
                if task.appear(task.I_PREPARE_HIGHLIGHT) or _in_welfare_battle(task):
                    _battle(task)
                    continue
                current_page = _current_dokan_page(task)
                if current_page is not None and current_page.key == 'page_login':
                    logger.info('福利寮道馆阶段检测到登录页，切入 preserve_battle 登录续战流程')
                    _save(task, 'login')
                    continue
                if current_page == pages.page_dokan_map:
                    _save(task, 'map')
                elif current_page == pages.page_dokan:
                    if not getattr(task, 'switch_member_soul_done', False):
                        logger.info('福利寮续打前先确认并切换预设队伍/御魂')
                        task.switch_soul_in_dokan('member')
                    try:
                        task.run_on_dokan()
                    except DokanAbandonPendingError:
                        logger.info('福利寮已提交放弃突破，转入等待确认流程')
                        _save(task, 'abandon')
                        continue
                elif current_page in (pages.page_battle_prepare, pages.page_battle):
                    _battle(task)
                elif current_page == pages.page_battle_result:
                    task.click(pages.random_click(ltrb=(False, False, True, False)), interval=1.5)
                else:
                    task.goto_page(pages.page_dokan, accepted_pages=(pages.page_dokan_map,))
                time.sleep(0.5)
            elif progress.stage == 'battle':
                _battle(task)
            elif progress.stage in ('closing', 'waiting'):
                wait_for_welfare(task.config, task.device)
            elif progress.stage == 'login':
                _login(task)
            elif progress.stage in ('abandon', 'mail'):
                # Old mail checkpoints now return to the Dokan; no mailbox access.
                _save(task, 'abandon')
                _abandon(task)
    except WelfarePaused as exc:
        # 任务被关闭只是暂停，保留断点等用户重新启用 Dokan，正常结束而不是让进程退出。
        logger.warning(str(exc))
        raise
    except (DokanFinishedError, DokanNotStartedError) as exc:
        _save(task, '')
        task.goto_page(pages.page_main)
        task.next_run(skip_today=False, is_dokan_activated=isinstance(exc, DokanFinishedError))
    except DokanAbandonPendingError as exc:
        _save(task, 'abandon')
        raise RequestHumanTakeover('福利寮放弃突破尚未确认，保留进度等待核对') from exc
