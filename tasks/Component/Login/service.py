# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import monotonic
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.exception import (
    RequestHumanTakeover,
    GameTooManyClickError,
    GameStuckError,
    GameNotRunningError,
)
from module.logger import logger
from tasks.Chess.assets import ChessAssets
from tasks.GameUi.assets import GameUiAssets
from tasks.GameUi.chess_battle import ChessBattleNavigationMixin
from tasks.Restart.assets import RestartAssets
from tasks.base_task import BaseTask

# 登录期间 MPay 弹窗「关掉又重弹」的容忍上限，超过说明回车已走不出去，交 Restart 重建
DESKTOP_MPAY_CLOSE_LIMIT = 5
LOGIN_RED_CLOSE_LIMIT = 3

O_SOUL_OVERFLOW_DIALOG = RuleOcr(
    roi=(380, 250, 520, 150),
    area=(380, 250, 520, 150),
    mode='Full',
    method='Default',
    keyword='',
    name='login_soul_overflow_dialog',
)

O_NETEASE_LOGIN_TITLE = RuleOcr(
    roi=(360, 80, 560, 200),
    area=(360, 80, 560, 200),
    mode='Full',
    method='Default',
    keyword='网易游戏',
    name='login_netease_title',
)
O_NETEASE_OTHER_ACCOUNT_LOGIN = RuleOcr(
    roi=(420, 540, 440, 100),
    area=(420, 540, 440, 100),
    mode='Full',
    method='Default',
    keyword='其他账号登录',
    name='login_netease_other_account',
)
O_NETEASE_LOGIN_BTN = RuleOcr(
    roi=(360, 415, 560, 95),
    area=(360, 415, 560, 95),
    mode='Full',
    method='Default',
    keyword='登录',
    name='login_netease_btn',
)
# 1 级新号序章庭院无卷轴/信箱，底部有小白对话，左上角有「加成」按钮
O_PROLOGUE_DIALOGUE = RuleOcr(
    roi=(280, 540, 220, 120),
    area=(280, 540, 220, 120),
    mode='Full',
    method='Default',
    keyword='小白',
    name='login_prologue_dialogue',
)
O_PROLOGUE_BUFF_TAG = RuleOcr(
    roi=(335, 25, 65, 85),
    area=(335, 25, 65, 85),
    mode='Full',
    method='Default',
    keyword='加成',
    name='login_prologue_buff_tag',
)


