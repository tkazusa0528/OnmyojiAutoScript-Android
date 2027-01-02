# This Python file uses the following encoding: utf-8
from pydantic import BaseModel, Field

from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.SwitchSoul.switch_soul_config import SwitchSoulConfig
from tasks.Component.config_base import ConfigBase, Time, dynamic_hide
from tasks.Dokan.config import AttackAccountConfig, AttackDokanMasterType, DokanBattleConfig, Scheduler


class WelfareDokanConfig(BaseModel):
    dokan_run_time: Time = Field(Time(hour=20, minute=0, second=0), description='dokan_run_time_help')
    # 攻击优先顺序: 见习=0,初级=1...
    dokan_attack_priority: int = Field(default=0, description='dokan_attack_priority_help')
    # 失败CD后自动加油
    dokan_auto_cheering_while_cd: bool = Field(default=False, description='dokan_auto_cheering_while_cd_help')
    # 正式进攻会设定 2s - 10s 的随机延迟，避免攻击间隔及其相近被检测为脚本。
    random_delay: bool = Field(default=False, description='random_delay_help')
    # 只在周一到周四开启道馆
    monday_to_thursday: bool = Field(default=True, description='monday_to_thursday_help')
    # 是否尝试开启道馆,在道馆未开启时,尝试查找合适福利寮并开启,需要有权限
    try_start_dokan: bool = Field(default=True, description='try_start_dokan')
    # 福利寮最小人数限制，默认 130
    min_people_num: int = Field(default=130, description='min_people_num_help')
    # 单次查找道馆时,最大刷新次数
    find_dokan_refresh_count: int = Field(default=7, description='find_dokan_refresh_count_help')
    # 一次性清除卡死的福利寮断点，执行后自动复位为 False
    reset_checkpoint: bool = Field(default=False, title='清除福利寮断点', description='开启后下次启动清除卡死的福利寮断点并从头开始，执行后自动恢复为关闭')
    # 仅由外部通知（如微信公告 Webhook）触发，平时不按固定时间轮询
    external_trigger_only: bool = Field(default=False, description='external_trigger_only_help')
    # 收到外部触发通知后的有效重试窗口（分钟），窗口内无视固定 dokan_run_time 保持短重试
    external_trigger_window_minutes: int = Field(default=30, description='external_trigger_window_minutes_help')
    # 收到外部触发通知时，若正在执行其他常规战斗任务，是否在单局结算后安全软抢占直接插队
    external_trigger_preempt: bool = Field(default=True, description='external_trigger_preempt_help')
    # 一次性清除当前残留的外部触发信号，开启后立即清空并自动复位为关闭
    clear_external_trigger: bool = Field(default=False, description='clear_external_trigger_help')


class WelfareProgress(BaseModel):
    # Internal checkpoint, persisted only when a welfare run starts.
    stage: str = ''
    serial: str = ''
    character: str = ''
    login_character: str = ''
    day: str = ''
    baseline: int = -1  # Legacy mail checkpoint field; no longer used for progression.
    wait_seconds: int = 0
    closed_at: str = ''


class WelfareSwitchSoulConfig(SwitchSoulConfig):
    enable_switch_by_name: bool = Field(default=True, description='enable_switch_by_name_help')

    hide_fields = dynamic_hide('enable', 'switch_group_team', 'enable_switch_by_name')


class WelfareAttackAccountConfig(AttackAccountConfig):
    attack_dokan_master: AttackDokanMasterType = Field(
        default=AttackDokanMasterType.ATTACK_ZERO_ZERO,
        description='attack_dokan_master_help',
    )


class WelfareDokan(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    dokan_config: WelfareDokanConfig = Field(default_factory=WelfareDokanConfig)
    dokan_member_battle_conf: DokanBattleConfig = Field(default_factory=DokanBattleConfig)
    dokan_owner_battle_conf: DokanBattleConfig = Field(default_factory=DokanBattleConfig)
    dokan_member_switch_soul: WelfareSwitchSoulConfig = Field(default_factory=WelfareSwitchSoulConfig)
    dokan_owner_switch_soul: SwitchSoulConfig = Field(default_factory=SwitchSoulConfig)
    attack_count_config: WelfareAttackAccountConfig = Field(default_factory=WelfareAttackAccountConfig)
    welfare_progress: WelfareProgress = Field(default_factory=WelfareProgress)

    hide_fields = dynamic_hide(
        'welfare_progress',
        'dokan_member_battle_conf',
        'dokan_owner_battle_conf',
        'dokan_owner_switch_soul',
    )
