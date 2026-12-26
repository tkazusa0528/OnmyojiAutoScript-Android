import math
import time

from module.atom.click import RuleClick
from module.atom.gif import RuleGif
from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.image.operators import threshold_bgr_to_inverted_rgb
from module.logger import logger
from tasks.Component.SwitchAccount.assets import SwitchAccountAssets
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.Restart.assets import RestartAssets
from tasks.base_task import BaseTask

O_SA_NETEASE_GAME_TITLE = RuleOcr(
    roi=(360, 80, 560, 220),
    area=(360, 80, 560, 220),
    mode='Full',
    method='Default',
    keyword='网易游戏',
    name='sa_netease_game_title_ocr',
)
O_SA_OTHER_ACCOUNT_LOGIN = RuleOcr(
    roi=(420, 540, 440, 100),
    area=(420, 540, 440, 100),
    mode='Full',
    method='Default',
    keyword='其他账号登录',
    name='sa_other_account_login_ocr',
)
O_SA_LOGIN_BTN_OCR = RuleOcr(
    roi=(360, 415, 560, 95),
    area=(360, 415, 560, 95),
    mode='Full',
    method='Default',
    keyword='登录',
    name='sa_login_btn_ocr',
)
O_SA_SWITCH_ACCOUNT_BTN = RuleOcr(
    roi=(800, 0, 480, 320),
    area=(800, 0, 480, 320),
    mode='Full',
    method='Default',
    keyword='切换账号',
    name='sa_switch_account_btn_ocr',
)