class LoginService(
    ChessBattleNavigationMixin,
    BaseTask,
    RestartAssets,
    GameUiAssets,
):
    character: str

    # 对局返回提示有不同活动文案及按钮皮肤，模板之外按正文和按钮文字识别。
    O_INTERRUPTED_MATCH = RuleOcr(
        roi=(350, 220, 580, 300),
        area=(350, 220, 580, 300),
        mode='Full',
        method='Default',
        keyword='',
        name='login_interrupted_match',
    )

    def _handle_interrupted_match_popup(self, preserve_battle: bool = False) -> bool:
        """返回 True 表示弹窗仍占据画面，即使按钮在冷却也不能操作庭院。"""
        if preserve_battle:
            # 福利寮续战模式严禁取消战斗弹窗
            return False
        for rule in (self.I_CANCEL_BATTLE, self.I_UI_CANCEL):
            if self.appear(rule):
                self.appear_then_click(rule, interval=0.8)
                logger.info('Dismiss interrupted match return prompt')
                return True
        if self.device.image is None:
            self._interrupted_match_popup_since = None
            return False
        results = self.O_INTERRUPTED_MATCH.detect_and_ocr(self.device.image, logDisplay=False)
        text = ''.join(''.join(r.ocr_text.split()) for r in results)
        is_prompt = (
            any(word in text for word in ('返回', '继续', '重返'))
            and any(word in text for word in ('棋局', '战斗', '对局', '战场'))
        )
        if not is_prompt:
            self._interrupted_match_popup_since = None
            return False
        now = monotonic()
        since = getattr(self, '_interrupted_match_popup_since', None)
        if since is None:
            self._interrupted_match_popup_since = now
        elif now - since > 15:
            raise GameStuckError('Interrupted match return prompt could not be dismissed')
        # 保持已有恢复策略：取消返回，随后处理结算或回到庭院。
        for result in results:
            label = ''.join(result.ocr_text.split())
            if label not in ('取消', '暂不', '不返回', '放弃', '否'):
                continue
            x = self.O_INTERRUPTED_MATCH.roi[0] + round(float(result.box[:, 0].mean()))
            y = self.O_INTERRUPTED_MATCH.roi[1] + round(float(result.box[:, 1].mean()))
            if y < 360:
                continue
            if getattr(self, '_interrupted_match_last_click', 0) + 0.8 <= now:
                self.device.click(x, y, control_name='LOGIN_INTERRUPTED_MATCH_CANCEL')
                self._interrupted_match_last_click = now
                logger.info(f'Dismiss interrupted match return prompt by OCR: {text}')
            break
        return True

    def _recover_chess_to_courtyard(self) -> bool:
        """处理登录时遗留的棋局（大厅/结算/战中），从棋局大厅沿导航返回庭院。"""
        if self.appear(self.I_CHECK_CHESS):
            pass
        elif self.chess_result_page_visible():
            self.return_to_chess_lobby()
        elif self.appear(self.I_CHECK_CHESS_BATTLE) or self.appear(ChessAssets.I_SELECT_SIXREALMS):
            if not self.Chess_Exit():
                raise GameStuckError('Unfinished Chess match did not return to lobby')
        else:
            return False

        # 页面注册也会加载 LoginService，在实际进入导航时再导入。
        from tasks.GameUi.game_ui import GameUi
        from tasks.GameUi.default_pages import page_main

        logger.info('Login recovery: return from Chess lobby to courtyard')
        GameUi(config=self.config, device=self.device).goto_page(page_main, skip_first_screenshot=False)
        return True

    def __init__(self, *wargs, **kwargs):
        super().__init__(*wargs, **kwargs)
        self.character = self.config.restart.login_character_config.character
        self.O_LOGIN_SPECIFIC_SERVE.keyword = self.character

    battle_resume_prompt = False

    def _app_handle_login(self, preserve_battle: bool = False) -> bool:
        """
        最终是在庭院界面
        :return:
        """
        logger.hr('App login')
        self._interrupted_match_popup_since = None
        self._interrupted_match_last_click = 0
        self.device.stuck_record_add('LOGIN_CHECK')

        confirm_timer = Timer(1.5, count=2).start()
        orientation_timer = Timer(10)
        prologue_timer = Timer(2.0).start()
        skip_login_animation = True
        login_success = False
        enter_game_fallback_used = False
        popup_handled = 0
        not_running_streak = 0
        red_close_clicks = 0
        red_close_clear_frames = 0
        red_close_timer = Timer(0.6)

        def handle_desktop_login_popup() -> bool:
            """登录期间处理 MPay 弹窗，返回是否刚关闭了弹窗。

            MPay 是独立顶层窗口，主窗口截图识别不到，只能按 HWND 枚举检查。
            """
            nonlocal popup_handled
            if not self.device.is_desktop or not self.device.find_desktop_login_popup():
                return False
            popup_handled += 1
            if popup_handled > DESKTOP_MPAY_CLOSE_LIMIT:
                raise GameStuckError(
                    f'Desktop MPay login popup reappeared more than {DESKTOP_MPAY_CLOSE_LIMIT} times')
            if not self.device.desktop_confirm_login_popup():
                # 弹窗可能恰好在确认函数最后一次枚举后自行关闭，重新确认避免误判卡死
                if not self.device.find_desktop_login_popup():
                    return True
                # 弹窗仍存活时不能继续识别页面，否则 MPay 会被当成未知页面
                raise GameStuckError('Desktop MPay login popup cannot be closed')
            return True

        while 1:
            # 点击操作会触发 stuck_record_clear()，每轮确保 LOGIN_CHECK 仍在，避免 300s 宽限被压成 60s
            if 'LOGIN_CHECK' not in self.device.detect_record:
                self.device.stuck_record_add('LOGIN_CHECK')
            # MPay 可能在启动后、重登时或登录中途反复出现，每轮都要处理
            if handle_desktop_login_popup():
                continue
            if not login_success and orientation_timer.reached():
                self.device.get_orientation()
                orientation_timer.reset()

            self.screenshot()
            # 截图与窗口枚举有竞态，截图后再查一次，避免刚出现的 MPay 进入图像识别
            if handle_desktop_login_popup():
                continue
            if preserve_battle and self.appear(self.I_CANCEL_BATTLE):
                # 只在福利寮续战时确认，普通登录仍按原逻辑取消。
                if not self.appear_then_click(self.I_UI_CONFIRM):
                    raise RequestHumanTakeover('检测到续战提示，但未能确认继续按钮')
                self.battle_resume_prompt = True
                return True
            if self._handle_interrupted_match_popup(preserve_battle=preserve_battle):
                confirm_timer.reset()
                continue
            if self._recover_chess_to_courtyard():
                confirm_timer.reset()
                continue
            if self.appear_then_click(self.I_CANCEL_UPDATE, interval=1):
                logger.info('Cancel engine update')
                continue
            records_visible = (
                self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS, interval=0.2)
                or self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS_TRIAL, interval=0.2)
            )
            red_close_visible = self.appear(self.I_UI_BACK_RED)
            if self.appear(self.I_CHECK_MAIN, interval=0.2) and not records_visible:
                logger.info('The main had already appeared, but shikigami records had not yet appeared')
                if self.appear(self.I_LOGIN_SCROOLL_CLOSE_DECADE):
                    if self.click(self.I_LOGIN_SCROOLL_CLOSE_DECADE, interval=2):
                        continue
                elif not self.appear(self.I_LOGIN_SCROOLL_OPEN_DECADE) and self.click(
                    self.C_LOGIN_SCROLL_CLOSE_AREA, interval=2
                ):
                    continue
            if records_visible and not red_close_visible:
                if confirm_timer.reached():
                    logger.info('Login to main confirm (shikigami records button appears)')
                    break
            else:
                confirm_timer.reset()
            if records_visible and not login_success:
                logger.info('Login success: shikigami records button appears')
                login_success = True
            if self.appear(self.I_HARVEST_ZIDU, interval=1):
                self.I_HARVEST_ZIDU.roi_front[0] -= 200
                self.I_HARVEST_ZIDU.roi_front[1] -= 200
                if self.click(self.I_HARVEST_ZIDU, interval=2):
                    logger.info('Close zidu')
                continue
            if self.appear(self.I_UI_CONFIRM_SAMLL):
                popup_text = O_SOUL_OVERFLOW_DIALOG.detect_text(self.device.image).replace(' ', '')
                if ('御魂' in popup_text or '街魂' in popup_text) and any(
                        kw in popup_text for kw in ('满', '上限', '溢出', '超出', '超过')):
                    if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=2.5):
                        logger.info('Soul overflow confirm')
                        continue
            if self.appear_then_click(self.I_LOGIN_LOAD_DOWN, interval=1):
                logger.info('Download inbetweening')
                continue
            if self.appear_then_click(self.I_WATCH_VIDEO_CANCEL, interval=0.6):
                logger.info('Close video')
                continue
            if red_close_visible:
                red_close_clear_frames = 0
                if not red_close_timer.reached():
                    continue
                if red_close_clicks >= LOGIN_RED_CLOSE_LIMIT:
                    raise GameStuckError(
                        f'登录红叉点击 {red_close_clicks} 次后仍可见，区域 {self.I_UI_BACK_RED.roi_front}'
                    )
                self.click(self.I_UI_BACK_RED)
                red_close_clicks += 1
                red_close_timer.reset()
                logger.info(f'关闭登录红叉（{red_close_clicks}/{LOGIN_RED_CLOSE_LIMIT}）')
                continue
            red_close_clear_frames += 1
            if red_close_clear_frames >= 2:
                red_close_clicks = 0
            if self.appear_then_click(self.I_UI_BACK_YELLOW, interval=0.6):
                logger.info('Close yellow close')
                continue
            if self.appear_then_click(self.I_LOGIN_LOGIN_GOTO_BIND_PHONE):
                while 1:
                    self.screenshot()
                    if self.appear_then_click(self.I_LOGIN_LOGIN_CANCEL_BIND_PHONE):
                        logger.info("Close bind phone")
                        break
                continue
            from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as gia
            if self.appear_then_click(gia.I_I_REJECT, interval=0.8):
                logger.info("reject invites")
                continue
            if self.appear_then_click(self.I_LOGIN_LOGIN_ONMYOJI_GENIE):
                logger.info("click onmyoji genie")
                continue
            if self.appear(self.I_LOGIN_SPECIFIC_SERVE, interval=0.6) \
                    and self.ocr_appear_click(self.O_LOGIN_SPECIFIC_SERVE, interval=0.6):
                while True:
                    self.screenshot()
                    if self.appear(self.I_LOGIN_SPECIFIC_SERVE):
                        self.click(self.C_LOGIN_ENSURE_LOGIN_CHARACTER_IN_SAME_SVR, interval=2)
                        continue
                    break
                logger.info('login specific user')
                continue

            if self.appear(self.I_CREATE_ACCOUNT):
                logger.warning('Appear create account')
                raise GameStuckError('Appear create account')
            if self.appear(self.I_CHARACTARS, interval=1):
                logger.info('误入区服设置')
                self.device.click(x=106, y=535)
                continue
            if self.appear(self.I_EARLY_SERVER) and self.appear_then_click(self.I_UI_CANCEL):
                logger.info('Cancel switch from early server to normal server')
                continue

            from tasks.Component.SwitchAccount.assets import SwitchAccountAssets as saa
            if self.appear(saa.I_SA_NETEASE_GAME_LOGO):
                skip_login_animation = False
                if self.appear(saa.I_SA_LOGIN_FORM_APPLE):
                    if self.appear_then_click(saa.I_SA_LOGIN_FORM_ANDROID, interval=2):
                        logger.info('Select Android platform in NetEase login popup')
                    continue
                if self.appear_then_click(saa.I_SA_ACCOUNT_LOGIN_BTN, interval=2):
                    logger.info('Click NetEase account login button')
                continue

            if self.appear(self.I_LOGIN_8, interval=0.6): # 进入登录页面后不再处理登录动画逻辑
                skip_login_animation = False
            if skip_login_animation:
                if self.ocr_appear_click(self.O_LOGIN_ANIMATION_SKIP, interval=2.5):  # 点击跳过登录动画
                    continue
                if (self.ocr_appear(O_NETEASE_OTHER_ACCOUNT_LOGIN, interval=2.5)
                        or self.ocr_appear(O_NETEASE_LOGIN_TITLE, interval=2.5)):
                    if self.appear(saa.I_SA_LOGIN_FORM_APPLE):
                        if self.appear_then_click(saa.I_SA_LOGIN_FORM_ANDROID, interval=2):
                            logger.info('Select Android platform in NetEase login popup (OCR)')
                    elif self.ocr_appear_click(O_NETEASE_LOGIN_BTN, interval=2):
                        logger.info('Click NetEase account login button (OCR)')
                    continue
                if not self.device.app_is_running():
                    not_running_streak += 1
                    if not_running_streak >= 3:
                        raise GameNotRunningError('Game not running during login animation')
                    continue
                not_running_streak = 0
                self.click(self.C_LOGIN_ANIMATION_CENTER, interval=5)  # 点击上方空白区触发跳过显示，避免误触庭院中央装饰

            if self.ocr_appear_click(self.O_LOGIN_ENTER_GAME, interval=3) or self.ocr_appear_click(self.O_LOGIN_ENTER_GAME_OLD, interval=3):
                skip_login_animation = False  # 进入登录页面后不再处理登录动画逻辑
                if self.character:
                    self.wait_until_appear(self.I_LOGIN_SPECIFIC_SERVE, True, wait_time=5)
                continue
            # OCR 未识别到进入游戏且确认仍在登录页时，每次登录仅备用点击一次。
            # 不带 interval 复核，避免把 OCR 的冷却期误当作识别失败。
            if (
                not enter_game_fallback_used
                and self.appear(self.I_LOGIN_8)
                and not self.ocr_appear(self.O_LOGIN_ENTER_GAME)
                and not self.ocr_appear(self.O_LOGIN_ENTER_GAME_OLD)
            ):
                if self.click(self.C_LOGIN_ENTER_GAME, interval=3):
                    enter_game_fallback_used = True
                    skip_login_animation = False
                    logger.info('Enter game OCR unavailable; clicked login fallback area')
                    if self.character:
                        self.wait_until_appear(self.I_LOGIN_SPECIFIC_SERVE, True, wait_time=5)
                    continue
            if any(self.appear(scroll) for scroll in (
                self.I_LOGIN_SCROOLL_CLOSE,
                self.I_LOGIN_SCROOLL_OPEN,
                self.I_LOGIN_SCROOLL_CLOSE_DECADE,
                self.I_LOGIN_SCROOLL_OPEN_DECADE,
            )):
                return login_success
            if not skip_login_animation and not preserve_battle and prologue_timer.reached():
                prologue_timer.reset()
                dlg_text = O_PROLOGUE_DIALOGUE.detect_text(self.device.image).replace(' ', '')
                if '小白' in dlg_text or '晴明' in dlg_text:
                    buff_text = O_PROLOGUE_BUFF_TAG.detect_text(self.device.image).replace(' ', '')
                    if '加成' in buff_text:
                        logger.info('Login recovery detected beginner prologue dialogue; finish login')
                        return True

    def app_handle_login(self, preserve_battle: bool = False) -> bool:
        self.battle_resume_prompt = False
        max_attempts = 1 if (self.device.is_desktop or preserve_battle) else 2
        for attempt in range(1, max_attempts + 1):
            self.device.stuck_record_clear()
            self.device.click_record_clear()
            try:
                self._app_handle_login(preserve_battle=preserve_battle)
                # 桌面：登录成功后标记登录态，app_is_running 才会判定为已在游戏中
                if self.device.is_desktop:
                    self.device.desktop_mark_logged_in()
                return True
            except (GameTooManyClickError, GameStuckError) as e:
                logger.warning(e)
                if preserve_battle:
                    raise RequestHumanTakeover('福利寮重登中断，请核对战斗状态') from e
                if attempt < max_attempts:
                    logger.info(
                        f'Login attempt {attempt}/{max_attempts} failed, restarting app and retrying'
                    )
                    self.device.app_stop()
                    self.device.app_start()
                    wait_ready = getattr(self.device, 'wait_app_start_ready', None)
                    if callable(wait_ready) and not wait_ready():
                        logger.warning(
                            f'Login attempt {attempt}/{max_attempts} restart did not become ready before timeout'
                        )
                    self.interval_timer.clear()
                    continue
                break

        logger.critical('Login failed')
        logger.critical('Onmyoji server may be under maintenance, or you may lost network connection')
        raise RequestHumanTakeover

    def set_specific_usr(self, character: str):
        self.character = character
        self.O_LOGIN_SPECIFIC_SERVE.keyword = character
