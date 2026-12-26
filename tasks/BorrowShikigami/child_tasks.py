import time
from module.atom.click import RuleClick
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.logger import logger
from tasks.AutoStory.script_task import handle_startup_popup
from tasks.BorrowShikigami.assets import BorrowShikigamiAssets
from tasks.Component.GeneralBattle.general_battle import BattleAction
from tasks.ExperienceYoukai.script_task import ScriptTask as ExperienceYoukaiTask
from tasks.GameUi.assets import GameUiAssets
from tasks.GameUi.page import any_of, page_battle, page_main, page_team
from tasks.Restart.assets import RestartAssets


class LevelingBattleFailed(Exception):
    pass


def is_beginner_battle_page(task) -> bool:
    """无 I_BATTLE_INFO 的新手战斗页：先用退出/准备图标快速过滤，再单次 OCR 判“自动/手动”。"""
    if (not task.appear(task.I_EXIT)
            or task.appear(task.I_PREPARE_HIGHLIGHT)
            or task.appear(task.I_PREPARE_DARK)):
        return False
    text = task.O_BATTLE_AUTO.ocr(task.device.image).strip()
    return text in (task.O_BATTLE_AUTO.keyword, task.O_BATTLE_HAND.keyword)


def register_beginner_battle(task):
    """为起号任务的页面副本补充左下角“自动/手动”识别。"""
    page = task.navigator.resolve_page(page_battle)
    page.recognizer = any_of(page.recognizer, is_beginner_battle_page)


def is_beginner_courtyard_main(task) -> bool:
    """新号庭院可能因“新”角标、卷轴闭合或非默认庭院皮肤遮挡锚点，结合卷轴/活动入口与等级兜底识别庭院。"""
    if task.appear(GameUiAssets.I_CHECK_MAIN_SET):
        return False
    courtyard_anchors = (
        GameUiAssets.I_ACT_LIST_EXPAND,
        RestartAssets.I_LOGIN_SCROOLL_CLOSE,
        RestartAssets.I_LOGIN_SCROOLL_CLOSE_DECADE,
        RestartAssets.I_LOGIN_SCROOLL_OPEN,
        RestartAssets.I_LOGIN_SCROOLL_OPEN_DECADE,
    )
    if not any(task.appear(anchor) for anchor in courtyard_anchors):
        return False
    text = BorrowShikigamiAssets.O_ACCOUNT_LEVEL.ocr(task.device.image).strip()
    return text.isascii() and text.isdigit() and len(text) <= 2 and 1 <= int(text) <= 60


def register_beginner_main(task):
    """为起号任务的页面副本补充庭院识别兜底。"""
    page = task.navigator.resolve_page(page_main)
    page.recognizer = any_of(page.recognizer, is_beginner_courtyard_main)


def handle_beginner_battle_controls(task, max_auto_attempts: int = 0) -> bool:
    """新手战斗中检测到手动或一倍速时切为自动与二倍速；确认后不再重复 OCR。

    max_auto_attempts > 0 时，连续点击“手动”超过上限仍未切换则视为当前回合锁定手动，
    冷却 15 秒后再尝试，避免序章强制手动教学战无限空点左下角。
    """
    if not getattr(task, '_beginner_auto_confirmed', False):
        now = time.monotonic()
        if now >= getattr(task, '_beginner_auto_cooldown_until', 0):
            text = task.O_BATTLE_HAND.ocr(task.device.image).strip()
            if text == task.O_BATTLE_HAND.keyword:
                attempts = getattr(task, '_beginner_auto_attempts', 0)
                if max_auto_attempts > 0 and attempts >= max_auto_attempts:
                    task._beginner_auto_attempts = 0
                    task._beginner_auto_cooldown_until = now + 15.0
                    logger.info('15级起号：当前战斗锁定手动模式，暂缓切换自动并继续手动操作')
                else:
                    if task.click(task.O_BATTLE_HAND, interval=0.8):
                        task._beginner_auto_attempts = attempts + 1
                        logger.info('15级起号：战斗中检测到手动模式，切换为自动')
                    return True
            elif text == task.O_BATTLE_AUTO.keyword:
                task._beginner_auto_confirmed = True
                task._beginner_auto_attempts = 0
    if not getattr(task, '_beginner_speed_confirmed', False):
        now = time.monotonic()
        if now >= getattr(task, '_beginner_auto_cooldown_until', 0):
            speed = BorrowShikigamiAssets.O_BATTLE_SPEED_1.ocr(task.device.image)
            if speed == 1:
                attempts = getattr(task, '_beginner_speed_attempts', 0)
                if max_auto_attempts > 0 and attempts >= max_auto_attempts:
                    task._beginner_speed_attempts = 0
                    task._beginner_auto_cooldown_until = now + 15.0
                    logger.info('15级起号：当前战斗锁定一倍速，暂缓切换二倍速并继续手动操作')
                else:
                    if task.click(BorrowShikigamiAssets.O_BATTLE_SPEED_1, interval=1):
                        task._beginner_speed_attempts = attempts + 1
                        logger.info('15级起号：战斗中检测到一倍速，切换为二倍速')
                    return True
            elif speed == 2:
                task._beginner_speed_confirmed = True
                task._beginner_speed_attempts = 0
    return False


