import time

from module.atom.ocr import RuleOcr
from tasks.Component.SwitchAccount.assets import SwitchAccountAssets
from tasks.base_task import BaseTask
from module.logger import logger

O_SA_SWITCH_ACCOUNT_BTN = RuleOcr(
    roi=(800, 0, 480, 320),
    area=(800, 0, 480, 320),
    mode='Full',
    method='Default',
    keyword='切换账号',
    name='sa_switch_account_btn_ocr',
)


class ExitGame(BaseTask, SwitchAccountAssets):

    def _switch_account_btn_visible(self) -> bool:
        return self.appear(self.I_SA_SWITCH_ACCOUNT_BTN) or self.ocr_appear(O_SA_SWITCH_ACCOUNT_BTN)

    def _click_switch_account_btn(self, interval: float = 3) -> bool:
        if self.appear_then_click(self.I_SA_SWITCH_ACCOUNT_BTN, interval=interval):
            return True
        return self.ocr_appear_click(O_SA_SWITCH_ACCOUNT_BTN, interval=interval)

    def exitGame(self):
        logger.info("start game exit")
        # 打开该页面比较慢 如果interval短 将发生异常
        self.ui_click(self.C_SA_EG_PROFILE_PHOTO, self.I_SA_USER_CENTER_PROFILE, 3)

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.screenshot()
            if self._switch_account_btn_visible():
                break
            self.appear_then_click(self.I_SA_USER_CENTER, interval=6)

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            self.screenshot()
            if not self._switch_account_btn_visible():
                return
            self._click_switch_account_btn(interval=3)
