# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from typing import Union

import numpy as np

from module.atom.click import RuleClick
from module.atom.long_click import RuleLongClick
from module.atom.ocr import RuleOcr
from module.atom.swipe import RuleSwipe
from module.base.timer import Timer
from module.exception import GameStuckError
from tasks.base_task import BaseTask
from tasks.Component.SwitchSoul.assets import SwitchSoulAssets
from module.logger import logger


def switch_parser(switch_str: str) -> tuple:
    switch_list = switch_str.split(',')
    if len(switch_list) != 2:
        raise ValueError('Switch_str must be 2 length')
    return int(switch_list[0]), int(switch_list[1])


class SwitchSoul(BaseTask, SwitchSoulAssets):
    # 缩短单次滑动后增加次数上限，保持长列表的搜索覆盖范围。
    MAX_SOUL_GROUP_SWIPES = 24
    MAX_SOUL_TEAM_SWIPES = 80
    SOUL_LIST_SETTLE_DELAY = 0.8
    SOUL_LIST_FRAME_INTERVAL = 0.35
    SOUL_LIST_MAX_FRAMES = 15
    SOUL_LIST_OCR_ATTEMPTS = 3

    def run_switch_soul(self, target: tuple | list[tuple] | str):
        """
        保证在式神录的界面
        :return:
        """
        self._last_quick_loadout = None
        if isinstance(target, str):
            try:
                target = switch_parser(target)
            except ValueError:
                logger.error('Switch soul config error')
                return
        self.click_preset()
        self.switch_souls(target)

    def click_preset(self) -> None:
        """
        点击预设
        :return:
        """
        while 1:
            self.screenshot()
            if self.appear(self.I_SOU_SWITCH_1):
                break
            if self.appear(self.I_SOU_SWITCH_2):
                break
            if self.appear(self.I_SOU_SWITCH_3):
                break
            if self.appear(self.I_SOU_SWITCH_4):
                break
            if self.appear(self.I_SOU_TEAM_PRESENT):
                break
            if self.appear_then_click(self.I_SOUL_PRESET, interval=2):
                continue
        logger.info('Click preset in switch soul')

    def switch_soul_one(self, group: int, team: int) -> None:
        """
        设置一个队伍的预设御魂
        :param group: 只能是[1-7]
        :param team: 只能是[1-4]
        :return:
        """

        def get_group_assets(group: int) -> tuple:
            match = {
                1: tuple([self.C_SOU_GROUP_1, self.I_SOU_CHECK_GROUP_1]),
                2: tuple([self.C_SOU_GROUP_2, self.I_SOU_CHECK_GROUP_2]),
                3: tuple([self.C_SOU_GROUP_3, self.I_SOU_CHECK_GROUP_3]),
                4: tuple([self.C_SOU_GROUP_4, self.I_SOU_CHECK_GROUP_4]),
                5: tuple([self.C_SOU_GROUP_5, self.I_SOU_CHECK_GROUP_5]),
                6: tuple([self.C_SOU_GROUP_6, self.I_SOU_CHECK_GROUP_6]),
                7: tuple([self.C_SOU_GROUP_7, self.I_SOU_CHECK_GROUP_7]),
            }
            return match[group]

        def get_team_asset(team: int):
            match = {
                1: self.I_SOU_SWITCH_1,
                2: self.I_SOU_SWITCH_2,
                3: self.I_SOU_SWITCH_3,
                4: self.I_SOU_SWITCH_4,
            }
            return match[team]

        if group < 1 or group > 7:
            raise ValueError('Switch soul_one group must be in [1-7]')
        if team < 1 or team > 4:
            raise ValueError('Switch soul_one team must be in [1-4]')
        # 预设界面默认置顶，1~7 分组直接可见，无需先向上滑动
        # 这一步是选择组
        target_click, target_check = get_group_assets(group)
        # while 1:
        #     self.screenshot()
        #     if self.click(target_click, interval=1):
        #         continue
        #     if self.appear(target_check):
        #         break
        # 2023.8.5 修改为无反馈的点击切换
        for i in range(2):
            self.click(target_click)
            sleep(0.5)
        # 点击队伍
        target_team = get_team_asset(team)
        clicked = False
        for i in range(3):
            sleep(0.8)
            self.screenshot()
            if self.appear(self.I_UI_CONFIRM):
                while 1:
                    self.click(self.I_UI_CONFIRM, 3)
                    self.screenshot()
                    if self.appear_then_click(self.I_UI_CONFIRM, interval=3):
                        continue
                    if not self.appear(self.I_UI_CONFIRM):
                        break
                continue
            if not clicked and self.appear_then_click(target_team, interval=0.5):
                clicked = True
        if not clicked:
            logger.warning(f'Click team {team} failed in group {group}')
        # 兜底若还出现确认按钮则点击
        self.ui_click_until_disappear(self.I_UI_CONFIRM)
        logger.info(f'Switch soul_one group {group} team {team}')

    def switch_souls(self, target: tuple or list[tuple]) -> None:
        """
        切换御魂
        :param target: [(1, 1), (2, 2), (3, 3), (4, 4)]  或者是单独的一个元组(4, 4) 第一个是组, 第二个是队伍
        :return:
        """
        if isinstance(target, tuple):
            target = [target]
        for group, team in target:
            group = int(group)
            team = int(team)
            self.switch_soul_one(group, team)

    def exit_shikigami_records(self) -> None:
        """
        退出式神录的界面
        :return:
        """
        while 1:
            self.screenshot()
            if not self.appear(self.I_SOU_CHECK_IN):
                break
            if self.appear_then_click(self.I_RECORD_SOUL_BACK, interval=3.5):
                continue
        logger.info('Exit shikigami records')

    def run_switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        if isinstance(groupName, str) and isinstance(teamName, str):
            self._last_quick_loadout = None
            self.click_preset()
            self.switch_soul_by_name(groupName, teamName)

    @staticmethod
    def _soul_name_position(ocr: RuleOcr, results, name: str | None) -> tuple[int, int] | None:
        for result in results:
            if result.ocr_text == name:
                x = ocr.roi[0] + round(float(result.box[:, 0].mean()))
                y = ocr.roi[1] + round(float(result.box[:, 1].mean()))
                return x, y
        return None

    @staticmethod
    def _soul_list_images_equal(previous: np.ndarray, current: np.ndarray) -> bool:
        """容忍少量渲染噪声，按原坐标比较文字区域，避免 OCR 抖动影响边界判断。"""
        if previous.shape != current.shape or not current.size:
            return False
        difference = np.abs(previous.astype(np.int16) - current.astype(np.int16))
        changed = np.max(difference, axis=2) > 20 if difference.ndim == 3 else difference > 20
        return bool(np.mean(changed) <= 0.01)

    def _read_stable_soul_list(
        self, ocr: RuleOcr, name: str | None,
    ) -> tuple[tuple[int, int] | None, np.ndarray | None]:
        """连续两次帧间比较稳定后识别，初次及滑动后均最多识别三帧。"""
        previous = None
        stable_frames = 0
        attempts = 0
        x, y, width, height = ocr.roi
        for index in range(self.SOUL_LIST_MAX_FRAMES):
            if index:
                sleep(self.SOUL_LIST_FRAME_INTERVAL)
            self.screenshot()
            current = self.device.image[y:y + height, x:x + width].copy()
            if previous is not None and self._soul_list_images_equal(previous, current):
                stable_frames += 1
            else:
                stable_frames = 0
            previous = current
            if stable_frames < 2:
                continue
            if name is None:
                return None, current
            results = ocr.detect_and_ocr(self.device.image, logDisplay=False)
            attempts += 1
            logger.debug(f'Soul list {ocr.name} OCR {attempts}: {[r.ocr_text for r in results]}')
            position = self._soul_name_position(ocr, results, name)
            if position is not None or attempts >= self.SOUL_LIST_OCR_ATTEMPTS:
                return position, current
        return None, None

    def _scan_soul_list(
        self, ocr: RuleOcr, swipe: RuleSwipe, max_swipes: int, name: str | None = None,
    ) -> tuple[int, int] | None:
        """稳定后多帧识别；连续两次滑动未移动列表时停止该方向搜索。"""
        previous = None
        stationary_swipes = 0
        for index in range(max_swipes + 1):
            sleep(self.SOUL_LIST_SETTLE_DELAY)
            position, current = self._read_stable_soul_list(ocr, name)
            if position is not None:
                return position
            if current is None:
                raise GameStuckError(f'Soul list did not stabilize: {ocr.name}')
            if previous is not None:
                if self._soul_list_images_equal(previous, current):
                    stationary_swipes += 1
                else:
                    stationary_swipes = 0
                    # 只有确认列表移动才清除此滑动的历史，不清除其他操作的保护。
                    self.device.click_record_remove(swipe.name)
            if stationary_swipes >= 2 or index == max_swipes:
                break
            previous = current
            self.swipe(swipe)
        return None

    def _find_ocr_item_with_swipe(self, ocr_rule, target_name: str, first_swipe, second_swipe,
                                  max_swipes_per_dir: int = 8) -> bool:
        """兼容入口：按稳定帧 + 像素触底检测双向查找目标名称。"""
        pos = self._scan_soul_list(
            ocr_rule, first_swipe, max_swipes_per_dir, target_name,
        ) or self._scan_soul_list(
            ocr_rule, second_swipe, max_swipes_per_dir, target_name,
        )
        return pos is not None

    def switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        logger.hr('Switch soul by name')
        group_ocr = self.O_SS_GROUP_NAME
        group_position = self._scan_soul_list(
            group_ocr, self.S_SS_GROUP_SWIPE_DOWN, self.MAX_SOUL_GROUP_SWIPES, groupName,
        ) or self._scan_soul_list(
            group_ocr, self.S_SS_GROUP_SWIPE_UP, self.MAX_SOUL_GROUP_SWIPES, groupName,
        )
        if group_position is None:
            logger.warning(f'Switch soul group not found: {groupName}')
            return False
        logger.info('Locate target group')
        self.device.click(*group_position, control_name=group_ocr.name)
        logger.info(f'Select group {groupName}')
        sleep(0.6)

        team_ocr = self.O_SS_TEAM_NAME
        team_position = self._scan_soul_list(
            team_ocr, self.S_SS_TEAM_SWIPE_UP, self.MAX_SOUL_TEAM_SWIPES, teamName,
        ) or self._scan_soul_list(
            team_ocr, self.S_SS_TEAM_SWIPE_DOWN, self.MAX_SOUL_TEAM_SWIPES, teamName,
        )
        if team_position is None:
            logger.warning(f'Switch soul team not found in {groupName}: {teamName}')
            return False
        logger.info('Locate target team')

        logger.info(f'Select team {teamName}')
        x, _ = self.I_SOU_CLICK_PRESENT.coord()
        self.device.click(x=x, y=team_position[1], control_name=team_ocr.name)
        clicks = 1
        retry = Timer(1.5).start()
        timeout = Timer(8).start()
        while clicks < 4 and not timeout.reached():
            self.screenshot()
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.8):
                continue
            if retry.reached_and_reset():
                results = team_ocr.detect_and_ocr(self.device.image, logDisplay=False)
                position = self._soul_name_position(team_ocr, results, teamName)
                if position is not None:
                    self.device.click(x=x, y=position[1], control_name=team_ocr.name)
                    clicks += 1
        self.ui_click_until_disappear(self.I_UI_CONFIRM, timeout=4)
        logger.info(f'Switch soul_one group {groupName} team {teamName}')
        return True

    def ocr_appear_click_by_rule(self,
                                 target: RuleOcr,
                                 action: Union[RuleClick, RuleLongClick] = None,
                                 interval: float = None,
                                 duration: float = None) -> bool:
        """
        ocr识别目标，如果目标存在，则触发动作
        :param target:
        :param action:
        :param interval:
        :param duration:
        :return:
        """
        appear = self.ocr_appear(target, interval)

        if not appear:
            return False

        x1, y1 = target.coord()
        x, y = action.coord()

        self.device.click(x=x, y=y1, control_name=target.name)
        return True


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    s = SwitchSoul(c, d)

    s.click_preset()
    # s.switch_soul_one(4, 1)
    # s.switch_soul_by_name('契灵', '茨球')
    s.switch_soul_by_name('默认分组', '队伍5')