PERSONALIZED_RECOMMEND_TITLE_OCR = RuleOcr(
    roi=(460, 50, 420, 90),
    area=(460, 50, 420, 90),
    mode='Full',
    method='Default',
    keyword='个性化内容推荐',
    name='beginner_personalized_recommend_title',
)
PERSONALIZED_RECOMMEND_CLOSE = RuleClick(
    roi_front=(385, 582, 170, 54),
    roi_back=(385, 582, 170, 54),
    name='beginner_personalized_recommend_close',
    profile='High',
)


LEVEL_UP_GUIDE_OCR = RuleOcr(
    roi=(500, 200, 280, 65),
    area=(500, 200, 280, 65),
    mode='Full',
    method='Default',
    keyword='提升等级',
    name='beginner_level_up_guide_title',
)
LEVEL_UP_GUIDE_CLOSE = RuleClick(
    roi_front=(895, 175, 45, 45),
    roi_back=(895, 175, 45, 45),
    name='beginner_level_up_guide_close',
    profile='High',
)
GUIDE_TAP_CONTINUE_OCR = RuleOcr(
    roi=(500, 450, 280, 70),
    area=(500, 450, 280, 70),
    mode='Full',
    method='Default',
    keyword='点击任意位置继续',
    name='beginner_guide_tap_continue',
)
GUIDE_TAP_CONTINUE_CLICK = RuleClick(
    roi_front=(560, 470, 160, 45),
    roi_back=(560, 470, 160, 45),
    name='beginner_guide_tap_continue_click',
    profile='High',
)
BLANK_AREA_CLOSE_OCR = RuleOcr(
    roi=(500, 640, 280, 65),
    area=(500, 640, 280, 65),
    mode='Full',
    method='Default',
    keyword='点击空白处关闭',
    name='beginner_blank_area_close',
)
BLANK_AREA_CLOSE_CLICK = RuleClick(
    roi_front=(560, 650, 160, 45),
    roi_back=(560, 650, 160, 45),
    name='beginner_blank_area_close_click',
    profile='High',
)
SCROLL_TEAM_OCR = RuleOcr(
    roi=(250, 610, 420, 90),
    area=(250, 610, 420, 90),
    mode='Full',
    method='Default',
    keyword='组队',
    name='beginner_scroll_team',
)
SCROLL_TEAM_FALLBACK_CLICK = RuleClick(
    roi_front=(365, 625, 40, 45),
    roi_back=(365, 625, 40, 45),
    name='beginner_scroll_team_click',
    profile='High',
)
TEAM_TITLE_OCR = RuleOcr(
    roi=(85, 18, 120, 52),
    area=(85, 18, 120, 52),
    mode='Full',
    method='Default',
    keyword='组队',
    name='beginner_team_title',
)


def _ocr_popup_contains(task, rule: RuleOcr) -> bool:
    """严格子串匹配，避免 RuleOcr Full 模式的 filter() 单字兜底误检顶部跑马灯。"""
    text = rule.detect_text(task.device.image).replace(' ', '')
    return bool(rule.keyword and rule.keyword in text)


