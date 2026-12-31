# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time

from tasks.Component.GeneralBuff.assets import GeneralBuffAssets
from module.atom.ocr import RuleOcr
from module.atom.image import RuleImage
from tasks.base_task import BaseTask
from module.logger import logger
from typing import Optional


class GeneralBuff(BaseTask, GeneralBuffAssets):

    def open_buff(self, max_swipe: int = 4, max_open_tries: int = 6) -> bool:
        """
        打开buff的总界面
        :param max_swipe: 最多上滑查找觉醒加成的次数，避免无该加成的账号死滑
        :param max_open_tries: 打开buff面板的最大点击次数
        :return: 是否已打开并定位到觉醒加成
        """
        logger.info('Open buff')
        opened = False
        for _ in range(max_open_tries):
            self.screenshot()
            if self.appear(self.I_CLOUD):
                opened = True
                break
            if self.appear_then_click(self.I_BUFF_1, interval=2):
                continue
            time.sleep(0.5)
        if not opened:
            logger.warning('Open buff panel timed out, skip buff toggle')
            return False

        check_image = self.I_AWAKE
        for attempt in range(max_swipe + 1):
            self.screenshot()
            if self.appear(check_image):
                return True
            if attempt < max_swipe:
                self.swipe(self.S_BUFF_UP, interval=2)
                time.sleep(0.8)
        logger.warning(f'Awake buff entry not found after {max_swipe} swipes, continue without failing')
        return False

    def close_buff(self, max_tries: int = 6) -> bool:
        """
        关闭buff的总界面, 但是要确保buff界面已经打开了
        :return: 是否确认已关闭
        """
        logger.info('Close buff')
        for _ in range(max_tries):
            self.screenshot()
            if not self.appear(self.I_CLOUD):
                return True
            if self.appear_then_click(self.I_BUFF_1, interval=2):
                continue
            time.sleep(0.5)
        logger.warning('Close buff panel timed out')
        return False

    def get_area(self, buff: RuleOcr) -> Optional[tuple[int, int, int, int]]:
        """
        获取要点击的开关buff的区域
        :param cls:
        :param image:
        :param buff:
        :return:  如果没有就返回None
        """
        # 防止邀请框挡住BUFF框架
        self.reject_invite()
        self.screenshot()
        result_list = buff.detect_and_ocr(self.device.image)
        area = None
        for result in result_list:
            if result.ocr_text == buff.keyword:
                area = (buff.roi[0] + result.box[0, 0], buff.roi[1] + result.box[0, 1],
                        result.box[1, 0] - result.box[0,0], result.box[2, 1] - result.box[0,1])
                break
        if area is None:
            return None
        # 开始的x坐标就是文字的右边
        start_x = area[0] + area[2] + 10  # 10是文字和开关之间的间隔
        start_y = area[1] - 10
        width = 80  # 开关的宽度 80够了
        height = 45
        return int(start_x), int(start_y), int(width), int(height)

    def set_switch_area(self, area):
        """
        设置开关的区域
        :param area:
        :return:
        """
        self.I_OPEN_YELLOW.roi_back = list(area)  # 动态设置roi
        self.I_CLOSE_RED.roi_back = list(area)

    def gold_50(self, is_open: bool = True) -> bool:
        """
        金币50buff
        :param is_open: 是否打开
        :return: 识别到且操作成功True
        """
        logger.info('Gold 50 buff')
        self.screenshot()
        area = self.get_area(self.O_GOLD_50)
        if not area:
            logger.warning('No gold 50 buff')
            return False
        self.set_switch_area(area)
        if is_open:
            logger.info('Start open gold50 buff')
            self.ui_click(self.I_CLOSE_RED, self.I_OPEN_YELLOW, interval=1)
            return True
        logger.info('Start close gold50 buff')
        self.ui_click(self.I_OPEN_YELLOW, self.I_CLOSE_RED, interval=1)
        return True

    def gold_100(self, is_open: bool = True) -> bool:
        """
        金币100buff
        :param is_open: 是否打开
        :return:
        """
        logger.info('Gold 100 buff')
        self.screenshot()
        area = self.get_area(self.O_GOLD_100)
        if not area:
            logger.warning('No gold 100 buff')
            return False
        self.set_switch_area(area)
        if is_open:
            logger.info('Start open gold100 buff')
            self.ui_click(self.I_CLOSE_RED, self.I_OPEN_YELLOW, interval=1)
            return True
        logger.info('Start close gold100 buff')
        self.ui_click(self.I_OPEN_YELLOW, self.I_CLOSE_RED, interval=1)
        return True

    def exp_50(self, is_open: bool = True) -> bool:
        """
        经验50buff
        :param is_open: 是否打开
        :return:
        """
        logger.info('Exp 50 buff')
        max_swipe = 2
        while True:
            self.screenshot()
            if max_swipe <= 0:
                logger.warning('No exp 50 buff')
                return False
            area = self.get_area(self.O_EXP_50)
            if area:
                self.set_switch_area(area)
            if not area or (not self.appear(self.I_CLOSE_RED) and not self.appear(self.I_OPEN_YELLOW)):
                self.device.swipe(p2=(530, 240), p1=(580, 320))
                max_swipe -= 1
                time.sleep(1)
                continue
            break
        if is_open:
            logger.info('Start open exp50 buff')
            self.ui_click(self.I_CLOSE_RED, self.I_OPEN_YELLOW, interval=1)
            return True
        logger.info('Start close exp50 buff')
        self.ui_click(self.I_OPEN_YELLOW, self.I_CLOSE_RED, interval=1)
        return True

    def exp_100(self, is_open: bool = True) -> bool:
        """
        经验100buff
        :param is_open: 是否打开
        :return:
        """
        logger.info('Exp 100 buff')
        max_swipe = 2
        while True:
            if max_swipe <= 0:
                logger.warning('No exp 100 buff')
                return False
            self.screenshot()
            area = self.get_area(self.O_EXP_100)
            if area:
                self.set_switch_area(area)
            if not area or (not self.appear(self.I_CLOSE_RED) and not self.appear(self.I_OPEN_YELLOW)):
                self.device.swipe(p2=(530, 240), p1=(580, 320))
                max_swipe -= 1
                time.sleep(1)
                continue
            break
        if is_open:
            logger.info('Start open exp100 buff')
            self.ui_click(self.I_CLOSE_RED, self.I_OPEN_YELLOW, interval=1)
            return True
        logger.info('Start close exp100 buff')
        self.ui_click(self.I_OPEN_YELLOW, self.I_CLOSE_RED, interval=1)
        return True

    def get_area_image(self, target: RuleImage) -> Optional[tuple[int, int, int, int]]:
        """
        获取觉醒加成或者是御魂加成所要点击的区域
        因为实在的图片比ocr快
        :param image:
        :param target:
        :return:
        """
        self.reject_invite()
        self.screenshot()

        if not self.appear(target):
            logger.warning(f'No {target.name} buff')
            return None
        start_x = int(target.roi_front[0] + 390)
        start_y = int(target.roi_front[1])
        width = 80
        height = int(target.roi_front[3])
        return start_x, start_y, width, height

    def _toggle_switch(self, name: str, is_open: bool, max_tries: int = 3) -> bool:
        """有限重试切换加成开关，兼容新号开服 buff 锁定或无常规开关的情况。"""
        click_img = self.I_CLOSE_RED if is_open else self.I_OPEN_YELLOW
        stop_img = self.I_OPEN_YELLOW if is_open else self.I_CLOSE_RED
        action = 'open' if is_open else 'close'
        logger.info(f'Start {action} {name} buff')
        clicked = 0
        for _ in range(max_tries):
            self.screenshot()
            if self.appear(stop_img):
                return True
            if self.appear_then_click(click_img, interval=1):
                clicked += 1
                time.sleep(0.8)
                continue
            # 既非红开关也非黄开关：可能被新号开服 buff 替代/锁定
            logger.warning(f'{name} buff switch not found or locked by server-open buff, skip')
            return False
        self.screenshot()
        if self.appear(stop_img):
            return True
        logger.warning(f'{name} buff switch unchanged after {clicked} clicks (may be locked), skip')
        return False

    def awake(self, is_open: bool = True):
        """
        觉醒buff
        :param is_open: 是否打开
        :return:
        """
        logger.info('Awake buff')
        self.screenshot()
        area = self.get_area_image(self.I_AWAKE)
        if not area:
            logger.warning('No awake buff')
            return None
        self.set_switch_area(area)
        return self._toggle_switch('awake', is_open)

    def soul(self, is_open: bool = True):
        """
        御魂buff
        :param is_open: 是否打开
        :return:
        """
        logger.info('Soul buff')
        self.screenshot()
        area = self.get_area_image(self.I_SOUL)
        if not area:
            logger.warning('No soul buff')
            return None
        self.set_switch_area(area)
        return self._toggle_switch('soul', is_open)

    def reject_invite(self):
        from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as gia
        while 1:
            self.screenshot()
            if not (self.appear(gia.I_I_REJECT_1) or self.appear(gia.I_I_REJECT_2) or self.appear(gia.I_I_REJECT_3)):
                break
            if self.appear(gia.I_I_REJECT_3):
                self.click(gia.I_I_REJECT_3, 6)
                continue
            if self.appear(gia.I_I_REJECT_2):
                self.click(gia.I_I_REJECT_2, 6)
                continue
            if self.appear(gia.I_I_REJECT_1):
                self.click(gia.I_I_REJECT_1, 6)
                continue


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('日常2')
    d = Device(c)
    t = GeneralBuff(c, d)

    t.awake(is_open=True)
