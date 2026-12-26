# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
import random
from datetime import timedelta, datetime, time
from cached_property import cached_property

from module.exception import TaskEnd
from module.logger import logger
from module.atom.ocr import RuleOcr

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_hunt, page_hunt_kirin, page_shikigami_records
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.Hunt.assets import HuntAssets


class ScriptTask(GameUi, GeneralBattle, GeneralInvite, SwitchSoul, HuntAssets):
    kirin_day = True  # 不是麒麟就是阴界之门
    tomorrow_kirin_day = True  # 明天是麒麟还是阴界之门

    def run(self):
        self.con_time = self.config.hunt.hunt_time
        if not self.check_datetime():
            # 设置下次运行时间 为今天的晚上七点钟
            raise TaskEnd('Hunt')
        con = self.config.hunt.hunt_config
        if con.kirin_group_team != '-1,-1' or con.netherworld_group_team != '-1,-1':
            self.goto_page(page_shikigami_records)

            if self.kirin_day:
                if con.kirin_group_team != '-1,-1':
                    self.run_switch_soul(con.kirin_group_team)
            else:
                if con.netherworld_group_team != '-1,-1':
                    self.run_switch_soul(con.netherworld_group_team)
        if self.kirin_day:
            self.goto_page(page_hunt_kirin)
            self.kirin()
        else:
            self.goto_page(page_hunt)
            self.netherworld()
        sleep(1)

        self.plan_tomorrow_hunt()
        raise TaskEnd('Hunt')

    def check_datetime(self) -> bool:
        """
        检查日期和时间, 会设置是麒麟还是阴界之门
        :return: 符合麒麟19:00-21:00、阴界19:00-23:00的时间返回True, 否则返回False
        """
        now = datetime.now()
        day_of_week = now.weekday()
        if 0 <= day_of_week <= 3:
            self.kirin_day = True
        elif 4 <= day_of_week <= 6:
            self.kirin_day = False
        
        if 3 <= day_of_week <= 5:
            self.tomorrow_kirin_day = False
        else:
            self.tomorrow_kirin_day = True

        now = datetime.now()
        # 如果时间在可执行时间(麒麟日6:00、阴界日19:00)之前则设定时间为当天的自定义时间，返回False
        # 如果是在可执行时间则返回True
        if self.kirin_day:
            logger.info('Today is the Kirin day')
            if now.time() < time(6, 0):
                self.custom_next_run(task='Hunt', custom_time=self.con_time.kirin_time, time_delta=0)
                raise TaskEnd('Hunt')
            # 如果是麒麟日在23:00-23:59之间则设定时间为明天的自定义时间，返回False
            elif now.time() > time(23, 0):
                self.plan_tomorrow_hunt()
                raise TaskEnd('Hunt')
            else:
                return True
        else:
            logger.info('Today is the Netherworld day')
            if now.time() < time(17, 0):
                self.custom_next_run(task='Hunt', custom_time=self.con_time.netherworld_time, time_delta=0)
                raise TaskEnd('Hunt')
            # 如果是阴界日在23:00-23:59之间则设定时间为明天的自定义时间，返回False
            elif now.time() > time(23, 0):
                self.plan_tomorrow_hunt()
                raise TaskEnd('Hunt')
            else:
                return True

    def plan_tomorrow_hunt(self):
        # 安排次日狩猎战，便于复用
        if self.tomorrow_kirin_day:
            logger.info('Tomorrow is the Kirin day')
            self.custom_next_run(task='Hunt', custom_time=self.con_time.kirin_time, time_delta=1)
        else:
            logger.info('Tomorrow is the Netherworld day')
            self.custom_next_run(task='Hunt', custom_time=self.con_time.netherworld_time, time_delta=1)

    def kirin(self):
        logger.hr('kirin', 2)
        while 1:
            self.screenshot()
            if self.appear(self.I_PREPARE_HIGHLIGHT):
                break
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.9):
                continue
            if self.appear_then_click(self.I_KIRIN_CHALLAGE, interval=1.5):
                continue
            if self.appear(self.I_KIRIN_END):
                # 今日已挑战
                logger.warning('Today have already challenged the Kirin')
                self.ui_click_until_disappear(self.I_UI_BACK_YELLOW)
                return
        logger.info('Start battle')
        if getattr(self, 'hunt_quick_exit', False):
            self._quick_exit_battle('Kirin', lambda: self.appear(self.I_KIRIN_END) or self.appear(self.I_KIRIN_CHALLAGE), wait_range=(10, 22))
            return
        self.run_general_battle(
            self.config.hunt.kirin_battle_config,
            battle_key="hunt_kirin",
            exit_matcher=page_hunt_kirin,
        )

    def netherworld(self):
        logger.hr('netherworld', 2)
        nw_challenge_ocr = RuleOcr(
            roi=(260, 520, 260, 140),
            area=(260, 520, 260, 140),
            mode='Full',
            method='Default',
            keyword='挑战',
            name='nw_challenge_ocr',
        )
        nw_done_ocr = RuleOcr(
            roi=(940, 580, 300, 120),
            area=(940, 580, 300, 120),
            mode='Full',
            method='Default',
            keyword='已挑战',
            name='nw_done_ocr',
        )
        while 1:
            self.screenshot()
            if self.is_in_room(False):
                self.screenshot()
                if not self.appear(self.I_FIRE):
                    continue
                self.click_fire()
                break

            if self.appear(self.I_NW_DONE) or self.ocr_appear(nw_done_ocr):
                # 今日已挑战
                logger.warning('Today have already challenged the Netherworld')
                self.ui_click_until_disappear(self.I_UI_BACK_RED)
                return
            if self.appear_then_click(self.I_NW, interval=0.9):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.9):
                continue
            if self.appear_then_click(self.I_NW_CHALLAGE, interval=1.5):
                continue
            if self.ocr_appear_click(nw_challenge_ocr, interval=1.5):
                continue
        logger.info('Start battle')
        if getattr(self, 'hunt_quick_exit', False):
            self._quick_exit_battle('Netherworld', lambda: self.appear(self.I_NW) or self.appear(self.I_NW_DONE) or self.ocr_appear(nw_done_ocr), wait_range=(12, 48))
            return
        self.run_general_battle(
            self.config.hunt.netherworld_battle_config,
            battle_key="hunt_netherworld",
            exit_matcher=page_hunt,
        )

    def _quick_exit_battle(self, label: str, done_check, wait_range=(12, 48)):
        wait_seconds = random.uniform(*wait_range)
        confirm_ocr = RuleOcr(
            roi=(560, 340, 320, 160),
            area=(560, 340, 320, 160),
            mode='Full',
            method='Default',
            keyword='确定',
            name='hunt_exit_confirm_ocr',
        )
        # 1) 备战界面点准备，最多等 20s 进入战斗
        in_battle = False
        for _ in range(40):
            self.screenshot()
            if self.appear_then_click(self.I_PREPARE_HIGHLIGHT, interval=1.0):
                continue
            if self.appear(self.I_EXIT) or self.is_in_real_battle(False):
                in_battle = True
                break
            sleep(0.5)
        if not in_battle:
            logger.warning(f'{label} quick exit: did not confirm battle start, attempt exit')
        else:
            # 2) 随机等待出伤/1-5层完成
            logger.info(f'{label} quick exit: waiting {wait_seconds:.1f}s (range {wait_range[0]}-{wait_range[1]}s) before exit')
            sleep(wait_seconds)
        # 3) 退出战斗 -> 点确定 -> 过结算回到狩猎界面
        for _ in range(30):
            self.screenshot()
            if done_check():
                logger.info(f'{label} quick exit finished')
                return
            if self.ocr_appear_click(confirm_ocr, interval=0.8):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.8):
                continue
            if self.appear(self.I_FALSE) or self.appear(self.I_REWARD):
                self.device.click(x=640, y=360, control_name='hunt_exit_result')
                sleep(0.5)
                continue
            if self.appear(self.I_EXIT) or self.is_in_real_battle(False):
                self.device.click(x=45, y=31, control_name='hunt_exit_battle')
                sleep(0.8)
                continue
            sleep(0.5)
        logger.warning(f'{label} quick exit: did not confirm return')


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