def handle_leveling_popup(task) -> bool:
    """处理起号途中的手机提示、音频扩展包、小白引导和功能解锁弹窗。"""
    now = time.monotonic()
    if now >= getattr(task, '_leveling_ocr_popup_next_at', 0):
        task._leveling_ocr_popup_next_at = now + 1.5
        if _ocr_popup_contains(task, PERSONALIZED_RECOMMEND_TITLE_OCR):
            logger.info('15级起号：检测到个性化内容推荐弹窗，点击关闭个性化推荐')
            task.click(PERSONALIZED_RECOMMEND_CLOSE, interval=1)
            return True
        if _ocr_popup_contains(task, LEVEL_UP_GUIDE_OCR):
            logger.info('15级起号：检测到提升等级弹窗，点击右上角关闭')
            task.click(LEVEL_UP_GUIDE_CLOSE, interval=1)
            return True
        if _ocr_popup_contains(task, GUIDE_TAP_CONTINUE_OCR):
            logger.info('15级起号：检测到小白引导「点击任意位置继续」，点击继续')
            task.click(GUIDE_TAP_CONTINUE_CLICK, interval=1)
            return True
        if _ocr_popup_contains(task, BLANK_AREA_CLOSE_OCR):
            logger.info('15级起号：检测到新功能开启「点击空白处关闭」，点击关闭')
            task.click(BLANK_AREA_CLOSE_CLICK, interval=1)
            return True
    if task.appear(BorrowShikigamiAssets.I_AUDIO_PACK_POPUP):
        task.appear_then_click(
            BorrowShikigamiAssets.I_AUDIO_PACK_POPUP,
            action=BorrowShikigamiAssets.C_AUDIO_PACK_CANCEL, interval=1,
        )
        return True
    if task.appear(BorrowShikigamiAssets.I_BEGINNER_WELCOME):
        task.appear_then_click(
            BorrowShikigamiAssets.I_BEGINNER_WELCOME,
            action=BorrowShikigamiAssets.C_BEGINNER_WELCOME_CLOSE, interval=1,
        )
        return True
    for target in (
        RestartAssets.I_LOGIN_LOGIN_CANCEL_BIND_PHONE,
        RestartAssets.I_LOGIN_LOGIN_GOTO_BIND_PHONE,
    ):
        if task.appear(target):
            task.appear_then_click(target, interval=1)
            return True
    if (task.appear(BorrowShikigamiAssets.I_BEGINNER_GUIDE_CHARACTER)
            and task.appear(BorrowShikigamiAssets.I_BEGINNER_GUIDE_CONTINUE)):
        task.appear_then_click(BorrowShikigamiAssets.I_BEGINNER_GUIDE_CONTINUE, interval=1)
        return True
    return handle_startup_popup(task)


class LevelingBattleMixin:
    def __init__(self, config, device):
        super().__init__(config, device)
        register_beginner_battle(self)
        register_beginner_main(self)
        self.successful_battles = 0

    def screenshot(self):
        while True:
            image = super().screenshot()
            if not handle_leveling_popup(self):
                return image

    def _handle_in_battle(self, context, config):
        if handle_beginner_battle_controls(self):
            return BattleAction.CONTINUE
        return super()._handle_in_battle(context, config)

    def run_general_battle(self, *args, **kwargs):
        won = super().run_general_battle(*args, **kwargs)
        if not won:
            raise LevelingBattleFailed('战斗未获胜，本轮暂停等待重试')
        self.successful_battles += 1
        return won


