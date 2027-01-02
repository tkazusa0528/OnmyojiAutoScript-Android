# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator
from tasks.Component.config_base import dynamic_hide


def parse_battle_preset(value: str) -> tuple[int | str, int | str]:
    """解析上阵预设分组与队伍设置。

    支持格式：
    - 位置模式：`#1,1`、`#1,5`、`#1,#5`（以 `#` 开头表示按位置序号选择；不带 `#` 的纯数字如 `1,1` 兼容旧习惯按位置解析）
    - 名称模式：`魂土,一队`、`魂土,18`（支持纯数字队名，只要前一项非 `#` 且非双纯数字）
    - 混写模式：`#1,道馆`、`道馆,#5`
    """
    raw = str(value or '').strip().replace('，', ',')
    parts = [part.strip() for part in raw.split(',')]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError('上阵预设格式应为“#组号,队号”或“组名,队名”（用逗号分隔）')

    group_raw, team_raw = parts
    leading_hash = group_raw.startswith('#')
    if leading_hash:
        group_str = group_raw[1:].strip()
        if not group_str.isdigit():
            raise ValueError('以 # 开头的预设组必须为数字位置，如 #1,1')
        group: int | str = int(group_str)
    else:
        group = group_raw

    if team_raw.startswith('#'):
        team_str = team_raw[1:].strip()
        if not team_str.isdigit():
            raise ValueError('以 # 开头的预设队伍必须为数字位置，如 #1,#5')
        team: int | str = int(team_str)
    elif leading_hash and team_raw.isdigit():
        team = int(team_raw)
    elif not leading_hash and group_raw.isdigit() and team_raw.isdigit():
        group = int(group_raw)
        team = int(team_raw)
    else:
        team = team_raw

    return group, team


class GreenMarkType(str, Enum):
    GREEN_LEFT1 = 'green_left1'
    GREEN_LEFT2 = 'green_left2'
    GREEN_LEFT3 = 'green_left3'
    GREEN_LEFT4 = 'green_left4'
    GREEN_LEFT5 = 'green_left5'
    GREEN_MAIN = 'green_main'


class GreenMarkEnum(str, Enum):
    CHOOSE = 'choose'
    NAME = 'name'


class GeneralBattleConfig(BaseModel):

    # 是否锁定阵容, 有些的战斗是外边的锁定阵容甚至有些的战斗没有锁定阵容的
    lock_team_enable: bool = Field(default=False, description='lock_team_enable_help')

    # 是否启动 预设队伍
    preset_enable: bool = Field(default=False, description='preset_enable_help')
    # 上阵预设分组设置（支持 #组号,队号 / 组名,队名 / 混写，向后兼容旧 preset_group & preset_team）
    preset_group_team: str = Field(default='#1,1', description='battle_preset_help')

    @model_validator(mode='before')
    @classmethod
    def migrate_preset(cls, data):
        if isinstance(data, dict) and 'preset_group_team' not in data:
            if 'preset_group' in data or 'preset_team' in data:
                data = dict(data)
                group = data.pop('preset_group', 1)
                team = data.pop('preset_team', 1)
                group_token = f'#{group}' if isinstance(group, int) or str(group).strip().isdigit() else str(group).strip()
                team_token = f'#{team}' if (not group_token.startswith('#') and (isinstance(team, int) or str(team).strip().isdigit())) else str(team).strip()
                data['preset_group_team'] = f'{group_token},{team_token}'
        return data

    @field_validator('preset_group_team')
    @classmethod
    def validate_preset(cls, value):
        group, team = parse_battle_preset(value)
        if isinstance(group, int) and not 1 <= group <= 7:
            raise ValueError('预设组位置应为 1-7')
        if isinstance(team, int) and not 1 <= team <= 20:
            raise ValueError('预设队伍位置应为 1-20')
        return value

    @property
    def preset_group(self) -> int | str:
        return parse_battle_preset(self.preset_group_team)[0]

    @property
    def preset_team(self) -> int | str:
        return parse_battle_preset(self.preset_group_team)[1]
    # 是否开启绿标
    green_enable: bool = Field(default=False, description='green_enable_help')
    # 绿标类型
    green_mark_type: GreenMarkEnum = Field(default=GreenMarkEnum.CHOOSE)
    # 选哪一个绿标
    green_mark: GreenMarkType = Field(default=GreenMarkType.GREEN_LEFT1, description='green_mark_help')
    # 绿标式神的名称
    green_mark_name: str = Field(default='', description='green_mark_name_help')
    # 是否启动战斗时随机点击或者随机滑动
    random_click_swipt_enable: bool = Field(default=False, description='random_click_swipt_enable_help')

    # 战斗硬超时, None 表示回退到全局战斗接管配置
    battle_timeout: int = Field(default=-1, description='battle_timeout_help', ge=-1)
    # 结算后再次回到准备界面时是否自动继续
    continuous_battle: bool = Field(default=False, description='continuous_battle_help')
    # 最大连战次数, 0 表示不限制
    max_continuous: int = Field(default=0, description='max_continuous_help', ge=0)
    # 外部可在运行期间置位, 在准备/战斗中触发快速退出
    quick_exit: bool = Field(default=False, description='quick_exit_help')

    hide_fields = dynamic_hide('continuous_battle', 'max_continuous', 'quick_exit')
