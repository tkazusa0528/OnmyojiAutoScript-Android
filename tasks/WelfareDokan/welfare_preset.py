"""Bounded selection and confirmation of the configured welfare preset."""

import random
import time

from module.atom.ocr import RuleOcr
from module.exception import RequestHumanTakeover
from module.logger import logger
from tasks.Dokan import page as pages


def _find_name(task, rule, target, swipe, attempts, fallback_swipe=None):
    swipes = [swipe] + ([fallback_swipe] if fallback_swipe is not None else [])
    for swipe_rule in swipes:
        prev_text = None
        for attempt in range(attempts):
            task.device.stuck_record_clear()
            task.device.click_record_clear()
            task.screenshot()
            results = rule.detect_and_ocr(task.device.image, logDisplay=False)
            curr_text = str([item.ocr_text for item in results])
            matches = [item for item in results if item.ocr_text.strip() == target]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise RequestHumanTakeover('预设名称重复，无法确定目标')
            if prev_text is not None and curr_text == prev_text:
                break
            prev_text = curr_text
            if attempt + 1 < attempts:
                task.swipe(swipe_rule, duration=round(random.uniform(0.35, 0.75), 2))
                time.sleep(round(random.uniform(0.6, 1.1), 2))
    raise RequestHumanTakeover('未找到福利寮预设分组或队伍')


def _select_group(task, target):
    """在右侧分组列表中找到并点击目标分组：优先当前屏直接点击，未命中再双向渐进滑动。"""
    for swipe_rule in (task.S_SS_GROUP_SWIPE_DOWN, task.S_SS_GROUP_SWIPE_UP):
        prev_text = None
        for attempt in range(8):
            task.device.stuck_record_clear()
            task.device.click_record_clear()
            task.screenshot()
            results = task.O_SS_GROUP_NAME.detect_and_ocr(task.device.image, logDisplay=False)
            curr_text = str([item.ocr_text for item in results])
            task.O_SS_GROUP_NAME.keyword = target
            if task.ocr_appear_click(task.O_SS_GROUP_NAME, interval=0.8):
                return
            if prev_text is not None and curr_text == prev_text:
                break
            prev_text = curr_text
            if attempt + 1 < 8:
                task.swipe(swipe_rule, duration=round(random.uniform(0.35, 0.75), 2))
                time.sleep(round(random.uniform(0.6, 1.1), 2))
    raise RequestHumanTakeover(f'未找到右侧预设分组 {target}')


def _is_preset_toast(text: str) -> bool:
    """Return whether OCR text matches a preset-equip confirmation toast."""
    normalized = ''.join(text.split())
    return (
        '全队正在使用预设御魂' in normalized
        or '装备御魂成功' in normalized
        or '装备街魂成功' in normalized
    )


def validate_welfare_preset(setting):
    group_name = str(getattr(setting, 'group_name', '') or '').strip()
    team_name = str(getattr(setting, 'team_name', '') or '').strip()
    if not setting.enable_switch_by_name or not group_name or not team_name:
        raise RequestHumanTakeover('请在道馆成员切换御魂配置中启用按名称切换并填写御魂分组名与队伍名')


def _open_records_in_dokan(task) -> None:
    """在道馆内直接打开式神录，避免首击被浮层动画吞掉后导航器退馆绕回庭院。"""
    for _ in range(10):
        task.screenshot()
        if task.appear(task.I_CHECK_RECORDS):
            task.navigator.current_page = pages.page_shikigami_records
            return
        if task.appear(task.I_RYOU_DOKAN_CHECK):
            task.appear_then_click(task.I_RYOU_DOKAN_SHIKIGAMI, interval=1.2)
            time.sleep(0.4)
            continue
        break
    task.goto_page(pages.page_shikigami_records)


def _return_dokan_from_records(task) -> None:
    """从道馆内打开的式神录原路返回道馆。"""
    for _ in range(10):
        task.screenshot()
        if task.appear(task.I_RYOU_DOKAN_CHECK):
            task.navigator.current_page = pages.page_dokan
            return
        if task.appear(task.I_CHECK_RECORDS):
            task.appear_then_click(task.I_UI_BACK_YELLOW, interval=1.2)
            time.sleep(0.4)
            continue
        break
    task.goto_page(pages.page_dokan)


def select_welfare_preset(task):
    setting = task.config.welfare_dokan.dokan_member_switch_soul
    validate_welfare_preset(setting)
    _open_records_in_dokan(task)
    for _ in range(15):
        task.screenshot()
        if task.appear(task.I_SOU_TEAM_PRESENT):
            break
        task.appear_then_click(task.I_SOUL_PRESET, interval=2)
        time.sleep(0.3)
    else:
        raise RequestHumanTakeover('无法打开队伍预设')
    _select_group(task, setting.group_name)
    logger.info(f'右侧已选择预设分组 {setting.group_name}')
    time.sleep(0.8)
    team = _find_name(task, task.O_SS_TEAM_NAME, setting.team_name, task.S_SS_TEAM_SWIPE_UP, 6,
                      fallback_swipe=task.S_SS_TEAM_SWIPE_DOWN)
    toast = RuleOcr(roi=(370, 210, 540, 60), area=(370, 210, 540, 60),
                    mode='Single', method='Default', keyword='', name='welfare_preset_result')
    # Ensure an old generic confirmation cannot be mistaken for this click.
    for _ in range(12):
        task.screenshot()
        if not _is_preset_toast(toast.ocr(task.device.image)):
            break
        time.sleep(0.3)
    else:
        raise RequestHumanTakeover('预设提示未消失，无法确认本次切换')
    click_x = int(task.I_SOU_CLICK_PRESENT.roi_front[0] + task.I_SOU_CLICK_PRESENT.roi_front[2] / 2)
    click_y = int(task.O_SS_TEAM_NAME.roi[1] + team.box[:, 1].mean())
    team_clicks = 0
    idle_polls = 0
    for step in range(24):
        if step == 0 or (idle_polls >= 3 and team_clicks < 4):
            task.device.click(x=click_x, y=click_y, control_name='welfare_preset_team')
            team_clicks += 1
            idle_polls = 0
            # 等待 0.35s 让“全队正在使用预设御魂”Toast 或更换确认弹窗完成淡入，避开点击后立刻截空图导致慢速 OCR 错过 Toast 窗口
            time.sleep(0.35)
        task.screenshot()
        if task.appear_then_click(task.I_UI_CONFIRM, interval=0.8):
            idle_polls = 0
            time.sleep(0.35)
            task.screenshot()
        if _is_preset_toast(toast.ocr(task.device.image)):
            _return_dokan_from_records(task)
            return
        idle_polls += 1
        time.sleep(0.15)
    raise RequestHumanTakeover('无法确认福利寮预设已生效')
