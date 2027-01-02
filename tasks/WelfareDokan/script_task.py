"""福利寮专用流程，继承安卓道馆的设备操作、退战和普通导航。"""
import re
from datetime import datetime, timedelta
from time import sleep

import cv2
import numpy as np

from module.base.timer import Timer
from module.exception import RequestHumanTakeover, TaskEnd
from module.logger import logger
from tasks.Component.config_base import Time
from tasks.Dokan import page as pages
from tasks.Dokan.exception import DokanFinishedError, DokanAbandonPendingError
from tasks.Dokan.script_task import ScriptTask as DokanScriptTask, position_offset
from tasks.WelfareDokan.welfare_flow import run_welfare


class ScriptTask(DokanScriptTask):
    def _default_detect_categories(self) -> set[str]:
        """福利寮复用 Dokan 的页面定义，默认页面识别必须包含 dokan 分类。"""
        categories = super()._default_detect_categories()
        categories.add('dokan')
        return categories

    def run(self):
        self.before_run()
        self.conf = self.config.model.welfare_dokan
        run_welfare(self)
        raise TaskEnd

    def run_on_dokan(self):
        """道馆页面逻辑处理"""
        self.prepare_appear_cache([
            self.I_RYOU_DOKAN_GATHERING,
            self.I_RYOU_DOKAN_MASTER_BATTLE,
            self.I_RYOU_DOKAN_START_CHALLENGE,
            self.I_RYOU_DOKAN_CD,
            self.I_RYOU_DOKAN_ABANDONED_TOPPA_ABANDONED,
            self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY,
            self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN,
            self.I_RYOU_DOKAN_TODAY_ATTACK_COUNT,
            self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE,
            self.I_RYOU_DOKAN_TOPPA_RANK,
            self.I_DOKAN_BOSS_WAITING
        ])
        self.device.stuck_record_clear()
        if self.appear(self.I_DOKAN_BOSS_WAITING) or self.appear(self.I_RYOU_DOKAN_MASTER_BATTLE):  # 馆主战标识
            self.dokan_owner_battle = True
        has_top_popup = (
            self.appear(self.I_RYOU_DOKAN_TOPPA_RANK)
            or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY)
            or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN)
            or self.appear(self.I_RYOU_DOKAN_ABANDONED_TOPPA_ABANDONED)
            or self.appear(self.I_RYOU_DOKAN_TODAY_ATTACK_COUNT)
            or self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE)
        )
        is_gathering = self.appear(self.I_RYOU_DOKAN_GATHERING) or (
            not has_top_popup
            and not self.dokan_owner_battle
            and self.appear(self.I_RYOU_DOKAN_START_CHALLENGE)
            and self._is_challenge_button_gray()
        )
        if is_gathering:  # 正在集结（含右下角挑战鼓面呈灰色不可点击态）
            logger.debug("Dokan is gathering...")
            self.switch_priority()  # 选择优先级
            self.switch_soul_in_dokan('member')  # 切换馆员御魂
            self.device.click_record_clear()
            return
        if (
            not has_top_popup
            and not self.appear(self.I_DOKAN_BOSS_WAITING)
            and self.appear(self.I_RYOU_DOKAN_START_CHALLENGE)
            and not self._is_challenge_button_gray()
        ):  # 可挑战（金黄色高亮鼓面）
            if self.dokan_owner_battle:  # 馆主战
                count = self.conf.attack_count_config.attack_dokan_master_count()
                if (count - (1 if self.first_master_killed else 0)) > 0:
                    logger.info("Start owner battle")
                    self.switch_soul_in_dokan('owner')
                    if self.click_until_in_battle():
                        self.run_dokan_battle(self.conf.dokan_owner_battle_conf, battle_key='dokan_owner')
                # 有权限且当前道馆突破 不再打馆主,直接放弃突破
                elif self.conf.dokan_config.try_start_dokan:
                    self.abandoned_toppa()
            else:  # 馆员战
                self.switch_soul_in_dokan('member')  # 防止进来晚了没有识别到集结导致错过切换御魂
                if self.click_until_in_battle():
                    self.run_dokan_battle(self.conf.dokan_member_battle_conf, battle_key='dokan_member')
            return
        if not self.appear(self.I_DOKAN_BOSS_WAITING) and self.appear(self.I_RYOU_DOKAN_CD):  # 可观战
            self.device.click_record_clear()
            self.start_cheering()
            return
        if self.appear(self.I_RYOU_DOKAN_TOPPA_RANK):
            self.click(self.C_DOKAN_TOPPA_RANK_CLOSE_AREA, interval=1.0)
            return
        if self.appear_then_click(self.I_RYOU_DOKAN_ABANDONED_TOPPA_ABANDONED, interval=2):  # 放弃突破
            return
        if (
            self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY, interval=2)
            or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN, interval=2)
        ):  # 投票
            # 每天打一次的直接选择保留赏金；
            # 打两次的，有再战选项时优先选择继续挑战，第二次无再战选项时兜底点保留赏金
            if self.conf.attack_count_config.daily_attack_count == 2 \
                    and self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN):
                logger.info("Dokan challenge failed: select battle again for round 2")
                self.ui_click_until_disappear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN)
            elif self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY):
                logger.info("Dokan challenge failed: vote for keep the awards")
                self.ui_click_until_disappear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY)
            return
        if self.appear(self.I_RYOU_DOKAN_TODAY_ATTACK_COUNT) or self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE):
            remaining = self.update_remain_attack_count()  # 更新配置
            if remaining not in (0, 1, 2):
                raise RequestHumanTakeover('无法确认道馆结束后的剩余挑战次数')
            min_stop_count = 2 - self.conf.attack_count_config.daily_attack_count
            if (
                self.conf.dokan_config.try_start_dokan
                and remaining > min_stop_count
                and not self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE)
            ):
                logger.info(
                    f"Dokan round ended with remaining={remaining}, "
                    "return to dokan map for the second round"
                )
                self.dokan_owner_battle = False
                self.first_master_killed = False
                self.found_dokan_cnt = 0
                self.goto_page(pages.page_dokan_map)
                return
            logger.info("Dokan challenge finished, exit Dokan")
            raise DokanFinishedError

    def run_on_battle(self):
        """战斗页兜底分支：馆主战走馆主逻辑，馆员战强制回到福利寮 _battle 流程。"""
        if self.appear(self.I_RYOU_DOKAN_BATTLE_MASTER_FIRST) or \
                self.appear(self.I_RYOU_DOKAN_BATTLE_MASTER_SECOND):
            self.dokan_owner_battle = True
            self.first_master_killed = self.appear(self.I_RYOU_DOKAN_BATTLE_MASTER_SECOND)
            self.run_dokan_battle(self.conf.dokan_owner_battle_conf, battle_key='dokan_owner')
            return
        from tasks.WelfareDokan.welfare_flow import _battle
        _battle(self)

    def update_remain_attack_count(self) -> int:
        """
        根据道馆地图界面或打完道馆后的寮境界面，更新福利寮自身的剩余挑战次数配置。
        """
        self.screenshot()
        if self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_ZERO) or self.appear(
                self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_DONE):
            logger.info("I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_ZERO/DONE found")
            count = 0
        elif self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_ONE):
            logger.info("I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_ONE found")
            count = 1
        elif self.appear(self.I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_TWO):
            logger.info("I_RYOU_DOKAN_REMAIN_ATTACK_COUNT_TWO found")
            count = 2
        else:
            logger.info("dont find REMAIN_ATTACK_COUNT PIC")
            count = -1
        self.config.welfare_dokan.attack_count_config.set_attack_count(count, self.config.save)
        return count

    def run_dokan_battle(self, config, battle_key):
        if battle_key != 'dokan_owner':
            from tasks.WelfareDokan.welfare_flow import _battle
            _battle(self)
        else:
            self.run_general_battle(config, battle_key=battle_key)

    def _read_people(self):
        if not self.appear(self.I_CENTER_POINT_PEOPLE_NUMBER):
            return None
        rule = self.O_DOKAN_CENTER_PEOPLE_NUMBER
        original_roi = rule.roi
        try:
            rule.roi = position_offset(self.I_CENTER_POINT_PEOPLE_NUMBER.roi_front, (0, 0, 0, 30))
            match = re.search(r'(\d+)', rule.detect_text(self.device.image))
        finally:
            rule.roi = original_roi
        return int(match.group()) if match else None

    def _select_row(self, item):
        self.screenshot()
        for _ in range(5):
            if not self.appear(self.I_CENTER_CHALLENGE):
                break
            self.click(self.C_DOKAN_CANCEL_SELECT_DOKAN, interval=1.5)
            self.wait_animate_stable(self.C_DOKAN_CANCEL_SELECT_DOKAN_CHECK_ANIMATE, interval=0.5, timeout=1.5)
            self.screenshot()
        else:
            return None
        if not self.is_welfare_dokan(item):
            return None
        point = self.I_RIGHTPAD_POINT_BOUNTY
        original_roi = point.roi_back
        try:
            point.roi_back = position_offset(item, (-10, -10, 20, 20))
            if not self.ui_click_until_appear_or_timeout(point, self.I_CENTER_CHALLENGE, interval=1.5, timeout=8):
                return None
            self.screenshot()
            return self._read_people()
        finally:
            point.roi_back = original_roi

    def _select_best_welfare(self):
        self.screenshot()
        rows = self.get_welfare_icon_rows()
        if not rows:
            return False
        minimum = self.conf.dokan_config.min_people_num
        minimum = minimum if minimum > 0 else 130
        best, maximum = None, 0
        for item in self.find_all_element(self.I_RIGHTPAD_POINT_BOUNTY, (0, 0, 0, 50)):
            if not self.is_welfare_dokan(item, rows):
                continue
            people = self._select_row(item)
            if people is not None and people >= minimum and people > maximum:
                best, maximum = item, people
        if best is None:
            return False
        # 重选后必须再次读到同样的人数，避免列表刷新后误挑战。
        return (self._select_row(best) == maximum and self.appear(self.I_CENTER_CHALLENGE)
                and self.is_welfare_dokan(best))

    def find_dokan(self):
        self.found_dokan_cnt += 1
        limit = max(0, self.conf.dokan_config.find_dokan_refresh_count)
        for refresh in range(limit + 1):
            if refresh:
                self.ui_click(self.C_DOKAN_REFRESH, self.I_REFRESH_ENSURE, interval=1)
                self.ui_click_until_disappear(self.I_REFRESH_ENSURE, interval=1)
            sleep(3)
            for swipe in range(16):
                if self._select_best_welfare():
                    self.ui_click(self.I_CENTER_CHALLENGE, self.I_CHALLENGE_ENSURE, interval=1)
                    self.ui_click_until_disappear(self.I_CHALLENGE_ENSURE, interval=1)
                    if not self._confirm_dokan_selected():
                        raise RequestHumanTakeover('福利寮挑战结果不明，请核对剩余次数')
                    self.conf.attack_count_config.del_attack_count(1, self.config.save)
                    return True
                if swipe == 15:
                    break
                previous = self._dokan_list_crop(self.device.image)
                self.device.click_record_remove(self.S_DOKAN_LIST_UP.name)
                self.swipe(self.S_DOKAN_LIST_UP)
                sleep(3)
                self.screenshot()
                if self._is_dokan_list_at_bottom(previous, self._dokan_list_crop(self.device.image)):
                    break
        return False

    def _confirm_dokan_selected(self, timeout: float = 6.0) -> bool:
        """确认点击挑战确认后道馆真正选定或已进入寮境，防止被其他寮抢开时误判成功。"""
        confirm_timer = Timer(timeout).start()
        while not confirm_timer.reached():
            self.screenshot()
            if (
                self.appear(self.I_RYOU_DOKAN_CHECK)
                or self.appear(self.I_RYOU_DOKAN_CENTER_TOP)
                or self.appear(self.I_RYOU_DOKAN_FOUND_DOKAN)
            ):
                return True
            sleep(0.5)
        return False

    @staticmethod
    def _dokan_list_crop(image):
        """截取右侧道馆列表区域用于滑动到底部前后帧比对。"""
        if not isinstance(image, np.ndarray) or image.ndim < 2:
            return None
        if image.shape[0] < 600 or image.shape[1] < 1254:
            return None
        return image[60:600, 1084:1254].copy()

    @staticmethod
    def _is_dokan_list_at_bottom(prev_crop, curr_crop) -> bool:
        """滑动前后右侧列表区域几乎无变化时，判定已到达列表底部。"""
        if prev_crop is None or curr_crop is None or prev_crop.shape != curr_crop.shape:
            return False
        mean_diff = float(np.mean(np.abs(curr_crop.astype(np.int16) - prev_crop.astype(np.int16))))
        if mean_diff <= 3.0:
            return True
        if prev_crop.std() >= 1.0 and curr_crop.std() >= 1.0:
            score = float(cv2.matchTemplate(curr_crop, prev_crop, cv2.TM_CCOEFF_NORMED)[0][0])
            return score >= 0.98
        return False

    def find_all_element(self, item, offset: tuple) -> list[tuple[int, int, int, int]]:
        """
        NOTE: 仅适配查找道馆列表
        使用 match_all 查找右侧道馆列表中所有匹配项并按从上到下顺序去重返回，
        避免单次 minMaxLoc 先命中下方高分项后直接跳过上方条目。
        """
        matches = item.match_all(self.device.image, roi=item.roi_back)
        if not matches:
            return []
        clusters = []
        for score, x, y, w, h in sorted(matches, key=lambda m: m[2]):
            box = (int(round(x)), int(round(y)), int(round(w)), int(round(h)))
            if not clusters or abs(box[1] - clusters[-1][1][1]) > 25:
                clusters.append((score, box))
            elif score > clusters[-1][0]:
                clusters[-1] = (score, box)
        return [box for _, box in clusters]

    def get_welfare_icon_rows(self) -> list[int]:
        """返回当前道馆列表中鑫字图标的稳定行坐标。"""
        # 先用资产默认阈值(0.8)匹配
        matches = self.I_RYOU_DOKAN_WELFARE_GUILD.match_all(
            self.device.image, roi=(1084, 19, 175, 581)
        )
        # 如果默认阈值未匹配到，降低到0.7再试一次
        if not matches:
            matches = self.I_RYOU_DOKAN_WELFARE_GUILD.match_all(
                self.device.image, roi=(1084, 19, 175, 581), threshold=0.7
            )
            if matches:
                logger.warning(f'鑫字图标在默认阈值(0.8)下未匹配，降低到0.7后匹配到 {len(matches)} 个')
        if not matches:
            logger.warning('鑫字图标在降低阈值(0.7)后仍未匹配到任何结果，可能需要更新素材')
        else:
            logger.info(f'鑫字图标匹配结果: {len(matches)} 个, raw={matches}')
        rows = []
        for match in sorted(matches, key=lambda item: item[2]):
            y = int(round(match[2]))
            if not rows or abs(y - rows[-1]) > 8:
                rows.append(y)
            else:
                rows[-1] = (rows[-1] + y) // 2
        return rows

    def is_welfare_dokan(self, item: tuple, icon_rows: list[int] = None) -> bool:
        """按图标与赏金行的固定偏移判断福利寮，避免受文字行抖动影响。"""
        _, y, _, _ = item
        if icon_rows is None:
            icon_rows = self.get_welfare_icon_rows()
        if not icon_rows:
            logger.info(f"welfare icon not found for item y={y}")
            return False
        expected_icon_y = y - 56
        nearest_distance = min(abs(icon_y - expected_icon_y) for icon_y in icon_rows)
        logger.info(
            f"welfare icon rows={icon_rows}, target_y={y}, expected_icon_y={expected_icon_y}, "
            f"distance={nearest_distance}"
        )
        return nearest_distance <= 20

    def abandoned_toppa(self):
        if not self.appear(self.I_DOKAN_ABANDONED_TOPPA):
            return

        def _has_abandon_overlay() -> bool:
            return (
                self.appear(self.I_DOKAN_ABANDONED_TOPPA_ENSURE)
                or self.appear(self.I_DOKAN_ABANDONED_TOPPA_TITLE)
                or self.appear(self.I_RYOU_DOKAN_TOPPA_RANK)
                or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY)
                or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN)
            )

        logger.info("Dokan: submit abandon toppa")
        submit_timer = Timer(6).start()
        while not submit_timer.reached():
            self.screenshot()
            if _has_abandon_overlay():
                break
            self.appear_then_click(self.I_DOKAN_ABANDONED_TOPPA, interval=1.2)
            sleep(0.4)
        else:
            self.screenshot()
            if not _has_abandon_overlay():
                logger.warning("Dokan abandon confirmation dialog did not appear")
                raise DokanAbandonPendingError(submitted=False)

        if self.appear(self.I_DOKAN_ABANDONED_TOPPA_ENSURE):
            self.appear_then_click(self.I_DOKAN_ABANDONED_TOPPA_ENSURE)
            sleep(1)

        wait_timer = Timer(12).start()
        rank_closed = False
        vote_submitted = False
        keep_bounty_clicked = False
        while not wait_timer.reached():
            self.screenshot()

            if self.appear(self.I_RYOU_DOKAN_TOPPA_RANK):
                logger.info("Dokan: abandon result appeared, close rank popup")
                close_timer = Timer(5).start()
                for _ in range(5):
                    if close_timer.reached():
                        break
                    self.click(self.C_DOKAN_TOPPA_RANK_CLOSE_AREA, interval=1)
                    self.screenshot()
                    if not self.appear(self.I_RYOU_DOKAN_TOPPA_RANK):
                        break
                if self.appear(self.I_RYOU_DOKAN_TOPPA_RANK):
                    raise DokanAbandonPendingError
                rank_closed = True
                continue

            if self.appear(self.I_DOKAN_ABANDONED_TOPPA_TITLE):
                if self.appear_then_click(self.I_RYOU_DOKAN_ABANDONED_TOPPA_ABANDONED, interval=1):
                    vote_submitted = True
                    logger.info("Dokan: abandon vote submitted")
                sleep(0.5)
                continue

            if (
                self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY)
                or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN)
            ):
                if self.conf.attack_count_config.daily_attack_count == 2 \
                        and self.appear_then_click(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN, interval=1):
                    vote_submitted = True
                    logger.info('道馆放弃突破后已尝试选择再战')
                elif self.appear_then_click(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY, interval=1):
                    keep_bounty_clicked = True
                    logger.info("Dokan: keep bounty selected")
                sleep(0.5)
                continue

            if self.appear(self.I_DOKAN_ABANDONED_TOPPA_ENSURE):
                self.appear_then_click(self.I_DOKAN_ABANDONED_TOPPA_ENSURE, interval=1)
                continue

            if rank_closed or vote_submitted or keep_bounty_clicked:
                break

            sleep(0.5)

        self.screenshot()
        if self.appear(self.I_RYOU_DOKAN_TOPPA_RANK) \
                or self.appear(self.I_DOKAN_ABANDONED_TOPPA_TITLE) \
                or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_KEEP_BOUNTY) \
                or self.appear(self.I_RYOU_DOKAN_FAILED_VOTE_BATTLE_AGAIN):
            logger.warning("Dokan abandon result did not complete within timeout")
            raise DokanAbandonPendingError

        if self.appear(self.I_DOKAN_ABANDONED_TOPPA):
            logger.warning("Dokan abandon is waiting for other guild members")
            raise DokanAbandonPendingError

    def switch_soul_in_dokan(self, switch_type: str = None):
        if switch_type is None:
            return
        if switch_type == 'member':
            if not self.switch_member_soul_done:
                from tasks.WelfareDokan.welfare_preset import select_welfare_preset
                select_welfare_preset(self)
                self.switch_member_soul_done = True
            return
        switch_soul_dict = {
            'member': {
                'group_team': self.config.welfare_dokan.dokan_member_switch_soul.switch_group_team,
                'group_team_name': [self.config.welfare_dokan.dokan_member_switch_soul.group_name,
                                    self.config.welfare_dokan.dokan_member_switch_soul.team_name]
            },
            'owner': {
                'group_team': self.config.welfare_dokan.dokan_owner_switch_soul.switch_group_team,
                'group_team_name': [self.config.welfare_dokan.dokan_owner_switch_soul.group_name,
                                    self.config.welfare_dokan.dokan_owner_switch_soul.team_name]
            }
        }
        switch_soul_done = getattr(self, f'switch_{switch_type}_soul_done', False)
        if switch_soul_done:
            return
        logger.hr('Start switch soul', 2)
        from tasks.WelfareDokan.welfare_preset import _open_records_in_dokan, _return_dokan_from_records
        switch_soul = getattr(self.config.welfare_dokan, f'dokan_{switch_type}_switch_soul', None)
        if switch_soul is not None and switch_soul.enable_switch_by_name:
            logger.info(
                f'Switch {switch_type} soul by name: '
                f'{switch_soul_dict[switch_type]["group_team_name"][0]} / '
                f'{switch_soul_dict[switch_type]["group_team_name"][1]}'
            )
            _open_records_in_dokan(self)
            self.run_switch_soul_by_name(switch_soul_dict[switch_type]['group_team_name'][0],
                                         switch_soul_dict[switch_type]['group_team_name'][1])
            _return_dokan_from_records(self)
        elif switch_soul is not None and switch_soul.enable:
            _open_records_in_dokan(self)
            self.run_switch_soul(switch_soul_dict[switch_type]['group_team'])
            _return_dokan_from_records(self)
        else:
            logger.info('Skip switch soul')
        setattr(self, f'switch_{switch_type}_soul_done', True)

    def next_run(self, skip_today=False, is_dokan_activated=False):
        """
            设置下次运行时间
            该函数假定道馆时间设置为:每天固定时间尝试开启(例如:19:00),成功后设置为明天固定时间(例如19:00)
                                失败则在短时间(例如:2分钟)内再次尝试开启道馆任务
            此假定应该符合绝大多数人需求,如果存在其他需求,,,help yourself

        @param skip_today: 是否跳过今天,True->当作当天的道馆已成功打掉,False->无效
                            为了跳过周五->周天
        @type skip_today: bool
        @param is_dokan_activated:
        @type is_dokan_activated: bool
        @return:
        @rtype:
        """
        now = datetime.now()
        run_time: Time = self.config.model.welfare_dokan.dokan_config.dokan_run_time
        run_time_dt = datetime.combine(now.date(), run_time)
        from module.server.welfare_trigger import clear_trigger, get_active_deadline
        active_deadline = get_active_deadline(self.config.config_name)
        if skip_today:
            clear_trigger(self.config.config_name)
            if self.conf.dokan_config.monday_to_thursday and now.weekday() >= 4:  # 直接设置下周一的道馆时间
                self.set_next_run(task="WelfareDokan", server=False,
                                  target=datetime.combine(now.date() + timedelta(days=7 - now.weekday()), run_time))
                return
            self.set_next_run(task="WelfareDokan", server=False, target=datetime.combine(now.date() + timedelta(days=1), run_time))
            return
        # 道馆没有开启
        if not is_dokan_activated:
            # 外部公告触发窗口期内，无视固定 dokan_run_time，保持短间隔重试
            if active_deadline is not None:
                retry_interval = self._intraday_retry_interval()
                logger.info(
                    f'WelfareDokan external trigger window active until {active_deadline.isoformat()}, '
                    f'retry in {int(retry_interval.total_seconds())}s'
                )
                self.set_next_run(task="WelfareDokan", server=False, target=now + retry_interval)
                return
            # 纯外部触发模式在无活跃信号时推到次日待命，避免平时空跑
            if self.conf.dokan_config.external_trigger_only:
                self.set_next_run(task="WelfareDokan", server=False,
                                  target=datetime.combine(now.date() + timedelta(days=1), run_time))
                return
            # 在服务器时间之前,设置为服务器时间
            if now < run_time_dt:
                self.set_next_run(task="WelfareDokan", server=False, target=run_time_dt)
                return
            # 在服务器时间之后,如超过1小时,则直接当作成功;未超过则当作失败
            if now - run_time_dt > timedelta(hours=1):
                self.set_next_run(task="WelfareDokan", server=False,
                                  target=datetime.combine(now.date() + timedelta(days=1), run_time))
                return
            # 时间在道馆开启时间附近，短间隔后重试（防止模板默认 1 天 failure_interval 跳过当天）
            retry_interval = self._intraday_retry_interval()
            self.set_next_run(task="WelfareDokan", server=False, target=now + retry_interval)
            return
        # 道馆已开启
        # 如果打两次,当前是第一次,设置为短间隔后继续打第二次
        if self.config.welfare_dokan.attack_count_config.remain_attack_count == 1 and \
                self.config.welfare_dokan.attack_count_config.daily_attack_count == 2:
            retry_interval = self._intraday_retry_interval()
            self.set_next_run(task="WelfareDokan", server=False, target=now + retry_interval)
            return
        # 其余情况当作成功，清理本次外部触发信号
        clear_trigger(self.config.config_name)
        self.set_next_run(task="WelfareDokan", server=False, target=datetime.combine(now.date() + timedelta(days=1), run_time))

    def _intraday_retry_interval(self) -> timedelta:
        """获取当日道馆窗口内的短重试间隔，避免 failure_interval 配置为 1 天时直接跨天丢场次。"""
        configured = self.config.welfare_dokan.scheduler.failure_interval
        if isinstance(configured, timedelta) and timedelta(seconds=0) < configured <= timedelta(minutes=30):
            return configured
        return timedelta(minutes=3)