class LevelingExperienceTask(LevelingBattleMixin, ExperienceYoukaiTask):
    def _infer_task_category(self) -> str:
        return 'experience_youkai'

    def before_run(self):
        super().before_run()
        team_page = self.navigator.resolve_page(page_team)
        team_page.recognizer = any_of(
            team_page.recognizer,
            self._team_entry_battle,
            self._is_beginner_team_page,
        )

    def _is_beginner_team_page(self) -> bool:
        """新号组队页左下角锚点与老模板不同，结合左上角「组队」标题兜底。"""
        return _ocr_popup_contains(self, TEAM_TITLE_OCR)

    def _team_entry_battle(self) -> bool:
        return getattr(self, '_entering_team', False) and self.is_in_battle(False)

    def goto_page(self, destination, *args, **kwargs):
        if destination != page_team:
            return super().goto_page(destination, *args, **kwargs)
        self._entering_team = True
        try:
            return super().goto_page(destination, *args, **kwargs)
        finally:
            self._entering_team = False

    def create_room(self, create_room_rule=None) -> bool:
        create_room_rule = self.I_CREATE_ROOM if create_room_rule is None else create_room_rule
        clicks = 0
        timeout = Timer(15).start()
        while not timeout.reached():
            self.screenshot()
            if (self.is_in_battle(False)
                    or self.appear(self.I_CREATE_ENSURE)
                    or self.appear(self.I_CREATE_ENSURE_2)):
                self._first_team_create_pending = False
                return True
            if clicks >= 4:
                break
            if self.appear_then_click(create_room_rule, interval=2):
                clicks += 1
        logger.warning('15级起号：经验妖怪建房后未确认建房弹窗或战斗页面')
        return False

    def _open_team_from_courtyard(self) -> bool:
        """新号庭院卷轴按钮数量少，组队按钮左偏且皮肤背景不同；主动展开卷轴并点击组队。"""
        closed_anchors = (
            RestartAssets.I_LOGIN_SCROOLL_CLOSE,
            RestartAssets.I_LOGIN_SCROOLL_CLOSE_DECADE,
        )
        open_anchors = (
            RestartAssets.I_LOGIN_SCROOLL_OPEN,
            RestartAssets.I_LOGIN_SCROOLL_OPEN_DECADE,
        )
        for _ in range(3):
            self.screenshot()
            if self.is_in_battle(False) or self.appear(GameUiAssets.I_CHECK_TEAM) or self._is_beginner_team_page():
                return True
            if not any(self.appear(a) for a in open_anchors) and any(self.appear(a) for a in closed_anchors):
                logger.info('15级起号：庭院卷轴处于闭合状态，先展开卷轴')
                self.click(RestartAssets.C_LOGIN_SCROLL_CLOSE_AREA, interval=1)
                time.sleep(1.0)
                continue
            if _ocr_popup_contains(self, SCROLL_TEAM_OCR):
                logger.info('15级起号：在庭院卷轴中识别到「组队」，点击进入')
                self.click(SCROLL_TEAM_FALLBACK_CLICK, interval=1)
                time.sleep(1.2)
                continue
            break
        return self.is_in_battle(False) or self.appear(GameUiAssets.I_CHECK_TEAM) or self._is_beginner_team_page()

    def enter_experience_battle(self) -> bool:
        self.screenshot()
        if self.is_in_battle(False):
            return True
        if self.appear(GameUiAssets.I_CHECK_MAIN) or is_beginner_courtyard_main(self):
            self._open_team_from_courtyard()
        if self.is_in_battle(False):
            return True
        if not (self.appear(GameUiAssets.I_CHECK_TEAM) or self._is_beginner_team_page()):
            self.goto_page(page_team)
        if self.is_in_battle(False):
            return True
        if not self.check_zones('经验妖怪') or not self.create_room():
            return False
        if not self.is_in_battle(False):
            self.ensure_public()
            if not self.is_in_battle(False):
                self.create_ensure()
        wait_timer = Timer(50).start()
        while True:
            self.screenshot()
            if self.is_in_battle(False):
                return True
            if self.is_in_room(False):
                if wait_timer.reached() or not self.appear(self.I_ADD_5_1):
                    return self.click_fire() is not False
            elif wait_timer.reached():
                logger.warning('15级起号：等待经验妖怪队伍或战斗页面超时')
                return False

    def run(self):
        self.before_run()
        for _ in range(2):
            if not self.enter_experience_battle():
                break
            logger.info('15级起号：接管经验妖怪准备和战斗流程')
            self.run_general_battle()
        self.experience_exit(self.config.experience_youkai.experience_youkai)