class LoginAccount(BaseTask, SwitchAccountAssets):

    def _netease_logo_visible(self) -> bool:
        return (self.appear(self.I_SA_NETEASE_GAME_LOGO)
                or self.ocr_appear(O_SA_OTHER_ACCOUNT_LOGIN)
                or self.ocr_appear(O_SA_NETEASE_GAME_TITLE))

    def _switch_account_btn_visible(self) -> bool:
        return self.appear(self.I_SA_SWITCH_ACCOUNT_BTN) or self.ocr_appear(O_SA_SWITCH_ACCOUNT_BTN)

    def _is_account_selected(self, accountInfo: AccountInfo) -> bool:
        ocr = RuleOcr(
            roi=(300, 240, 620, 80),
            area=(300, 240, 620, 80),
            mode='Full',
            method='Default',
            keyword='',
            name='sa_account_selected_full',
        )
        results = ocr.detect_and_ocr(self.device.image)
        texts = [str(r.ocr_text).strip() for r in results if str(r.ocr_text).strip()]
        if results:
            try:
                self._last_email_box_y = int(results[0].box.mean(axis=0)[1]) + 240
            except Exception:
                pass
        target = (accountInfo.account or '').strip()
        target_lower = target.lower()
        matched = False
        for text in texts:
            clean = text.replace(' ', '')
            clean_lower = clean.lower()
            if clean_lower == target_lower or accountInfo.is_account_alias(clean):
                matched = True
                break
        logger.info('当前登录框识别账号: %s, 目标账号: %s, 匹配结果: %s', texts, target, matched)
        return matched

    def _login_form_visible(self) -> bool:
        return (self.appear(RestartAssets.I_LOGIN_8)
                or self.ocr_appear(RestartAssets.O_LOGIN_ENTER_GAME)
                or self.ocr_appear(RestartAssets.O_LOGIN_ENTER_GAME_OLD))

    def get_svr_name(self):
        self.screenshot()
        ocrRes = self.O_SA_LOGIN_FORM_SVR_NAME.ocr(self.device.image)
        return ocrRes

    def server_selection_visible(self):
        return (self.appear(self.I_SA_CHECK_SELECT_SVR_1)
                or self.appear(self.I_SA_CHECK_SELECT_SVR_2)
                or self.ocr_appear(self.O_SA_CHECK_SELECT_SVR))

    def open_server_selection(self):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_SA_CHECK_SELECT_SVR_2):
                return True
            # 已打开浮窗时等待列表就绪，不再点击浮窗背后的选区按钮。
            if not self.server_selection_visible():
                self.click(self.C_SA_LOGIN_FORM_SWITCH_SVR_BTN, interval=1.5)
        logger.warning('等待已有角色列表就绪超时')
        return False

    def switch_svr(self, svrName: str):
        """在已有角色卡片中匹配服务器，选择后等待进入游戏按钮。"""
        if not self.open_server_selection():
            return False
        target = self.O_SA_SELECT_SVR_CHARACTER_LIST
        target.keyword = svrName.strip()
        previous = None
        while True:
            self.screenshot()
            results = target.detect_and_ocr(self.device.image)
            names = [item.ocr_text.strip() for item in results]
            for item, name in zip(results, names):
                if name != svrName.strip():
                    continue
                box = item.box
                card = RuleClick(
                    roi_back=target.roi,
                    roi_front=(target.roi[0] + box[0][0], target.roi[1] + box[0][1],
                               box[1][0] - box[0][0], box[2][1] - box[1][1]),
                    name='sa_select_server_card',
                )
                logger.info('在已有角色中找到服务器 %s，点击对应卡片', name)
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    if self.server_selection_visible():
                        self.click(card, interval=1.5)
                    elif (self.ocr_appear(RestartAssets.O_LOGIN_ENTER_GAME)
                          or self.ocr_appear(RestartAssets.O_LOGIN_ENTER_GAME_OLD)):
                        return True
                    self.screenshot()
                logger.warning('选择角色卡片后等待登录按钮超时')
                return False
            if previous == names:
                break
            previous = names
            self.swipe(self.S_SA_ACCOUNT_LIST_UP)
            time.sleep(1.5)
        logger.warning('已有角色列表中未找到服务器 %s', svrName)
        self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT)
        return False

    def switch_character(self, characterName: str):
        """
              需保证账号已登录 且处于登录界面
        @param characterName:
        @return:
        @rtype:
        """
        logger.info("start switch_character")
        # 改成对比是否出现 已有角色 
        if not self.open_server_selection():
            return False
        # 展开底部角色列表,显示角色所属服务器
        self.screenshot()
        while (not self.appear(self.I_SA_CHECK_SELECT_SVR_2)) and self.appear(self.I_SA_CHECK_SELECT_SVR_1):
            logger.info("open svr icon")
            self.click(self.C_SA_SELECT_SVR_CHARACTER_LIST, interval=1.5)
            self.wait_until_appear(self.I_SA_CHECK_SELECT_SVR_2, False, 1)
            # self.ui_click(self.C_SA_SELECT_SVR_CHARACTER_LIST, self.I_SA_CHECK_SELECT_SVR_2, 1.5)
            self.screenshot()

        self.O_SA_SELECT_SVR_CHARACTER_LIST.keyword = characterName
        lastCharacterNameList = []
        while 1:
            self.screenshot()
            ocrRes = self.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr(self.device.image)
            # 去除角色等级数字
            characterNameList = [ocrResItem.ocr_text.lstrip('1234567890 ([<>])【】（）《》') for ocrResItem in ocrRes]
            logger.info(characterNameList)
            ocrResBoxList = [ocrResItem.box for ocrResItem in ocrRes]
            for index, item in enumerate(characterNameList):
                if item != characterName:
                    continue
                tmp = self.O_SA_SELECT_SVR_CHARACTER_LIST
                from copy import deepcopy
                tmpClick = RuleClick(
                    roi_back=deepcopy(tmp.roi),
                    roi_front=[
                        tmp.roi[0] + ocrResBoxList[index][0][0],
                        tmp.roi[1] + ocrResBoxList[index][0][1],
                        ocrResBoxList[index][1][0] - ocrResBoxList[index][0][0],
                        ocrResBoxList[index][2][1] - ocrResBoxList[index][1][1]],
                    name="tmpClick"
                )

                # 此时 tmp 内存储的时角色名位置,而点击角色名没有反应
                # 所以需要获取到对应的服务器图标位置
                tmpClick.roi_front[1] -= 30
                self.ui_click_until_disappear(tmpClick, stop=self.I_SA_CHECK_SELECT_SVR_2,
                                              interval=3)
                logger.info("character %s found,and clicked svr icon", characterName)
                return True
            if lastCharacterNameList == characterNameList:
                break
            logger.info(f'{characterName} not found,start swipe')
            lastCharacterNameList = characterNameList
            self.swipe(self.S_SA_ACCOUNT_LIST_UP)
            # 等待滑动动画完成
            time.sleep(1.5)

        self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT, 1.5)
        return False

    def jump2SelectAccount(self):
        """
            跳转到切换账号页面 该页面有红色登录按钮
        @return:
        @rtype:
        """
        while 1:
            if self.appear(self.I_SA_NETEASE_GAME_LOGO) and self.appear(self.I_SA_ACCOUNT_LOGIN_BTN):
                return
            if self.appear_then_click(self.I_SA_SWITCH_ACCOUNT_BTN, interval=1.5):
                continue
            if self.appear(RestartAssets.I_LOGIN_8):
                self.click(self.C_SA_LOGIN_FORM_USER_CENTER, 1.5)
                continue
        return

    def selectAccount(self, accountInfo: AccountInfo):
        logger.info("start selectAccount")
        self.O_SA_ACCOUNT_ACCOUNT_LIST.keyword = accountInfo.account
        self.O_SA_ACCOUNT_ACCOUNT_SELECTED.keyword = accountInfo.account
        dropdown_ocr = RuleOcr(
            roi=(340, 280, 580, 340),
            area=(340, 280, 580, 340),
            mode='Full',
            method='Default',
            keyword='',
            name='sa_account_dropdown_ocr',
        )
        # 正常情况一次就行,但防不住OCR搞幺蛾子 保险起见 多来几次吧 反正挂机不差这点
        for i in range(3):
            open_tries = 0
            last_texts = None
            same_count = 0
            for _ in range(15):
                self.screenshot()
                if self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
                    if self._is_account_selected(accountInfo):
                        return True
                    self.ui_click_until_disappear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED,
                                                  interval=1.5)
                    continue

                if self.ocr_appear(O_SA_LOGIN_BTN_OCR) and open_tries == 0:
                    open_tries += 1
                    drop_y = getattr(self, '_last_email_box_y', 285)
                    logger.info('账号下拉框未展开，点击右侧下拉按钮 (865, %s)', drop_y)
                    self.device.click(x=865, y=drop_y, control_name='sa_account_dropdown_fallback')
                    time.sleep(1.0)
                    continue

                # 账号列表已打开状态
                ocrRes = dropdown_ocr.detect_and_ocr(self.device.image)
                ocrTexts = [str(ocrResItem.ocr_text).strip() for ocrResItem in ocrRes if str(ocrResItem.ocr_text).strip()]
                logger.info('账号下拉列表识别结果: %s', ocrTexts)

                # 找到该账号
                for ocrResItem in ocrRes:
                    ocr_account = str(ocrResItem.ocr_text).strip()
                    clean_account = ocr_account.replace(' ', '')
                    if clean_account.lower() != accountInfo.account.strip().lower() and not accountInfo.is_account_alias(clean_account):
                        continue
                    box_x, box_y = ocrResItem.box.mean(axis=0)
                    cx = int(dropdown_ocr.roi[0] + box_x)
                    cy = int(dropdown_ocr.roi[1] + box_y)
                    logger.info('在下拉列表中命中目标账号 %s -> (%d, %d)', ocr_account, cx, cy)
                    self.device.click(x=cx, y=cy, control_name='sa_account_dropdown_item')
                    time.sleep(1.0)
                    logger.info("account [ %s ] found", accountInfo.account)
                    return True

                # 连续两次识别结果不变说明已滑到底部
                if ocrTexts and ocrTexts == last_texts:
                    same_count += 1
                    if same_count >= 2:
                        logger.info('账号下拉列表已滑到底部，未找到 %s', accountInfo.account)
                        break
                else:
                    same_count = 0
                last_texts = ocrTexts

                # 未找到该账号
                if self.appear(self.I_SA_ACCOUNT_DROP_DOWN_ADD_ACCOUNT):
                    break
                self.device.drag((640, 500), (640, 340), swipe_duration=0.5,
                                 name='sa_account_list_scroll', point_random=(0, 0, 0, 0), hold_duration=0.2)
                time.sleep(0.8)
        logger.info("account [ %s ] not found ", accountInfo.account)
        return False

    # def loginSubmit(self, appleOrAndroid: bool):
    #     """
    #
    #     @param appleOrAndroid: 安卓平台还是苹果平台
    #     @type appleOrAndroid:   False           Apple
    #                             True            Android
    #     @return:
    #     @rtype:
    #     """
    #     self.screenshot()
    #     if not (self.appear(self.I_SA_ACCOUNT_LOGIN_BTN) and self.appear(self.I_SA_NETEASE_GAME_LOGO)):
    #         # 不在登录界面,返回失败
    #         return False
    #     self.ui_click(self.C_SA_LOGIN_FORM_LOGIN_BTN, self.I_SA_LOGIN_FORM_APPLE, 1)
    #     if appleOrAndroid:
    #         logger.info("APPLE selected")
    #         self.ui_click_until_disappear(self.I_SA_LOGIN_FORM_APPLE, 1)
    #     else:
    #         logger.info("ANDROID selected")
    #         self.ui_click_until_disappear(self.I_SA_LOGIN_FORM_ANDROID, 1)
    #     return True

    def login(self, accountInfo: AccountInfo) -> bool:
        """

        @param accountInfo:
        @type accountInfo:
        @return:    True    点击了"进入游戏"按钮
                    False   未找到相应角色
        @rtype:bool
        """
        ready = False
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.screenshot()
            if (self._login_form_visible()
                    or self._netease_logo_visible()
                    or self._switch_account_btn_visible()):
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            logger.error("Unknown Page,%s %s Login Failed", accountInfo.character, accountInfo.svr)
            return False

        #
        isAccountLogon = False
        isCharacterSelected = False
        self.O_SA_ACCOUNT_ACCOUNT_SELECTED.keyword = accountInfo.account
        self.O_SA_LOGIN_FORM_USER_CENTER_ACCOUNT.keyword = accountInfo.account
        while 1:
            self.screenshot()
            # 处于 选择服务器界面 直接点击空白区域退出该界面 进入切换账号流程
            if self.appear(self.I_SA_CHECK_SELECT_SVR_1) or self.appear(self.I_SA_CHECK_SELECT_SVR_2):
                self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT)
                continue

            # 处于选择 苹果安卓界面
            if self.appear(self.I_SA_LOGIN_FORM_APPLE):
                btn = self.I_SA_LOGIN_FORM_ANDROID if accountInfo.apple_or_android else self.I_SA_LOGIN_FORM_APPLE
                self.ui_click_until_disappear(btn)
                isAccountLogon = True
                continue
            # 处于选择账号界面（已点击登录按钮后不再被加载提示误判回选号）
            if not isAccountLogon and self._netease_logo_visible() and not self.appear(self.I_SA_LOGIN_FORM_APPLE):
                if not accountInfo.account:
                    logger.error("param account is None,cannot switch account")
                    return False
                # 当前选择账号不是account
                if not self._is_account_selected(accountInfo):
                    # 没有找到account
                    if not self.selectAccount(accountInfo):
                        self.ui_click_until_disappear(self.C_SA_LOGIN_FORM_ACCOUNT_CLOSE_BTN,
                                                      stop=self.I_SA_NETEASE_GAME_LOGO)
                        return False
                    # selectAccount 后更新图片
                    self.screenshot()
                if self.appear_then_click(self.I_SA_ACCOUNT_LOGIN_BTN, interval=1) or self.ocr_appear_click(O_SA_LOGIN_BTN_OCR, interval=1):
                    isAccountLogon = True
                    time.sleep(1.5)
                continue
            # 在用户中心界面
            if self._switch_account_btn_visible():
                # 如果当前已登录用户就是account
                ocrRes = self.O_SA_LOGIN_FORM_USER_CENTER_ACCOUNT.ocr_single(self.device.image)
                # NOTE 由于邮箱账号@符号极易被误识别为其他,故对账号信息做预处理 便于比对
                if (accountInfo.account is None) or accountInfo.account == "" or accountInfo.is_account_alias(ocrRes):
                    logger.info("current is the account we want:ocr result %s", ocrRes)
                    isAccountLogon = True
                    self.ui_click_until_disappear(self.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN, interval=1,
                                                  stop=self.I_SA_SWITCH_ACCOUNT_BTN)
                    continue
                #
                if not self.appear_then_click(self.I_SA_SWITCH_ACCOUNT_BTN, interval=2):
                    self.ocr_appear_click(O_SA_SWITCH_ACCOUNT_BTN, interval=2)
                isAccountLogon = False
                continue
            # 在游戏登录界面 不在用户中心 不在切换账号界面
            if not (self._netease_logo_visible() or self._switch_account_btn_visible()):
                # 判断是否已经账号登录
                if not isAccountLogon:
                    self.click(self.C_SA_LOGIN_FORM_USER_CENTER)
                    continue

                # 账号登录后统一在已有角色列表中按目标服务器选择卡片。
                break
            continue

        # 切换角色失败 /未找到该角色
        # 尝试使用 选择服务器方式
        if isAccountLogon and not isCharacterSelected and accountInfo.svr is not None and accountInfo.svr != "":
            logger.info("try to find character with svrName %s", accountInfo.svr)
            isCharacterSelected = self.switch_svr(accountInfo.svr)
        if isAccountLogon and isCharacterSelected:
            # 成功登录账号 找到角色
            # self.ui_click_until_disappear(self.C_SA_LOGIN_FORM_ENTER_GAME_BTN, stop=RestartAssets.I_LOGIN_8)
            logger.info("character %s-%s account:%s %s login Success", accountInfo.character, accountInfo.svr,
                        accountInfo.account,
                        'Android' if accountInfo.apple_or_android else 'Apple')
            return True

        logger.error("character %s-%s account:%s %s login Failed", accountInfo.character, accountInfo.svr,
                     accountInfo.account,
                     'Android' if accountInfo.apple_or_android else 'Apple')
        return False

    def ui_click_until_disappear(self, click, interval: float = 1, stop: RuleImage | RuleGif = None):
        """
        重写原ui_click_until_disappear方法,增加stop参数
        点击一个按钮直到stop消失
        如果click为RuleOcr ,直接当作RuleClick点击,不会进行ocr识别,
        @param interval:
        @param click:
        @param stop:
        @type stop:
        @return:
        """
        if (isinstance(click, RuleImage) or isinstance(click, RuleGif)) and (stop is None):
            stop = click
        while 1:
            self.screenshot()
            if not self.appear(stop):
                break
            if isinstance(click, RuleImage) or isinstance(click, RuleGif):
                self.appear_then_click(click, interval=interval)
                continue
            elif isinstance(click, RuleClick):
                self.click(click, interval)
                continue
            elif isinstance(click, RuleOcr):
                self.click(click)
                continue
