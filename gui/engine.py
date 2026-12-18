"""Compile, validate and deploy configurations for the BF1BOT patch baseline."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from functools import cache
import hashlib
import json
import math
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
from statistics import mean, median
import struct
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

from gui import logging_sys as diagnostics
from gui.elite_resources import (LEGACY_AI_MINIMUM, LEGACY_PLAYER_MINIMUM, POSTSPAWN_FIRST_RELEASE,
                                 RELEASE_CATEGORY, elite_resource_version, has_legacy_postspawn_graph)
from gui.frosty_layout import patch_head
from gui.release_version import CONFIG_SCHEMA_VERSION, UPSTREAM_COMPATIBILITY, build_info, parse_version
from tools import verify_runtime_log as runtime

GUI = Path(__file__).resolve().parent
REPO = GUI.parent
BUILD_INFO = build_info(REPO)
RELEASE_VERSION = BUILD_INFO["tag"]
PACKAGED = not (REPO / "patches").is_dir() and (REPO / "files" / "bf1bot_patches.txt").is_file()
PATCHES = REPO / ("files" if PACKAGED else "patches")
PRESETS = GUI / "presets"
PROXY = REPO / ("files" if PACKAGED else "proxy")
CAVE_START, CAVE_END = 0x22725C, 0x227FFF  # inclusive
PATCH_FILE, SPOT_FILE, MOD_FILE = "bf1bot_patches.txt", "bf1bot_spot.ini", "config.txt"
MAP_FILE = "MapList.txt"
PROXY_FILE, LOG_FILE = "dinput8.dll", "bf1bot_patch.log"
TWEAK_FILE = "bf1bot_tweaks.ini"
NAME_FILE = "bf1bot_names.txt"
DEPLOY_FILES = (TWEAK_FILE, PATCH_FILE, SPOT_FILE, MOD_FILE, MAP_FILE, PROXY_FILE, NAME_FILE)
# Pristine snapshot taken once, before this console first writes anything. The
# 208 MB game executable and the credential-bearing config.txt stay out of it.
VANILLA_DIR = "bf1bot_vanilla_backup"
VANILLA_FILES = (PROXY_FILE, "bf1bot.dll", PATCH_FILE, SPOT_FILE, TWEAK_FILE, MAP_FILE)
# Marker files a BF1BOT_3779779 offline mod archive must provide.
OFFLINE_MOD_REQUIRED = ("BF1OFFLINE.exe", "2042LSX.dll", "dinput8.dll")
OFFLINE_MOD_MIN_BYTES = 1_000_000
OFFLINE_MOD_MAX_BYTES = 4 * 1024 ** 3
GAME_FILES = ("BF1OFFLINE.exe", PROXY_FILE, "bf1bot.dll", PATCH_FILE, SPOT_FILE, MOD_FILE, MAP_FILE,
              TWEAK_FILE, LOG_FILE, "reports")
BUILTINS = ("v34_default", "vanilla_conservative", "no_mortar_infantry", "intense_battlefield",
            "training_range", "stock_gameplay")
WRITE_LOCK = threading.RLock()
BASELINE_PATH = GUI / "baseline_v35.json"
PARAM_COMMENT = "# bf1bot-gui dormant parameters: "
RVA = re.compile(r"0x[0-9a-f]{1,8}", re.IGNORECASE)
BYTE_LIST = re.compile(r"(?:[0-9a-f]{2}|\?\?)(?:[ \t,]+(?:[0-9a-f]{2}|\?\?))*", re.IGNORECASE | re.ASCII)
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
GAME_MODES = ("Conquest0", "Breakthrough0", "Rush0", "Domination0", "TeamDeathMatch0", "Frontlines0", "AirAssault0")
# Only these gameplay keys may cross the config.txt / browser boundary.
BOT_COUNT_KEY = "Count"
BOT_SWITCHES = (
    "Combat", "Grenades", "Mortars", "BayonetCharge", "Support", "ArmorResponse",
    "DefenderCounterattack", "Vehicles", "VehicleDeploy", "VehicleDrive", "Aircraft",
    "AircraftCombat", "Cavalry", "Behemoths", "WaterTransport", "Squad", "AutoBoard",
    "Navigate", "Traverse", "SwimAssault", "MajorRoutes",
)
# MapList.txt is the only place the offline server accepts a game mode from.
MAP_LINE = re.compile(r"([^;\r\n]*);([^;\r\n]*);(.*)")
MODULE_LABELS = {
    "dense_contact": "进点投掷节奏", "driver_retry": "弃车重试冷却",
    "grenades": "手雷投掷", "support": "医疗与弹药支援", "vehicle_crew": "载具席位补充",
    "autoboard": "存活人机自动上车", "mortar_nerf": "迫击炮限制",
    "aircraft_anti_aa": "飞机优先对付防空炮", "dynamic_deploy": "动态部署",
    "fixed_weapons": "定点武器", "frontline_fix": "前线推进修正", "stuck_recovery": "卡死脱困",
    "vault_optimization": "翻越阈值优化",
}


class ConfigError(ValueError):
    def __init__(self, *errors, category=None):
        self.error_category = category
        self.errors = list(errors)
        super().__init__("; ".join(errors))


def field(kind, default, description, *, bounds=None, choices=None):
    result = dict(type=kind, default=default, description=description)
    if bounds:
        result.update(min=bounds[0], max=bounds[1])
    if choices:
        result["choices"] = list(choices)
    return result


def integer(default, minimum, maximum, description):
    return field("int", default, description, bounds=(minimum, maximum))


def decimal(default, minimum, maximum, description):
    return field("float", default, description, bounds=(minimum, maximum))


def boolean(default, description):
    return field("bool", default, description)


PARAMETERS = {
    "dense_contact": {}, "driver_retry": {},
    "grenades": {
        "max_distance_m": field("enum", 40, "入口和投掷前的距离上限（米）", choices=(36, 38, 40, 50)),
        "contact_mode": field("enum", "fast", "fast 为 0.8 / 0.4 秒，stock 为 5.0 / 2.25 秒", choices=("fast", "stock")),
        "min_targets": integer(1, 1, 4, "目标数门槛，保留原生特殊分支修正"),
        "cooldown_ticks": integer(20, 10, 120, "准备、重置和取消的基础冷却（tick）"),
    },
    "support": {
        "heal_health_threshold": decimal(95.0, 50.0, 99.0, "低于此血量时允许医疗支援"),
        "search_radius_m": decimal(15.0, 6.0, 30.0, "队友支援搜索半径（米），原版 9 米"),
        "max_vertical_diff_m": decimal(4.0, 1.5, 10.0, "支援目标高度差上限（米）"),
        "ammo_reserve_threshold": integer(40, 5, 100, "备弹不超过此值时允许补给；原版 15"),
        "cooldown_ticks": integer(360, 120, 1200, "医疗与弹药支援冷却（tick，60 tick 约 1 秒）"),
        "remove_heal_score_bias": boolean(True, "移除医疗评分偏置"),
    },
    "vehicle_crew": {
        "max_seat_limit": integer(8, 2, 8, "补员时扫描的最大席位数"),
    },
    "autoboard": {
        "max_horizontal_m": decimal(5.0, 2.0, 15.0, "允许上车的水平距离上限（米）"),
        "max_altitude_m": decimal(3.0, 1.0, 10.0, "允许上车的高度差上限（米）"),
        "team_vehicle_cap": integer(14, 4, 32, "达到此队伍载具计数时跳过自动上车"),
    },
    "mortar_nerf": {
        "team_limit": integer(1, 0, 8, "每队迫击炮上限。0 禁止人机通过此部署路径部署迫击炮，原版上限为 8。"),
        "aim_accuracy_pct": integer(65, 0, 100, "100 使用原有瞄准精度。数值越低，每发炮弹的瞄准偏差越大。0 为最大偏差。"),
        "disable_auto_refill": boolean(True, "禁止自动补弹，打空后请求离座"),
        "dismount_cooldown_ticks": integer(1350, 120, 3600, "离座冷却基础值（tick）"),
        "failed_deploy_cooldown_ticks": integer(1350, 150, 3600, "部署失败后的冷却（tick）"),
        "poll_interval_ticks": integer(90, 24, 120, "轮询间隔（tick）"),
        "post_shot_ticks": integer(120, 60, 127, "射击之后的等待（tick）"),
        "no_discharge_retry_ticks": integer(120, 60, 127, "未出弹后的重试间隔（tick）"),
    },
    "aircraft_anti_aa": {
        "aa_acquisition_range_m": decimal(1250.0, 400.0, 2000.0, "飞机炮手搜索有人防空炮的距离（米）"),
        "aa_priority_bonus": decimal(500.0, 0.0, 1500.0, "有人防空炮的目标评分加成"),
    },
    "dynamic_deploy": {
        "near_best_ratio": decimal(0.75, 0.40, 1.00, "候选据点分数至少达到最佳分数的比例"),
        "crowding_weight": decimal(2.0, 0.5, 5.0, "部署点拥挤惩罚权重"),
        "crowding_cap": decimal(40.0, 10.0, 100.0, "部署点拥挤惩罚上限"),
    },
    "fixed_weapons": {
        "allow_heavy_mg": boolean(True, "允许人机登上定点重机枪。关闭后仍可使用防空炮、野战炮和攻城炮。"),
        "use_frequency_pct": integer(150, 0, 200, "100 使用原有选择频率。调低可减少人机主动占用，调高会优先考虑附近可用炮位并提高每队操作数量上限。0 禁止新占用。"),
        "no_target_approach_m": decimal(15.0, 5.0, 30.0, "无目标时允许接近的水平距离（米）"),
        "standby_hold_m": decimal(18.0, 8.0, 35.0, "待机接近允许的水平距离（米）"),
        "max_height_diff_m": decimal(6.0, 2.0, 12.0, "定点武器允许的高度差（米）"),
    },
    "frontline_fix": {},
    "stuck_recovery": {
        "sample_seconds": decimal(0.65, 0.30, 1.50, "卡死检测采样间隔（秒）"),
        "min_progress_m": decimal(0.25, 0.10, 0.60, "每次采样要求的最小位移（米）"),
        "total_stall_seconds": decimal(1.80, 0.80, 4.00, "触发脱困的累计停滞时间（秒）"),
        "obstruction_retry_ticks": integer(8, 4, 30, "障碍探测后的重试间隔（tick）"),
        "vault_fail_repath_ticks": integer(12, 4, 45, "翻越失败后的重寻路间隔（tick）"),
        "prefer_lateral_detour": boolean(True, "优先尝试原生几何检测允许的侧向绕行角"),
    },
    "vault_optimization": {
        "low_motion_trigger_seconds": decimal(0.33, 0.15, 1.20, "常规前进路线触发低探测线的连续低位移时长（秒）"),
        "low_probe_height_m": decimal(0.42, 0.25, 0.65, "动态压低后的前向探测线高度（脚下起算，米）"),
        "low_motion_step_m": decimal(0.02, 0.005, 0.10, "低位移采样阈值（米，达到或超过即清零计时）"),
        "candidate_min_height_m": decimal(0.28, 0.15, 0.50, "原生翻越候选障碍高度下限（米）"),
        "candidate_max_height_m": decimal(2.85, 1.80, 3.50, "原生翻越候选障碍高度上限（米）"),
        "success_cooldown_ticks": integer(39, 15, 90, "成功翻越后的冷却（tick）"),
        "probe_retry_ticks": integer(8, 4, 30, "探测重试冷却基数（tick，实际带 +0..5 抖动）"),
    },
}
WEAPON_INI_PARAMETERS = (("mortar", "mortar_nerf", "aim_accuracy_pct"),
                         ("fixed_weapons", "fixed_weapons", "use_frequency_pct"))

RULE_PARAMETERS = {
    "upstream_only": boolean(False, "只加载原版 BF1BOT，不安装本补丁的钩子或调度设置。"),
    "faction_weapons": field("enum", "off", "宽松优先本阵营和共用武器，找不到时沿用原池；严格排除敌方和未收录武器。",
                             choices=("off", "loose", "strict")),
    "team1_faction": field("enum", "entente", "按地图设置队伍 1，队伍 2 自动使用另一阵营。",
                           choices=("entente", "central")),
    **{f"class_weight_{key}": integer(25, 0, 100, "按相对权重分配可用兵种。0 禁用，旧禁用开关优先。")
       for key in ("assault", "medic", "support", "scout")},
    "prefer_antitank_gadgets": boolean(False, "突击兵优先选合法的反坦克装备，没有时保留原生选择。"),
    "prefer_smoke_grenade": integer(0, 0, 100, "每次步兵配装优先选择烟雾手雷的概率（%）。"),
    "player_damage_dealt_percent": integer(100, 25, 300, "本地玩家造成的士兵伤害，相对于全局倍率。"),
    "player_damage_taken_percent": integer(100, 25, 300, "本地玩家承受的士兵伤害。50% 可承受约两倍伤害，不改最大生命值。"),
    "ai_damage_percent": integer(100, 25, 300, "人机对人机的伤害，相对于全局倍率。"),
    "shotgun_reaction_ms": integer(0, 0, 800, "8 米内，手持霰弹枪的人机刚发现你时，至少等这段时间才开第一枪。0 恢复原版。"),
    "smoke_sight": boolean(False, "视线穿过手雷烟雾时，人机近处会间歇盲射，超过 6 米会停火。"),
    "prefer_ammo_crate": boolean(False, "支援兵在可用装备中优先选弹药箱，并沿用原生缺弹检测及投放冷却。"),
    "random_bot_names": boolean(False, "为新建人机分配随机呼号。同一次游戏中，每个名册位置的名字固定。"),
    **{f"ban_{key}": boolean(False, f"普通 AI 步兵重新部署时禁用{label}，至少保留一个兵种。")
       for key, label in (("assault", "突击兵"), ("medic", "医疗兵"), ("support", "支援兵"), ("scout", "侦察兵"))},
    "banned_weapons": field("weapon_ids", "", "输入主、副武器的型号目录名或变体资源名，用英文逗号分隔。例如 RemingtonM10, ColtM1911。最多 256 项。"),
    "banned_gadgets": field("gadget_ids", "", "逐项禁用普通 AI 步兵携带的道具：填型号目录名或变体资源名，用英文逗号分隔。例如 FlareGun, Mortar。最多 64 项。"),

    "soldier_damage_percent": integer(100, 50, 200, "玩家和 AI 士兵受到的正伤害，100% 为原版，200% 为双倍。原生防护和友伤规则继续生效。"),
}
MAX_BANNED_WEAPONS = 256
MAX_BANNED_GADGETS = 64
ELITE_CLASSES = {"Sentry": "哨兵", "Flamethrower": "喷火兵", "AntiTank": "坦克猎手", "Raider": "战壕奇兵", "Runner": "Runner"}
ELITE_PARAMETERS = {
    "enabled": boolean(False, "启用配套 .fbmod 后，服务器在 AI 出生时发放所选精英兵的装备。"),
    "player_enabled": boolean(False, "在部署地图底部的职业栏选择精英兵，例如「战壕奇兵」，并使用该职业的整套装备。"),
    "max_per_team": integer(1, 0, 256, "各队独立计数。0 表示不部署。"),
    "respawn_cooldown_s": integer(120, 0, 2**32 - 1, "原持有人重新配装或离开名单后，名额冷却的秒数。0 表示不冷却。"),
    "classes": field("elite_classes", "Sentry,Flamethrower", "仅从勾选的职业中选择。全不选时不部署。") | {"choices": ELITE_CLASSES},
}
TWEAK_OPERATIONS_PARAMETERS = {
    "defender_reinforcements": boolean(True, "行动模式：在保留驻守的前提下，增援受压的友方据点。"),
}
RESPAWN_PARAMETERS = {
    "enabled": boolean(False, "部署配置后，从配置台或「启动离线游戏.bat」重新启动游戏。") | {"label": "自定义整局重生时间"},
    "seconds": decimal(15, 0, 86400, "按 15 秒基础时间换算，可填小数。模式自身的基础时间会影响实际等待，选点和部署也需要时间。") | {"label": "重生等待（秒，按 15 秒基准）"},
    "apply_to_bots": boolean(True, "关闭后保留填写的秒数，玩家与人机均沿用模式原有的基础等待。人机额外等待可单独设置。") | {"label": "允许同时修改人机重生时间"},
    "bot_extra_seconds": integer(0, 0, 86400, "已阵亡的人机获准部署后，再等待这些秒数。0 表示立即交还原生部署流程。此项可单独启用。") | {"label": "仅人机额外等待（秒）"},
}
VEHICLE_CLAIM_GROUPS = {
    "地面载具与战马": (
        ("heavy_tank", "重型坦克（A7V）", 50), ("landship", "陆行舰（Mark V）", 50),
        ("light_tank", "轻型坦克（FT-17）", 50), ("assault_tank", "突击坦克（圣沙蒙）", 50),
        ("artillery_truck", "火炮卡车", 100), ("assault_truck", "突击卡车", 100),
        ("armored_car", "装甲车", 100), ("motorcycle", "摩托车", 100),
        ("ground_transport", "其他地面运输载具", 100), ("horse", "战马", 100)),
    "飞机与飞艇": (
        ("fighter", "战斗机", 100), ("attack_plane", "攻击机", 100), ("bomber", "轰炸机", 100),
        ("heavy_bomber", "重型轰炸机", 100), ("coastal_airship", "沿岸飞艇", 100)),
    "舰艇与战争巨兽": (
        ("torpedo_boat", "鱼雷艇", 100), ("landing_craft", "登陆艇", 100),
        ("destroyer", "驱逐舰", 100), ("behemoth", "战争巨兽", 100)),
    "固定武器": (
        ("stationary_mg", "固定机枪", 100), ("stationary_aa", "固定防空炮", 100),
        ("stationary_gun", "野战炮与攻城炮", 100)),
}
VEHICLE_CLAIM_PARAMETERS = {
    key: integer(default, 0, 100,
                 "原版人机的常规部署不选择重型轰炸机。此比例只在已有驾驶请求经过本补丁时生效。"
                 if key == "heavy_bomber" else "") | {"label": label, "group": group}
    for group, items in VEHICLE_CLAIM_GROUPS.items() for key, label, default in items
}
PERFORMANCE_PARAMETERS = {
    "prefer_vcache_or_pcores": field("enum", "auto",
        "自动/软优选：在大小核或非对称三级缓存 CPU 上使用 Windows CPU Sets，保留硬亲和性；"
        "同构 CPU 或接口不可用时沿用系统调度。强制会限制可用核心。",
        choices=("auto", "soft", "force", "all", "off")),
    "high_precision_timer": boolean(True, "请求 1 毫秒计时精度，可能增加耗电；不改变游戏更新频率。"),
    "spread_infantry_path_work": boolean(True, "多名步兵同时寻路时，分几次更新完成较长路线。关闭后每次搜索使用原版时间片，CPU 瞬时占用更高。"),
    "boost_priority": integer(0, 0, 2, "进程优先级：0 不提升（默认），1 高于正常，2 高。CPU 被其他程序抢占时可提升。"),
    "disable_power_throttling": boolean(True, "关闭 Windows 的进程节能节流（EcoQoS），避免游戏被系统降频压速。"),
}
AIRCRAFT_PARAMETERS = {
    "fixed_aa_pause_ticks": integer(24, 0, 31,
        "定点防空炮对空射击时，每 32 个模拟 tick 里停火的 tick 数（各炮位按人机编号错开）。"
        "0 为原版节奏，数值越大防空炮越弱；24 相当于削减约 75% 的持续火力。"),
}
INFANTRY_BANS = ("ban_assault", "ban_medic", "ban_support", "ban_scout")
def operations_ticket(minimum, description):
    """A ticket override: -1 keeps the stock value, otherwise the native 16-bit range."""
    return integer(-1, minimum, 65535, description) | {"stock": -1}


# The native reader accepts -1 or 1..65535 for the four battalion counts, and
# -1 or 0..65535 for the two derived budgets. Anything else falls back to -1.
OPERATIONS_PARAMETERS = {
    "InitialTickets": operations_ticket(1, "行动模式每批次兵力的初始票数（1–65535）。-1 使用原版数值。"),
    "Battalion2Tickets": operations_ticket(1, "第二批次兵力的票数（1–65535）。-1 使用原版数值。"),
    "Battalion3Tickets": operations_ticket(1, "第三批次兵力的票数（1–65535）。-1 使用原版数值。"),
    "Battalion4Tickets": operations_ticket(1, "第四批次兵力的票数（1–65535）。-1 使用原版数值。"),
    "SectorMinimumTickets": operations_ticket(0, "进攻方进入新区域时补足到的最少票数（0–65535）。-1 使用原版数值。"),
    "RetreatKillTickets": operations_ticket(0, "击毙一名尚未撤走的防守方返还的票数（0–65535）。-1 使用原版数值。"),
}
OPERATIONS_SECTION = "operations"
OPERATIONS_HEADER = "Operations"
MOD_FIELDS = {
    "AimErrorPercent": integer(None, 0, 400, "0 稳准 / 100 原版 / 400 描边"),
    "MaxVehicleCrewPerTeam": integer(None, 0, 255, "每队载具乘员上限"),
    "UnlockAll": boolean(None, "解锁玩家装备"),
}
GAME_KEYS = {"bots": {key.casefold() for key in (*BOT_SWITCHES, "Count", "AimErrorPercent", "MaxVehicleCrewPerTeam")},
             "player": {"unlockall"}, "operations": {key.casefold() for key in OPERATIONS_PARAMETERS}}

SPOT_PARAMETERS = {
    "enable_auto_spot": boolean(True, "启用主动标记。文件缺少此键时代理默认关闭。"),
    "spot_infantry_range_m": integer(175, 30, 350, "步兵标记距离（米）"),
    "spot_vehicle_range_m": integer(425, 50, 800, "载具标记距离（米）"),
    "spot_aa_range_m": integer(500, 50, 1000, "防空炮标记距离（米）"),
    "spot_bot_cooldown_ms": integer(6000, 1000, 30000, "同一人机的标记冷却（毫秒）"),
    "spot_target_cooldown_ms": integer(7500, 1000, 30000, "同一目标的标记冷却（毫秒）"),
    "spot_max_per_sec": integer(6, 0, 240, "全局每秒最多调用原生标记的次数（0 = 关闭该限流）"),
    "spot_min_interval_ms": integer(150, 0, 5000, "两次原生标记调用之间的最小间隔（毫秒，0 = 关闭）"),
    "spot_fail_cooldown_ms": integer(2500, 0, 30000, "原生标记被引擎拒绝后的冷却（毫秒，0 = 关闭）"),
    "spot_mounted_interval_ms": integer(250, 0, 5000, "乘员射线标记两轮之间的最小间隔（毫秒，0 = 关闭）"),
}
RESERVED_EXTENSIONS = (
    dict(id="primary_weapon_rules", title="主武器扩展包", status="reserved",
         description="可安装额外的主武器规则包。"),
    dict(id="secondary_weapon_rules", title="副武器扩展包", status="reserved",
         description="可安装额外的副武器规则包。"),
    dict(id="special_throwable_rules", title="特殊投掷物细化规则", status="reserved",
         description="需要对闭源模组的投掷物分类及各分支进行逆向验证。"),
)


def rva_text(rva):
    return f"0x{rva:X}"


def hex_bytes(data):
    return data.hex(" ").upper()


def defaults(fields):
    return {key: spec["default"] for key, spec in fields.items()}


def json_text(value, *, indent=2):
    return json.dumps(value, ensure_ascii=False, indent=indent, allow_nan=False) + "\n"


def _reject_json_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def read_json(path, *, strict=False):
    return json.loads(path.read_text(encoding="utf-8-sig"),
                      parse_constant=_reject_json_constant if strict else None)


@cache
def _baseline():
    return read_json(BASELINE_PATH)


def baseline_rows():
    """Fresh copies in the exact original table order."""
    return [{key: value for key, value in row.items() if key != "module"} for row in _baseline()["patches"]]


def _canonical_groups():
    groups = {name: {} for name in PARAMETERS}
    for row in _baseline()["patches"]:
        groups[row["module"]][int(row["rva"], 16)] = row
    return groups


@dataclass(frozen=True)
class Operand:
    rva: int
    offset: int
    fmt: str
    prefix: str = ""
    squared: bool = False

    @property
    def size(self):
        return struct.calcsize(self.fmt)

    def encode(self, value):
        return struct.pack(self.fmt, value * value if self.squared else value)

    def decode(self, raw):
        data = raw[self.offset:self.offset + self.size]
        value, = struct.unpack(self.fmt, data)
        if self.fmt != "<f":
            return value
        if not math.isfinite(value) or (self.squared and value < 0):
            raise ConfigError(f"{rva_text(self.rva)} contains an invalid float operand")
        if self.squared:
            value = math.sqrt(value)
        # Recover a readable decimal that encodes to the installed float32 bytes.
        for precision in range(1, 18):
            candidate = float(format(value, f".{precision}g"))
            if self.encode(candidate) == data:
                return candidate
        raise ConfigError(f"{rva_text(self.rva)} contains an unrepresentable float operand")


# Prefixes end at the editable immediate. Offsets are relative to each patch row.
OPERANDS = {
    "grenades": {
        "min_targets": (Operand(0x11D2B4, 2, "<b", "83 C1"),),
        "cooldown_ticks": (Operand(0x11CFCE, 3, "<b", "48 83 C1"),
                           Operand(0x11CC4B, 3, "<b", "48 83 C1"),
                           Operand(0x11CF08, 3, "<b", "48 83 C0")),
    },
    "support": {
        "heal_health_threshold": (Operand(0x227800, 0, "<f"),),
        "search_radius_m": (Operand(0x227804, 0, "<f"),),
        "max_vertical_diff_m": (Operand(0x227808, 0, "<f"),),
        "ammo_reserve_threshold": (Operand(0x11F00B, 2, "<b", "83 F8"),),
        "cooldown_ticks": (Operand(0x11F70F, 1, "<I", "B9"),),
    },
    "vehicle_crew": {
        "max_seat_limit": (Operand(0x7D4DC, 1, "<I", "B9"), Operand(0x7D4E1, 2, "<b", "83 FE"),
                           Operand(0x7D565, 2, "<b", "83 FE"), Operand(0x7D568, 1, "<I", "B9")),
    },
    "autoboard": {
        # mov r8d, float32(range ** 2); 0x227741 computes dx² + dz² and compares it to r8d.
        "max_horizontal_m": (Operand(0x2274C0, 17, "<f", "41 B8", squared=True),),
        "max_altitude_m": (Operand(0x22778A, 0, "<f"),),
        # cmp eax, imm8; jae 0x2276a5 after the stock vehicle count read.
        "team_vehicle_cap": (Operand(0x227570, 4, "<b", "83 F8"),),
    },
    "mortar_nerf": {
        # The deployment cap and the native min/count used for reporting must agree.
        "team_limit": (Operand(0x11DC02, 1, "<I", "B9"), Operand(0x11E25A, 1, "<I", "BB"),
                       Operand(0x11E262, 2, "<b", "83 F8")),
        "dismount_cooldown_ticks": (Operand(0x227B1D, 2, "<I", "48 05"),),
        "failed_deploy_cooldown_ticks": (Operand(0x11DAF2, 2, "<I", "48 05"),),
        "poll_interval_ticks": (Operand(0x11DB4F, 3, "<b", "48 83 C2"),),
        "post_shot_ticks": (Operand(0x8E715, 3, "<b", "48 83 C0"),),
        "no_discharge_retry_ticks": (Operand(0x8EDC9, 3, "<b", "48 8D 46"),),
    },
    "aircraft_anti_aa": {
        "aa_acquisition_range_m": (Operand(0x227BDB, 0, "<f"),),
        "aa_priority_bonus": (Operand(0x227BDB, 4, "<f"),),
    },
    "dynamic_deploy": {
        "near_best_ratio": (Operand(0x227A02, 0, "<f"),),
        "crowding_weight": (Operand(0x227A02, 4, "<f"),),
        "crowding_cap": (Operand(0x227A02, 8, "<f"),),
    },
    "fixed_weapons": {
        "no_target_approach_m": (Operand(0x227A80, 18, "<f", "41 B8", squared=True),),
        "standby_hold_m": (Operand(0x227AA8, 17, "<f", "41 B8", squared=True),),
        "max_height_diff_m": (Operand(0x227ACF, 18, "<f", "B8"),),
    },
    "stuck_recovery": {
        "sample_seconds": (Operand(0x227DF0, 32, "<f"),),
        "min_progress_m": (Operand(0x227DF0, 36, "<f"),),
        "total_stall_seconds": (Operand(0x227DF0, 40, "<f"),),
        "obstruction_retry_ticks": (Operand(0xE9492, 3, "<b", "48 83 C0"),),
        "vault_fail_repath_ticks": (Operand(0xF51C2, 1, "<I", "BA"),),
    },
    "vault_optimization": {
        "low_motion_trigger_seconds": (Operand(0x227E7C, 0, "<f"),),
        "low_probe_height_m": (Operand(0x227E7C, 4, "<f"),),
        "low_motion_step_m": (Operand(0x227E7C, 8, "<f"),),
        "candidate_min_height_m": (Operand(0x227E7C, 12, "<f"),),
        "candidate_max_height_m": (Operand(0x227E7C, 16, "<f"),),
        "success_cooldown_ticks": (Operand(0xF5165, 1, "<I", "B9"),),
        "probe_retry_ticks": (Operand(0xF5AFD, 3, "<b", "48 83 C1"),),
    },
}
GRENADE_CONSTANTS = {36: 0x273570, 38: 0x273574, 40: 0x229158, 50: 0x273588}
GRENADE_DISTANCE = {0x11CF43: bytes.fromhex("0F 2F 35"), 0x11D219: bytes.fromhex("F3 44 0F 10 0D")}
OPTIONAL_ROWS = {
    "grenades": {"contact_mode": ("fast", "stock", (0x11D2D5, 0x11D2CB))},
    "support": {"remove_heal_score_bias": (True, False, (0x11EFED,))},
    "mortar_nerf": {"disable_auto_refill": (True, False, (0x8E74A,))},
    "fixed_weapons": {"allow_heavy_mg": (True, False, (0x6C9D4, 0x6CC15, 0xD23BE, 0x83DC0))},
    "stuck_recovery": {"prefer_lateral_detour": (True, False, (0x13DD3C, 0x13DD47))},
}


def _tokens(value):
    if not isinstance(value, str) or not BYTE_LIST.fullmatch(value.strip(" \t")):
        raise ConfigError("expected two-digit hex bytes or ?? wildcards separated by spaces or commas")
    return re.split(r"[ \t,]+", value.strip(" \t").upper())


def _row_key(row):
    return tuple(_tokens(row[key]) for key in ("expect", "bytes"))


def _index_rows(rows):
    index, lengths, errors = {}, {}, []
    if len(rows) > 512:
        errors.append("patch table exceeds the proxy limit of 512 rows")
    for line, row in enumerate(rows, 1):
        try:
            if not isinstance(row, dict) or not isinstance(row.get("rva"), str) or not RVA.fullmatch(row["rva"]):
                raise ConfigError("invalid RVA (expected 0x followed by 1–8 hex digits)")
            rva = int(row["rva"], 16)
            expect, replacement = _row_key(row)
            if not 1 <= len(expect) == len(replacement) <= 96:
                raise ConfigError("EXPECT and BYTES must have the same length in 1..96")
            if rva + len(expect) > 2**32:
                raise ConfigError("row goes past the 32-bit RVA space")
            if rva <= CAVE_END and rva + len(expect) > CAVE_START:
                if rva < CAVE_START or rva + len(expect) > CAVE_END + 1:
                    raise ConfigError("row crosses the mapped code-cave boundary")
                if expect != ["00"] * len(expect):
                    raise ConfigError("code-cave rows must expect zero-filled stock bytes")
            why = row.get("why", "")
            if not isinstance(why, str) or re.search(r"[\x00-\x1f\x7f]", why):
                raise ConfigError("comment contains an invalid character")
            safe_row = dict(rva=rva_text(rva), expect=" ".join(expect), bytes=" ".join(replacement), why=why)
            if len(_patch_line(safe_row).encode("utf-8")) > 1020:
                raise ConfigError("row exceeds the proxy line buffer")
            if rva in index:
                raise ConfigError(f"duplicate and overlapping RVA {rva_text(rva)}")
            index[rva] = safe_row
            lengths[rva] = len(expect)
        except (ConfigError, KeyError) as exc:
            errors.append(f"row {line}: {exc}")
    end = 0
    for rva in sorted(lengths):
        if rva < end:
            errors.append(f"overlapping row at {rva_text(rva)}")
        end = max(end, rva + lengths[rva])
    return index, lengths, errors


def _patch_line(row):
    return f'{row["rva"]} | {row["expect"]} | {row["bytes"]} | {row.get("why", "")}'


def _encode_module(module, settings, canonical):
    if not settings["enabled"]:
        return {}
    omit = {rva for key, (on, _, rvas) in OPTIONAL_ROWS.get(module, {}).items()
            if settings[key] != on for rva in rvas}
    encoded = {rva: bytearray.fromhex(row["bytes"]) for rva, row in canonical.items() if rva not in omit}
    for key, operands in OPERANDS.get(module, {}).items():
        for operand in operands:
            offset = operand.offset
            encoded[operand.rva][offset:offset + operand.size] = operand.encode(settings[key])
    if module == "grenades":
        target = GRENADE_CONSTANTS[settings["max_distance_m"]]
        for rva, opcode in GRENADE_DISTANCE.items():
            disp = target - (rva + len(opcode) + 4)
            encoded[rva] = opcode + struct.pack("<i", disp)
    return {rva: hex_bytes(data) for rva, data in encoded.items()}


def _verify_baseline():
    groups = _canonical_groups()
    snapshot = _baseline()
    counts = {module: len(rows) for module, rows in groups.items()}
    if snapshot["version"] != "v3.5" or counts != snapshot["modules"] or sum(counts.values()) != 113:
        raise RuntimeError("invalid v3.5 baseline partition")
    _, _, errors = _index_rows(baseline_rows())
    if errors:
        raise RuntimeError("invalid v3.5 baseline: " + "; ".join(errors))
    for module, rows in groups.items():
        for operands in OPERANDS.get(module, {}).values():
            for operand in operands:
                raw = bytes.fromhex(rows[operand.rva]["bytes"])
                prefix = bytes.fromhex(operand.prefix)
                if (operand.offset + operand.size > len(raw) or
                        raw[operand.offset-len(prefix):operand.offset] != prefix):
                    raise RuntimeError(f"operand signature mismatch at {rva_text(operand.rva)}")
        encoded = _encode_module(module, dict(enabled=True, **defaults(PARAMETERS[module])), rows)
        if encoded != {rva: row["bytes"] for rva, row in rows.items()}:
            raise RuntimeError(f"default operands do not reproduce {module}")


def _load_extensions():
    extensions = {}
    occupied = baseline_rows()
    for path in sorted((PATCHES / "extensions").glob("*.json")):
        try:
            spec = read_json(path)
            if not isinstance(spec, dict):
                raise ConfigError("extension must be an object")
            extension_id = spec.get("id", path.stem)
            if not isinstance(extension_id, str) or not ID.fullmatch(extension_id) or extension_id in extensions:
                raise ConfigError("invalid or duplicate extension ID")
            rows = spec.get("patches")
            if not isinstance(rows, list) or not rows:
                raise ConfigError("patches must be a nonempty array")
            parsed, _, errors = _index_rows(occupied + rows)
            if errors:
                raise ConfigError(*errors)
            requires = spec.get("requires_modules", [])
            if not isinstance(requires, list) or any(not isinstance(name, str) or name not in PARAMETERS for name in requires):
                raise ConfigError("requires_modules must contain known module IDs")
            required_rows = spec.get("requires_rows", [])
            if not isinstance(required_rows, list) or any(
                not isinstance(addr, str) or not RVA.fullmatch(addr) or int(addr, 16) not in parsed
                for addr in required_rows
            ):
                raise ConfigError("requires_rows must contain known, allocated patch RVAs")
            title, description = spec.get("title", extension_id), spec.get("description", "")
            if not isinstance(title, str) or not isinstance(description, str):
                raise ConfigError("title and description must be strings")
            enabled = spec.get("default", False)
            if not isinstance(enabled, bool):
                raise ConfigError("default must be a boolean")
            extensions[extension_id] = dict(id=extension_id, title=title, description=description, default=enabled,
                                            status="available", requires_modules=requires,
                                            requires_rows=[rva_text(int(addr, 16)) for addr in required_rows],
                                            patches=[parsed[int(row["rva"], 16)] for row in rows])
            occupied += rows
        except (OSError, ValueError) as exc:
            raise ConfigError(f"extension {path.name}: {exc}") from exc
    return extensions


def default_config(extensions=None):
    if extensions is None:
        extensions = _load_extensions()
    return {
        "modules": {name: dict(enabled=True, **defaults(fields)) for name, fields in PARAMETERS.items()},
        "spot": defaults(SPOT_PARAMETERS),
        "rules": defaults(RULE_PARAMETERS),
        "elite_kits": defaults(ELITE_PARAMETERS),
        "tweak_operations": defaults(TWEAK_OPERATIONS_PARAMETERS),
        "performance": defaults(PERFORMANCE_PARAMETERS),
        "aircraft": defaults(AIRCRAFT_PARAMETERS),
        "respawn": defaults(RESPAWN_PARAMETERS),
        "vehicle_claims": defaults(VEHICLE_CLAIM_PARAMETERS),
        "bot_names": None,
        "mod_config": {"bots": None, "bots_switches": dict.fromkeys(BOT_SWITCHES), **dict.fromkeys(MOD_FIELDS)},
        "map_list": {"mode": None},
        "operations": defaults(OPERATIONS_PARAMETERS),
        "weapon_extensions": {key: True for key, entry in extensions.items() if entry["default"]},
        "mortar_enabled": True,
    }


def _object(value, allowed, path):
    if not isinstance(value, dict):
        raise ConfigError(f"{path} must be an object")
    unknown = value.keys() - allowed
    if unknown:
        raise ConfigError(f"{path} has {len(unknown)} unknown key(s)")
    return value


def _check_field(value, spec, path):
    kind = spec["type"]
    if kind == "elite_classes":
        if not isinstance(value, str):
            raise ConfigError("精英兵职业名单须为字符串。")
        selected = set(re.findall(r"[^, \t]+", value.lower()))
        if selected - {key.lower() for key in ELITE_CLASSES}:
            raise ConfigError("精英兵职业名单包含不支持的职业。")
        return ",".join(key for key in ELITE_CLASSES if key.lower() in selected)
    if kind in ("weapon_ids", "gadget_ids"):
        if value == "":
            return ""
        limit = MAX_BANNED_WEAPONS if kind == "weapon_ids" else MAX_BANNED_GADGETS
        noun = "禁用武器" if kind == "weapon_ids" else "禁用道具"
        ids = [s.strip(" \t") for s in value.split(",")] if isinstance(value, str) else []
        if not 1 <= len(ids) <= limit or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,63}", s) for s in ids):
            raise ConfigError(
                f"{noun}须填写 1–{limit} 个以英文逗号分隔的资源标识，"
                "每项限 63 个字母、数字、连字符或下划线。")
        return ",".join(dict.fromkeys(ids))
    valid = {
        "bool": lambda: type(value) is bool,
        "int": lambda: type(value) is int and (
            ("stock" in spec and value == spec["stock"]) or spec["min"] <= value <= spec["max"]),
        "float": lambda: type(value) in (int, float) and spec["min"] <= value <= spec["max"],
        "enum": lambda: any(type(value) is type(item) and value == item for item in spec["choices"]),
    }[kind]()
    if not valid:
        detail = f'{spec["min"]}..{spec["max"]}' if "min" in spec else spec.get("choices", kind)
        raise ConfigError(f"{path} must be {kind} ({detail})")
    return float(value) if kind == "float" else value


def _normalize_fields(value, specs, path):
    _object(value, specs.keys(), path)
    return {key: _check_field(value.get(key, spec["default"]), spec, f"{path}.{key}")
            for key, spec in specs.items()}


def _normalize_module(module, settings):
    fields = PARAMETERS[module]
    if module == "vault_optimization" and isinstance(settings, dict):
        minimum = settings.get("candidate_min_height_m", fields["candidate_min_height_m"]["default"])
        maximum = settings.get("candidate_max_height_m", fields["candidate_max_height_m"]["default"])
        if type(minimum) in (int, float) and type(maximum) in (int, float) and minimum >= maximum:
            raise ConfigError("modules.vault_optimization.candidate_min_height_m must be less than candidate_max_height_m")
    return _normalize_fields(settings, {"enabled": boolean(True, ""), **fields}, f"modules.{module}")


def _normalize_mod(value):
    base = {"bots": None, "bots_switches": dict.fromkeys(BOT_SWITCHES), **dict.fromkeys(MOD_FIELDS)}
    mod = _object(value, base.keys(), "mod_config")
    bots = mod.get("bots")
    if bots is not None:
        _check_field(bots, integer(0, 0, 255, ""), "mod_config.bots")
    switches = _object(mod.get("bots_switches", {}), base["bots_switches"].keys(), "mod_config.bots_switches")
    for key, enabled in switches.items():
        if enabled is not None:
            _check_field(enabled, boolean(False, ""), f"mod_config.bots_switches.{key}")
    return dict(bots=bots, bots_switches=base["bots_switches"] | switches,
                **{key: None if mod.get(key) is None else _check_field(mod[key], spec, f"mod_config.{key}")
                   for key, spec in MOD_FIELDS.items()})


def normalize_names(names):
    if names is None:
        return None
    if isinstance(names, str):
        names = names.split("\n")
    if not isinstance(names, list):
        raise ConfigError("人机名单需每行一个名字。")
    unique = {}
    for line, item in enumerate(names, 1):
        if not isinstance(item, str):
            raise ConfigError("人机名字须为文本。")
        name = item.strip(" \t\r")
        if not name:
            continue
        if not name.isprintable() or len(name.encode("utf-8")) > 23:
            raise ConfigError(f"第 {line} 行名字含控制字符或超过 23 个 UTF-8 字节。")
        unique.setdefault(name.casefold(), name)
    if len(unique) > 255:
        raise ConfigError("去重后最多保留 255 个人机名字。")
    return list(unique.values())


def _normalize_map_list(value):
    entry = _object(value, {"mode"}, "map_list")
    mode = entry.get("mode")
    if mode is not None and (not isinstance(mode, str) or not MODE.fullmatch(mode)):
        raise ConfigError("map_list.mode must be a game mode identifier")
    return {"mode": mode}


def normalize_config(config, extensions=None):
    if extensions is None:
        extensions = _load_extensions()
    base = default_config(extensions)
    _object(config, base.keys(), "config")
    modules = _object(config.get("modules", {}), PARAMETERS.keys(), "modules")
    normalized = {}
    for name in PARAMETERS:
        settings = _normalize_module(name, modules.get(name, {}))
        # Store floats at the same precision that can be recovered from the compiled image.
        for key, operands in OPERANDS.get(name, {}).items():
            operand = operands[0]
            if operand.fmt == "<f":
                data = bytes(operand.offset) + operand.encode(settings[key])
                settings[key] = operand.decode(data)
        normalized[name] = settings
    selected = _object(config.get("weapon_extensions", base["weapon_extensions"]), extensions.keys(), "weapon_extensions")
    chosen = {}
    for key, value in selected.items():
        if _check_field(value, boolean(False, ""), f"weapon_extensions.{key}"):
            missing = [name for name in extensions[key]["requires_modules"] if not normalized[name]["enabled"]]
            if missing:
                raise ConfigError(f"weapon_extensions.{key} requires {', '.join(missing)}")
            chosen[key] = True
    rules = _normalize_fields(config.get("rules", {}), RULE_PARAMETERS, "rules")
    if all(rules[key] or not rules[key.replace("ban_", "class_weight_")] for key in INFANTRY_BANS):
        raise ConfigError("至少保留一个可部署的 AI 步兵兵种。")
    return dict(mortar_enabled=_check_field(config.get("mortar_enabled", True), boolean(True, ""), "mortar_enabled"), modules=normalized, spot=_normalize_fields(config.get("spot", {}), SPOT_PARAMETERS, "spot"),
                rules=rules, elite_kits=_normalize_fields(config.get("elite_kits", {}), ELITE_PARAMETERS, "elite_kits"),
                tweak_operations=_normalize_fields(config.get("tweak_operations", {}), TWEAK_OPERATIONS_PARAMETERS, "tweak_operations"),
                performance=_normalize_fields(config.get("performance", {}), PERFORMANCE_PARAMETERS, "performance"),
                aircraft=_normalize_fields(config.get("aircraft", {}), AIRCRAFT_PARAMETERS, "aircraft"),
                respawn=_normalize_fields(config.get("respawn", {}), RESPAWN_PARAMETERS, "respawn"),
                vehicle_claims=_normalize_fields(config.get("vehicle_claims", {}), VEHICLE_CLAIM_PARAMETERS, "vehicle_claims"),
                operations=_normalize_fields(config.get("operations", {}), OPERATIONS_PARAMETERS, "operations"),
                mod_config=_normalize_mod(config.get("mod_config", {})), bot_names=normalize_names(config.get("bot_names")),
                map_list=_normalize_map_list(config.get("map_list", {})), weapon_extensions=chosen)


def _compile(config, extensions):
    changes = {}
    for module, rows in _canonical_groups().items():
        changes.update(_encode_module(module, config["modules"][module], rows))
    rows = []
    for row in baseline_rows():
        rva = int(row["rva"], 16)
        if rva in changes:
            rows.append(dict(row, bytes=changes[rva]))
    for key, ext in extensions.items():
        if config["weapon_extensions"].get(key):
            rows.extend(row.copy() for row in ext["patches"])
    return rows


def compile_patches(config):
    extensions = _load_extensions()
    rows = _compile(normalize_config(config, extensions), extensions)
    checked = validate_patch_table(rows, extensions)
    if checked["errors"]:
        raise ConfigError(*checked["errors"])
    return rows


def _decode_module(module, canonical, index):
    settings = dict(enabled=False, **defaults(PARAMETERS[module]))
    present = index.keys() & canonical.keys()
    if not present:
        return settings
    settings["enabled"] = True
    optional = {rva for _, _, rvas in OPTIONAL_ROWS.get(module, {}).values() for rva in rvas}
    missing = canonical.keys() - present - optional
    if missing:
        addresses = ", ".join(map(rva_text, sorted(missing)))
        raise ConfigError(f"{module}: incomplete atomic group; missing {addresses}")
    for rva in present:
        if index[rva]["expect"] != canonical[rva]["expect"]:
            raise ConfigError(f"{module}: EXPECT mismatch at {rva_text(rva)}")
    for key, (on, off, rvas) in OPTIONAL_ROWS.get(module, {}).items():
        active = [rva for rva in rvas if rva in index and index[rva]["bytes"] != index[rva]["expect"]]
        if active and len(active) != len(rvas):
            raise ConfigError(f"{module}.{key}: optional rows must be enabled or restored together")
        settings[key] = on if active else off
    for key, operands in OPERANDS.get(module, {}).items():
        operand = operands[0]
        row = index[operand.rva]
        if len(_tokens(row["bytes"])) != len(_tokens(canonical[operand.rva]["bytes"])) or "??" in row["bytes"]:
            raise ConfigError(f"{module}.{key}: invalid operand bytes at {row['rva']}")
        settings[key] = operand.decode(bytes.fromhex(row["bytes"]))
    if module == "grenades":
        rva = 0x11CF43
        raw = index[rva]["bytes"]
        if len(_tokens(raw)) != 7 or "??" in raw:
            raise ConfigError("grenades.max_distance_m: invalid distance instruction")
        target = rva + 7 + struct.unpack_from("<i", bytes.fromhex(raw), 3)[0]
        reversed_targets = {address: distance for distance, address in GRENADE_CONSTANTS.items()}
        if target not in reversed_targets:
            raise ConfigError("grenades.max_distance_m: unrecognized RIP-relative constant")
        settings["max_distance_m"] = reversed_targets[target]
    settings = _normalize_module(module, settings)
    # Re-encode and compare every byte. This checks all immutable opcodes, rel32
    # hooks/pool consumers (including cave-internal edges), and shared operands.
    encoded = _encode_module(module, settings, canonical)
    for rva in present:
        expected = encoded.get(rva, canonical[rva]["expect"])
        if index[rva]["bytes"] != expected:
            raise ConfigError(f"{module}: unexpected replacement at {rva_text(rva)}")
    return settings


def _decode_table(index, extensions):
    modules, selected, allowed, errors = {}, {}, set(), []
    for name, canonical in _canonical_groups().items():
        allowed.update(canonical)
        try:
            modules[name] = _decode_module(name, canonical, index)
        except ConfigError as exc:
            errors.extend(exc.errors)
    for key, spec in extensions.items():
        expected = {int(row["rva"], 16): row for row in spec["patches"]}
        allowed.update(expected)
        present = expected.keys() & index.keys()
        if not present:
            continue
        selected[key] = True
        if present != expected.keys() or any(_row_key(index[rva]) != _row_key(expected[rva]) for rva in present):
            errors.append(f"{key}: extension patch group is incomplete or modified")
        missing = [name for name in spec["requires_modules"] if not modules.get(name, {}).get("enabled")]
        if missing:
            errors.append(f"{key}: extension requires {', '.join(missing)}")
        absent = [addr for addr in spec["requires_rows"] if int(addr, 16) not in index]
        if absent:
            errors.append(f"{key}: extension requires rows {', '.join(absent)}")
    for rva in sorted(index.keys() - allowed):
        errors.append(f"unrecognized patch row at {rva_text(rva)}")
    return modules, selected, errors


def _cave_map(lengths, extensions):
    owners = {int(row["rva"], 16): row["module"] for row in _baseline()["patches"]}
    for key, spec in extensions.items():
        owners.update({int(row["rva"], 16): key for row in spec["patches"]})

    def segment(start, end, **extra):
        return dict(start_rva=rva_text(start), end_rva=rva_text(end - 1), size=end - start, **extra)

    allocations, free = [], []
    cursor = CAVE_START
    for rva in sorted(lengths):
        if not CAVE_START <= rva <= CAVE_END:
            continue
        if cursor < rva:
            free.append(segment(cursor, rva))
        end = rva + lengths[rva]
        allocations.append(segment(rva, end, module=owners.get(rva)))
        cursor = max(cursor, end)
    if cursor <= CAVE_END:
        free.append(segment(cursor, CAVE_END + 1))
    available = sum(gap["size"] for gap in free)
    return segment(CAVE_START, CAVE_END + 1, used_bytes=CAVE_END + 1 - CAVE_START - available,
                   free_bytes=available, allocations=allocations, free_gaps=free)


def validate_patch_table(rows, extensions=None):
    if extensions is None:
        extensions = _load_extensions()
    index, lengths, errors = _index_rows(rows)
    if not errors:
        _, _, errors = _decode_table(index, extensions)
    return dict(valid=not errors, errors=errors, row_count=len(rows), cave_map=_cave_map(lengths, extensions))


def _parse_patch_text(text):
    rows, dormant = [], {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith(PARAM_COMMENT):
            try:
                hint = json.loads(line[len(PARAM_COMMENT):])
                _object(hint, PARAMETERS.keys(), "dormant parameters")
                if dormant.keys() & hint.keys():
                    raise ConfigError("duplicate dormant parameter record")
                dormant.update(hint)
            except ValueError as exc:
                raise ConfigError(f"patch text line {number}: {exc}") from exc
        elif line and not line.startswith(("#", ";")):
            parts = line.split("|", 3)
            if len(parts) < 3:
                raise ConfigError(f"patch text line {number}: expected RVA | EXPECT | BYTES")
            rows.append(dict(zip(("rva", "expect", "bytes", "why"), (part.strip() for part in parts))))
    return rows, dormant


def parse_patch_text(text):
    return _parse_patch_text(text)[0]


def _line_ending(path):
    # The checkout can use either LF or CRLF regardless of the host platform.
    try:
        with path.open("rb") as handle:
            first_line = handle.readline(1024)
    except OSError:
        return os.linesep
    if first_line.endswith(b"\r\n"):
        return "\r\n"
    return "\n" if first_line.endswith(b"\n") else os.linesep


def format_patch_text(rows, config=None):
    line_ending = _line_ending(PATCHES / PATCH_FILE)
    snapshot = _baseline()
    layout = snapshot["text_layout"]
    # The original snapshot records which upstream mod these bytes target.
    target = layout["0"][0].partition(" / ")[0].removeprefix("# ").removeprefix("Target ")
    header = f"# Target {target} / patch baseline {snapshot['version']} / {len(rows)} entries: RVA | EXPECT | BYTES | WHY"
    if rows == baseline_rows():
        # Keep the section headings and row order on a full reset.
        lines = []
        for index, row in enumerate(rows):
            lines.extend(layout.get(str(index), ()))
            lines.append(_patch_line(row))
        lines.extend(layout.get(str(len(rows)), ()))
        lines[0] = header
        return line_ending.join([*lines, ""])
    lines = [header]
    if config:
        for name, fields in PARAMETERS.items():
            settings = config["modules"][name]
            if not settings["enabled"]:
                stored = {key: settings[key] for key, spec in fields.items() if settings[key] != spec["default"]}
                if stored:
                    lines.append(PARAM_COMMENT + json.dumps({name: stored}, separators=(",", ":"), allow_nan=False))
    return line_ending.join([*lines, "", *(_patch_line(row) for row in rows), ""])


INI_SECTION = re.compile(r"[ \t]*\[([^\]\r\n]+)\][ \t]*(?:[;#].*)?")
INI_ASSIGN = re.compile(r"([ \t]*([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*)([^;#]*)(.*)")
INTEGER_TEXT = re.compile(r"[+-]?[0-9]+")
WINDOWS_INT = re.compile(r"([+-]?(?:0[xX][0-9a-fA-F]+|[0-9]+))")


def _ini_lines(text, allowed=None):
    section = ""
    for index, line in enumerate(text.splitlines(keepends=True)):
        body = line.rstrip("\r\n")
        if index == 0:
            body = body.removeprefix("\ufeff")
        if match := INI_SECTION.fullmatch(body):
            section = match[1].strip().casefold()
            yield section, None, True
        elif allowed is None or (section in allowed and "=" in body
                                 and body[:body.index("=")].strip().casefold() in allowed[section]):
            yield section, INI_ASSIGN.fullmatch(body), False
        else:
            yield section, None, False


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _win32_uint(value, default=0):
    match = WINDOWS_INT.match(_unquote(value).lstrip())
    if not match:
        return default
    token = match[1]
    base = 16 if token.lstrip("+-").lower().startswith("0x") else 10
    return int(token, base) % 2**32 if len(token) <= 32 else default


def _win32_int(value):
    return _win32_uint(value) == 1


def _elite_classes(value):
    # The native reader rejects a full 159-character buffer and separates kit names with commas.
    if len(value) >= 159:
        return ""
    names = {token.strip().casefold() for token in value.split(",")}
    return ",".join(name for name in ELITE_CLASSES if name.casefold() in names)


def parse_spot_ini(text):
    spot = defaults(SPOT_PARAMETERS) | {"enable_auto_spot": False}
    seen = set()
    for section, match, _ in _ini_lines(text):
        if section != "bf1bot" or not match:
            continue
        key = match[2].lower()
        if key not in spot or key in seen:
            continue
        seen.add(key)
        value = _unquote(match[3])
        if key == "enable_auto_spot":
            spot[key] = _win32_int(value)
        elif INTEGER_TEXT.fullmatch(value) and len(value) < 63:
            spec = SPOT_PARAMETERS[key]
            spot[key] = max(spec["min"], min(spec["max"], int(value)))
    return spot


def format_spot_ini(spot):
    lines = ["[bf1bot]", "; Optional integer overrides use the shown v3.3 defaults when omitted."]
    for key, spec in SPOT_PARAMETERS.items():
        if key == "enable_auto_spot":
            lines.append("; Missing enable_auto_spot is treated as 0 by the proxy.")
        else:
            lines.append(f'; default {spec["default"]}, range {spec["min"]}..{spec["max"]}')
        lines.append(f"{key}={int(spot[key])}")
    return "\n".join(lines) + "\n"


def parse_mod_config(text):
    """Only interpret allowlisted gameplay assignments."""
    config = default_config()["mod_config"]
    switches = {key.casefold(): key for key in BOT_SWITCHES}
    tokens = {"1": True, "0": False, "true": True, "false": False, "on": True, "off": False,
              "yes": True, "no": False}
    seen = set()
    extra = {key.casefold(): key for key in MOD_FIELDS}
    for section, match, _ in _ini_lines(text, GAME_KEYS):
        if not match:
            continue
        key, value = match[2].casefold(), _unquote(match[3])
        if (section, key) in seen:
            continue
        seen.add((section, key))
        if section == "bots" and key == BOT_COUNT_KEY.casefold() and re.fullmatch(r"[0-9]{1,3}", value):
            if int(value) <= 255:
                config["bots"] = int(value)
        elif section == "bots" and key in switches:
            config["bots_switches"][switches[key]] = tokens.get(value.casefold())
        elif key in extra:
            name = extra[key]
            if MOD_FIELDS[name]["type"] == "bool":
                config[name] = tokens.get(value.casefold())
            elif re.fullmatch(r"[0-9]{1,3}", value) and int(value) <= MOD_FIELDS[name]["max"]:
                config[name] = int(value)
    return config


def update_mod_config(text, mod_config):
    """Edit the [Bots] section the AI module consumes, preserving the rest of the file."""
    mod = _normalize_mod(mod_config)
    bots = {}
    if mod["bots"] is not None:
        bots[BOT_COUNT_KEY.casefold()] = (BOT_COUNT_KEY, str(mod["bots"]))
    bots.update({key.casefold(): (key, str(int(val))) for key, val in mod["bots_switches"].items()
                 if val is not None})
    for key in ("AimErrorPercent", "MaxVehicleCrewPerTeam"):
        if mod[key] is not None:
            bots[key.casefold()] = (key, str(mod[key]))
    text = _update_ini_section(text, {}, "bots", bots, allowed=GAME_KEYS)
    if mod["UnlockAll"] is not None:
        text = _update_ini_section(text, {}, "player", {"unlockall": ("UnlockAll", str(int(mod["UnlockAll"])))},
                                   header="Player", allowed=GAME_KEYS)
    return text


def parse_map_list(text):
    """The offline server takes the game mode from MapList.txt, one 'level;mode;repeat' per line."""
    for line in text.splitlines():
        body = line.strip()
        if not body or body.startswith(("#", ";", "//")):
            continue
        match = MAP_LINE.fullmatch(body)
        if match:
            return {"mode": match[2].strip() or None}
    return {"mode": None}


def update_map_list(text, map_list):
    """Rewrite the mode field of every map entry, leaving level and repeat count alone."""
    mode = _normalize_map_list(map_list)["mode"]
    if mode is None:
        return text
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        stripped = body.strip()
        if not stripped or stripped.startswith(("#", ";", "//")):
            continue
        match = MAP_LINE.fullmatch(body)
        if match:
            lines[index] = f"{match[1]};{mode};{match[3]}" + line[len(body):]
    return "".join(lines)


def parse_operations(text):
    """Read the original mod's [Operations] ticket overrides. -1 keeps the stock value."""
    values = defaults(OPERATIONS_PARAMETERS)
    seen = set()
    for section, match, _ in _ini_lines(text, GAME_KEYS):
        if section != OPERATIONS_SECTION or not match:
            continue
        key = match[2].casefold()
        canonical = next((name for name in OPERATIONS_PARAMETERS if name.casefold() == key), None)
        if canonical is None or canonical in seen:
            continue
        seen.add(canonical)
        value = _unquote(match[3]).strip()
        spec = OPERATIONS_PARAMETERS[canonical]
        if INTEGER_TEXT.fullmatch(value) and len(value) <= 9:
            number = int(value)
            if number == spec.get("stock") or spec["min"] <= number <= spec["max"]:
                values[canonical] = number
    return values


# A synthetic, fully populated section so previews always show the effective values.
OPERATIONS_PREVIEW = f"[{OPERATIONS_HEADER}]\n" + "".join(
    f"{key}={spec['default']}\n" for key, spec in OPERATIONS_PARAMETERS.items())
# Stand-in for game_dir/MapList.txt when only the mode is being previewed.
MAP_PREVIEW = "Levels/MP/MP_Amiens/MP_Amiens;Conquest0;1\n"


def update_operations(text, operations):
    """Edit the [Operations] ticket overrides while leaving an untouched file alone."""
    values = _normalize_fields(operations, OPERATIONS_PARAMETERS, "operations")
    existing = {match[2].casefold() for section, match, _ in _ini_lines(text, GAME_KEYS)
                if section == OPERATIONS_SECTION and match}
    entries = {key.casefold(): (key, str(value)) for key, value in values.items()
               if value != OPERATIONS_PARAMETERS[key]["default"] or key.casefold() in existing}
    return _update_ini_section(text, {}, OPERATIONS_SECTION, entries, header=OPERATIONS_HEADER, allowed=GAME_KEYS)


def update_game_config(text, config):
    """Apply the [Bots] switches and the [Operations] tickets in one pass."""
    return update_operations(update_mod_config(text, config["mod_config"]), config["operations"])


def restore_gameplay(text, original):
    """Restore only gameplay keys; later account changes and comments remain local and untouched."""
    source, headers = {}, set()
    for section, match, header in _ini_lines(original, GAME_KEYS):
        if header:
            headers.add(section)
        if match:
            source.setdefault(section, {}).setdefault(match[2].casefold(), (match[2], _unquote(match[3])))
    lines = text.splitlines(keepends=True)
    for i, (section, match, _) in enumerate(_ini_lines(text, GAME_KEYS)):
        if match and match[2].casefold() not in source.get(section, {}):
            lines[i] = match[4] + lines[i][match.end():] if match[4] else ""
    # Drop only newly created, now-empty gameplay sections; never remove unknown text.
    end = len(lines)
    for i, (section, _, header) in reversed(list(enumerate(_ini_lines(text, GAME_KEYS)))):
        if header:
            if section in GAME_KEYS and section not in headers and not any(lines[i+1:end]):
                lines[i] = ""
            end = i
    text = "".join(lines)
    for section, entries in source.items():
        text = _update_ini_section(text, {}, section, entries, header=section.title(), allowed=GAME_KEYS)
    return text


def operations_active(operations):
    """True when any [Operations] ticket differs from the stock -1 override."""
    return any(value != OPERATIONS_PARAMETERS[key]["default"] for key, value in operations.items())


def _update_ini_section(text, root, target_section, bots, header=None, allowed=None):
    newline = (re.search(r"\r\n|\n|\r", text) or ["\n"])[0]
    bom, text = ("\ufeff", text[1:]) if text.startswith("\ufeff") else ("", text)
    lines = text.splitlines(keepends=True)
    seen_root, seen_bots = set(), set()
    first_section, bots_end, in_bots = len(lines), None, False
    for index, (section, match, is_header) in enumerate(_ini_lines(text, allowed)):
        if is_header:
            first_section = min(first_section, index)
            if in_bots and bots_end is None:
                bots_end = index
            in_bots = section == target_section
            continue
        if not match:
            continue
        key = match[2].casefold()
        if not section and key in root:
            value = root[key]
            seen_root.add(key)
        elif section == target_section and key in bots:
            value = bots[key][1]
            seen_bots.add(key)
        else:
            continue
        original_value = match[3].rstrip(" \t")
        if _unquote(original_value) != value:
            if len(original_value) >= 2 and original_value[0] == original_value[-1] and original_value[0] in "'\"":
                value = original_value[0] + value + original_value[-1]
            lines[index] = match[1] + value + match[3][len(original_value):] + match[4] + lines[index][match.end():]

    def insert(index, values):
        if values:
            if index and not lines[index - 1].endswith(("\r", "\n")):
                lines[index - 1] += newline
            lines[index:index] = [line + newline for line in values]

    new_bots = [f"{name}={value}" for key, (name, value) in bots.items() if key not in seen_bots]
    if new_bots:
        if bots_end is None and not in_bots:
            new_bots.insert(0, f"[{header or ('Bots' if target_section == 'bots' else target_section)}]")
        insert(bots_end if bots_end is not None else len(lines), new_bots)
    insert(first_section, [f"{key}={value}" for key, value in root.items() if key not in seen_root])
    return bom + "".join(lines)


def update_tweaks(text, config):
    new_file = not text
    existing_keys = {(section, match[2].casefold()) for section, match, _ in _ini_lines(text) if match}
    support = config["modules"]["support"]
    fields = {key: (key, str(support[param])) for key, param in
              (("radius_m", "search_radius_m"), ("ammo_threshold", "ammo_reserve_threshold"))
              if new_file or ("support", key) in existing_keys or support[param] != PARAMETERS["support"][param]["default"]}
    text = _update_ini_section(text, {}, "support", fields)
    for section, specs in (("respawn", RESPAWN_PARAMETERS), ("vehicle_claims", VEHICLE_CLAIM_PARAMETERS)):
        fields = {key: (key, str(int(value) if isinstance(value, bool) else value))
                  for key, value in config[section].items()
                  if new_file or (section, key) in existing_keys or value != specs[key]["default"]}
        text = _update_ini_section(text, {}, section, fields)
    values = {"enabled": int(config["mortar_enabled"]),
              "post_shot_ticks": config["modules"]["mortar_nerf"]["post_shot_ticks"]}
    text = _update_ini_section(text, {}, "mortar", {k: (k, str(v)) for k, v in values.items()})
    for section, module, key in WEAPON_INI_PARAMETERS:
        value = config["modules"][module][key]
        if new_file or (section, key) in existing_keys or value != PARAMETERS[module][key]["default"]:
            text = _update_ini_section(text, {}, section, {key: (key, str(value))})
    aircraft = {key: (key, str(value)) for key, value in config["aircraft"].items()}
    text = _update_ini_section(text, {}, "aircraft", aircraft)
    existing = {match[2].lower() for section, match, _ in _ini_lines(text) if section == "rules" and match}
    rules = {key: (key, str(int(value)) if isinstance(value, bool) else str(value)) for key, value in config["rules"].items()
             if value != RULE_PARAMETERS[key]["default"] or key in existing}
    text = _update_ini_section(text, {}, "rules", rules)
    existing = {match[2].lower() for section, match, _ in _ini_lines(text) if section == "performance" and match}
    performance = {key: (key, str(int(value)) if isinstance(value, (bool, int)) else value)
                   for key, value in config["performance"].items()
                   if key in existing or value != PERFORMANCE_PARAMETERS[key]["default"]}
    text = _update_ini_section(text, {}, "performance", performance)
    tweak_ops = {key: (key, str(int(value))) for key, value in config["tweak_operations"].items()}
    text = _update_ini_section(text, {}, "operations", tweak_ops)
    elite = config["elite_kits"]
    return _update_ini_section(text, {}, "elite_kits", {
        key: (key, str(int(value)) if isinstance(value, bool) else str(value))
        for key, value in elite.items()
    })


def _read_ini(path):
    data = path.read_bytes()
    return data.decode("utf-16") if data.startswith((b"\xff\xfe", b"\xfe\xff")) else data.decode("utf-8-sig", errors="surrogateescape")


def _game_document(data, settings=None, update=None):
    """Decode gameplay assignments only. Opaque lines/comments round-trip as their original bytes."""
    data = data or b""
    bom, codec = next(((b, c) for b, c in ((b"\xff\xfe","utf-16-le"), (b"\xfe\xff","utf-16-be"),
                                          (b"\xef\xbb\xbf","utf-8")) if data.startswith(b)), (b"","utf-8"))
    raw = data[len(bom):]
    wide = codec.startswith("utf-16")
    width = 2 if wide else 1
    units = [u for u, in struct.iter_unpack("<H" if codec.endswith("le") else ">H",raw[:len(raw)//2*2])] if wide else raw
    opaque, lines, section = [], [], ""

    def mark(chunk, header=None):
        opaque.append(chunk)
        prefix = f"[{header}];\0H" if header else ";\0V"
        return f"{prefix}{len(opaque)-1}\0"

    start = 0
    while start < len(units):
        end = start
        while end < len(units) and units[end] not in (10,13):
            end += 1
        nxt = end
        if nxt < len(units) and units[nxt] == 13:
            nxt += 1
        if nxt < len(units) and units[nxt] == 10:
            nxt += 1
        body = raw[start*width:end*width]
        syntax = bytes(u if u < 128 else 255 for u in units[start:end]) if wide else body
        visible = None
        if m := re.match(rb"[ \t]*\[([^\r\n]+?)\][ \t]*(?:[;#]|$)",syntax):
            section = next((s for s in GAME_KEYS if s.encode() == m[1].strip().lower()), "other")
            visible = mark(body, section)
        elif section in GAME_KEYS and (m := re.match(rb"[ \t]*([a-zA-Z_][a-zA-Z0-9_]*)[ \t]*=",syntax)):
            if m[1].decode("ascii").lower() in GAME_KEYS[section]:
                comment = re.search(rb"[;#]", syntax[m.end():])
                stop = (m.end()+comment.start())*width if comment else len(body)
                visible = body[:stop].decode(codec, errors="surrogatepass" if wide else "surrogateescape")
                if comment:
                    visible += mark(body[stop:])
        lines.append((visible if visible is not None else mark(body)) + raw[end*width:nxt*width].decode(codec))
        start = nxt
    if wide and len(raw)%2:
        lines.append(mark(raw[-1:]))
    view = "".join(lines)
    if update is None:
        return view
    parts = re.split(r"(?:\[[a-z]+\];\0H|;\0V)(\d+)\0", update(view, settings))
    return bom + b"".join(opaque[int(p)] if i % 2 else p.encode(codec, errors="surrogatepass" if wide else "surrogateescape")
                          for i,p in enumerate(parts))


def _read_numeric_section(text, section_name, specs, *, include_defaults=True):
    values = {}
    for section, match, _ in _ini_lines(text):
        if section != section_name or not match:
            continue
        key, raw = match[2].casefold(), _unquote(match[3]).strip()
        if key not in specs or key in values:
            continue
        spec = specs[key]
        try:
            if spec["type"] == "bool":
                # An unrecognized opt-in must never change the whole round's timing.
                value = raw.casefold() in ("1", "true")
            elif spec["type"] == "int":
                if not INTEGER_TEXT.fullmatch(raw):
                    raise ValueError
                value = int(raw, 10)
            else:
                if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw):
                    raise ValueError
                value = float(raw)
            values[key] = _check_field(value, spec, f"{section_name}.{key}")
        except (ValueError, OverflowError):
            values[key] = spec["default"]
    return defaults(specs) | values if include_defaults else values


def _parse_config_from_files(patches_txt_path, spot_ini_path, mod_config_path=None, map_list_path=None):
    patches_txt_path, spot_ini_path = Path(patches_txt_path), Path(spot_ini_path)
    rows, dormant = _parse_patch_text(patches_txt_path.read_text(encoding="utf-8-sig"))
    extensions = _load_extensions()
    index, _, errors = _index_rows(rows)
    if errors:
        raise ConfigError(*errors)
    modules, selected, errors = _decode_table(index, extensions)
    if errors:
        raise ConfigError(*errors)
    for name, values in dormant.items():
        if modules[name]["enabled"]:
            raise ConfigError(f"{name}: dormant parameter metadata on enabled module")
        _object(values, PARAMETERS[name].keys(), f"dormant.{name}")
        modules[name].update(values)
    spot = parse_spot_ini(_read_ini(spot_ini_path) if spot_ini_path.is_file() else "")
    mod, operations = {}, {}
    if mod_config_path and Path(mod_config_path).is_file():
        mod_text = _game_document(Path(mod_config_path).read_bytes())
        mod = parse_mod_config(mod_text)
        operations = parse_operations(mod_text)
    map_list = {}
    if map_list_path and Path(map_list_path).is_file():
        map_list = parse_map_list(Path(map_list_path).read_text(encoding="utf-8-sig", errors="surrogateescape"))
    tweaks = patches_txt_path.with_name(TWEAK_FILE)
    mortar_enabled = True
    rules = defaults(RULE_PARAMETERS)
    elite = defaults(ELITE_PARAMETERS)
    seen_elite = set()
    tweak_operations = defaults(TWEAK_OPERATIONS_PARAMETERS)
    performance = {}
    aircraft = {}
    seen_rules = set()
    tweak_text = _read_ini(tweaks) if tweaks.is_file() else ""
    if tweak_text:
        for section, match, _ in _ini_lines(tweak_text):
            if section == "aircraft" and match:
                key, value = match[2].lower(), _unquote(match[3])
                if key in AIRCRAFT_PARAMETERS and INTEGER_TEXT.fullmatch(value):
                    aircraft[key] = min(AIRCRAFT_PARAMETERS[key]["max"], max(AIRCRAFT_PARAMETERS[key]["min"], int(value)))
            if section == "performance" and match and match[2].lower() not in performance:
                key = match[2].lower()
                if key in PERFORMANCE_PARAMETERS and PERFORMANCE_PARAMETERS[key]["type"] == "bool":
                    performance[key] = _win32_uint(match[3], int(PERFORMANCE_PARAMETERS[key]["default"])) == 1
                    continue
                if key == "boost_priority":
                    raw = _unquote(match[3]).strip()
                    if INTEGER_TEXT.fullmatch(raw):
                        performance[key] = min(2, max(0, int(raw)))
                    continue
                if key != "prefer_vcache_or_pcores":
                    continue
                value = _unquote(match[3]).strip().lower()
                # The native reader accepts legacy boolean forms of off.
                if value in ("soft", "force", "all"):
                    mode = value
                elif not value or value == "off" or value.startswith(("0", "f", "n")):
                    mode = "off"
                else:
                    mode = "auto"
                performance["prefer_vcache_or_pcores"] = mode
            if section == "elite_kits" and match:
                key, value = match[2].lower(), _unquote(match[3])
                if key in ELITE_PARAMETERS and key not in seen_elite:
                    if key == "classes":
                        elite[key] = _elite_classes(value)
                    elif ELITE_PARAMETERS[key]["type"] == "bool":
                        elite[key] = _win32_int(value)
                    else:
                        number = _win32_uint(value, ELITE_PARAMETERS[key]["default"])
                        elite[key] = min(number, ELITE_PARAMETERS[key]["max"])
                    seen_elite.add(key)
            if section == "operations" and match and match[2].lower() in TWEAK_OPERATIONS_PARAMETERS:
                tweak_operations[match[2].lower()] = _win32_uint(match[3], 1) == 1
            if section == "rules" and match and match[2].lower() in RULE_PARAMETERS:
                key = match[2].lower()
                if key not in seen_rules:
                    value = _unquote(match[3])
                    spec = RULE_PARAMETERS[key]
                    if spec["type"] == "bool":
                        rules[key] = _win32_int(value)
                    elif spec["type"] == "int":
                        number = int(value) if INTEGER_TEXT.fullmatch(value) and len(value) <= 10 else spec["default"]
                        rules[key] = number if spec["min"] <= number <= spec["max"] else spec["default"]
                    elif spec["type"] == "enum":
                        rules[key] = value.lower() if value.lower() in spec["choices"] else spec["default"]
                    else:
                        rules[key] = value
                    seen_rules.add(key)
            if section != "mortar" or not match:
                continue
            key, value = match[2].lower(), _unquote(match[3])
            if key == "enabled":
                mortar_enabled = value != "0"
            elif key == "post_shot_ticks" and INTEGER_TEXT.fullmatch(value):
                modules["mortar_nerf"][key] = min(127, max(60, int(value)))
    for section, module, key in WEAPON_INI_PARAMETERS:
        modules[module].update(_read_numeric_section(tweak_text, section, {key: PARAMETERS[module][key]},
                                                     include_defaults=False))
    support_keys = {"radius_m": "search_radius_m", "ammo_threshold": "ammo_reserve_threshold"}
    for key, value in _read_numeric_section(tweak_text, "support",
            {k: PARAMETERS["support"][v] for k, v in support_keys.items()}, include_defaults=False).items():
        modules["support"][support_keys[key]] = value
    name_path = patches_txt_path.with_name(NAME_FILE)
    config = normalize_config(dict(mortar_enabled=mortar_enabled, rules=rules, elite_kits=elite, tweak_operations=tweak_operations, performance=performance, aircraft=aircraft,
                                   respawn=_read_numeric_section(tweak_text, "respawn", RESPAWN_PARAMETERS),
                                   vehicle_claims=_read_numeric_section(tweak_text, "vehicle_claims", VEHICLE_CLAIM_PARAMETERS),
                                   operations=operations, modules=modules, spot=spot, mod_config=mod,
                                   map_list=map_list, weapon_extensions=selected,
                                   bot_names=read_names(name_path) if name_path.is_file() else None), extensions)
    return config, len(rows)


def parse_config_from_files(patches_txt_path, spot_ini_path, mod_config_path=None, map_list_path=None):
    return _parse_config_from_files(patches_txt_path, spot_ini_path, mod_config_path, map_list_path)[0]


def read_names(path):
    _safe_entry(path)
    name = path.name.casefold()
    if name == MOD_FILE or name.startswith(MOD_FILE + ".") or path.stat().st_nlink > 1:
        raise ConfigError("名单须为独立的文本文件，不能使用原模组配置或其备份。")
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("gbk")
    return normalize_names(text)


_EQUIPMENT_CATALOG = None


def load_equipment_catalog():
    """Chinese class/equipment catalog shipped as data next to the console.

    Each entry is {"id": "U_Dynamite", "name_cn": "炸药", "short": "Dynamite"}.
    The panel uses it to offer the full weapon/gadget list by Chinese name; the
    configuration still stores the same comma-separated resource ids.
    """
    global _EQUIPMENT_CATALOG
    if _EQUIPMENT_CATALOG is None:
        path = GUI / "data" / "class_equipment.json"
        try:
            _EQUIPMENT_CATALOG = read_json(path) if path.is_file() else {}
        except (OSError, ValueError):
            _EQUIPMENT_CATALOG = {}
    return _EQUIPMENT_CATALOG


def pristine_package_table():
    """Identify the untouched table shipped for the installer before applying factory defaults."""
    if not PACKAGED:
        return False
    try:
        expected = read_json(REPO / "manifest.json")["files"][f"files/{PATCH_FILE}"]
        return hashlib.sha256((PATCHES / PATCH_FILE).read_bytes()).hexdigest() == expected
    except (OSError, ValueError, KeyError, TypeError):
        return False


def load_repo_config():
    with diagnostics.Operation("config_load", "parse", category="config_parse_error",
                               source="repo", fallback_source="baseline", row_count=len(_baseline()["patches"])) as op:
        config, row_count = _parse_config_from_files(PATCHES / PATCH_FILE, PATCHES / SPOT_FILE)
        op.emit("Repository configuration loaded", row_count=row_count, fallback_source=None)
        return config


ELITE_AI_MOD = "BF1 Bot Elite Deployment"
ELITE_PLAYER_MOD = "BF1 Player Elite Menu"
ELITE_MOD = ELITE_AI_MOD  # Public name used by the 3.6.x launch helpers.


FRONTLINE_PROFILE = "BF1Bot-Frontline"
FRONTLINE_MOD = "BF1 Verdun Frontline Spawns"
ELITE_AI_PROFILE = "BF1Bot-Elite-AI-PostSpawn"
ELITE_AI_FRONTLINE_PROFILE = "BF1Bot-Elite-AI-PostSpawn-Frontline"
CUSTOM_PROFILE_PREFIX = "custom:"
_MANAGED_FROSTY_MODS = {ELITE_AI_MOD, ELITE_PLAYER_MOD, FRONTLINE_MOD}

# The auto profile preserves the mainline's deployed AI/player configuration.
# The four explicit choices are persisted by the 3.6.x console.
LAUNCH_PROFILES = {
    "auto": None,
    "none": None,
    "frontline": (FRONTLINE_PROFILE, (FRONTLINE_MOD,)),
    "elite": (ELITE_AI_PROFILE, (ELITE_AI_MOD,)),
    "elite-frontline": (ELITE_AI_FRONTLINE_PROFILE, (ELITE_AI_MOD, FRONTLINE_MOD)),
}
LAUNCH_PROFILE_LABELS = {
    "auto": "按已部署的人机和玩家开关匹配",
    "none": "原游戏资源",
    "frontline": "凡尔登末区出生点修正",
    "elite": "PostSpawn 人机精英兵（实验）",
    "elite-frontline": "PostSpawn 人机精英兵 + 凡尔登出生点修正",
}


def custom_profile_name(key):
    if not isinstance(key, str) or not key.startswith(CUSTOM_PROFILE_PREFIX):
        return None
    name = key[len(CUSTOM_PROFILE_PREFIX):]
    if (not name or len(name) > 128 or name != name.strip() or name.endswith(".")
            or re.search(r'[/\\:"*?<>|\x00-\x1f\x7f\ud800-\udfff]', name)):
        return None
    return name


def is_valid_launch_profile_key(key):
    return isinstance(key, str) and (key in LAUNCH_PROFILES or custom_profile_name(key) is not None)


def custom_profile_label(name):
    return f"自定义 Frosty 方案：{name}"


def discover_custom_profiles(game):
    root = Path(game) / "ModData"
    if not root.is_dir():
        return []
    built_in = {entry[0].casefold() for entry in LAUNCH_PROFILES.values() if entry}
    profiles = []
    for path in root.iterdir():
        name = path.name
        key = CUSTOM_PROFILE_PREFIX + name
        if not name.startswith(".") and name.casefold() not in built_in and custom_profile_name(key) and path.is_dir():
            profiles.append((key, name))
    return sorted(profiles, key=lambda entry: entry[1].casefold())


def _read_profile_mods(profile, *, strict=False):
    try:
        mods = read_json(profile / "Patch" / "mods.json", strict=strict)
        if not isinstance(mods, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str) for m in mods):
            raise ValueError("invalid Frosty mod list")
        return mods
    except (OSError, UnicodeError, ValueError) as exc:
        problem = "无法读取或格式无效" if strict else "缺失或无法读取"
        raise ConfigError(f"{profile.name} 的 Patch/mods.json {problem}。请在 Frosty Mod Manager 中重新应用方案。") from exc


def _managed_profile_mods(mods, *, include_frontline):
    managed = _MANAGED_FROSTY_MODS if include_frontline else (ELITE_AI_MOD, ELITE_PLAYER_MOD)
    return [m for m in mods if m["name"] in managed]


def _profile_mods(profile, *, include_frontline=False):
    return _managed_profile_mods(_read_profile_mods(profile), include_frontline=include_frontline)


def _check_profile_mods(profile, expected, selected, *, postspawn):
    patch = profile / "Patch"
    if sorted(m["name"] for m in selected) != sorted(expected):
        if postspawn and any(m["name"] == ELITE_PLAYER_MOD for m in selected):
            raise ConfigError(f"{profile.name} 含有玩家精英兵菜单。请单独应用人机方案，或改选按已部署开关匹配。")
        raise ConfigError(f"{profile.name} 的资源组合不符。此组合需要 {'、'.join(expected)}。")
    versions = set()
    minimum = LEGACY_PLAYER_MINIMUM if ELITE_PLAYER_MOD in expected else LEGACY_AI_MINIMUM
    for mod in selected:
        if mod["name"] == FRONTLINE_MOD:
            continue
        category = mod.get("category")
        value = mod.get("version", "")
        if postspawn:
            if category == "Gameplay" and value == "1.0" and has_legacy_postspawn_graph(patch):
                continue
            try:
                current_graph = category == RELEASE_CATEGORY and parse_version(value).precedence_key() >= POSTSPAWN_FIRST_RELEASE
            except ValueError:
                current_graph = False
            if not current_graph:
                raise ConfigError(f"{profile.name} 无法确认已应用 PostSpawn 人机资源。请用「准备精英兵资源.bat」"
                                  "导出本版 BF1-Bot-Elite-Deploy.fbmod，在 Frosty 中重新应用。")
        if category != RELEASE_CATEGORY:
            value = str(value).strip()  # Preserve the legacy reader's numeric coercion and whitespace handling.
        try:
            versions.add(elite_resource_version(value, category, minimum))
        except ValueError as exc:
            required = ("有效的项目 SemVer 发行号" if category == RELEASE_CATEGORY else
                        f"受支持的旧资源分类和 {'.'.join(map(str, minimum))} 或更高的旧资源版本")
            raise ConfigError(f"{profile.name} 的 {mod['name']} 需要{required}。请用随包工具重新生成资源，并在 Frosty 中重新应用。") from exc
    if len(versions) > 1:
        raise ConfigError(f"{profile.name} 的人机包和玩家包版本不一致。请在 Frosty 中重新应用同一版插件导出的两个包。")


def _check_frosty_layout(game, profile):
    if not (profile / "Data").is_dir() or ((game / "Update").is_dir() and not (profile / "Update").is_dir()):
        raise ConfigError(f"{profile.name} 的 Data 或 Update 目录未连接到游戏资源。请从当前游戏目录重新应用此方案。")
    # Frosty links the base Data folder and copies Patch/initfs_win32 when present.
    # A detached link can leave both mods.json and the patched layout on disk.
    files = [Path("Patch/layout.toc")]
    for relative in ("Data/layout.toc", "Patch/initfs_win32"):
        if (game / relative).is_file():
            files.append(Path(relative))
    for relative in files:
        target = profile / relative
        try:
            with target.open("rb") as stream:
                if stream.read(1):
                    continue
        except OSError:
            pass
        raise ConfigError(f"{profile.name} 的 {relative.as_posix()} 缺失、为空或无法读取。请在 Frosty 中重新应用此方案。")
    source_head = patch_head(game / "Patch" / "layout.toc")
    if source_head is not None:
        profile_head = patch_head(profile / "Patch" / "layout.toc")
        if profile_head is not None and source_head != profile_head:
            raise ConfigError(f"{profile.name} 的游戏补丁版本与当前安装不同。请用当前游戏目录在 Frosty 中重新应用方案。")


def _check_profile(game, profile, expected, selected, *, postspawn=False):
    _check_profile_mods(profile, expected, selected, postspawn=postspawn)
    _check_frosty_layout(game, profile)


def _custom_elite_ai_ready(profile, mods):
    ai = [m for m in mods if m["name"] == ELITE_AI_MOD]
    if not ai:
        return False
    # Arbitrary profiles may use either the legacy AI export or the PostSpawn graph.
    for postspawn in (False, True):
        try:
            _check_profile_mods(profile, (ELITE_AI_MOD,), ai, postspawn=postspawn)
        except (ConfigError, OSError):
            continue
        return True
    return False


def _required_elite_mods(game):
    tweaks = game / TWEAK_FILE
    values = {}
    if tweaks.is_file():
        for section, m, _ in _ini_lines(_read_ini(tweaks)):
            if section == "elite_kits" and m:
                values.setdefault(m[2].lower(), _unquote(m[3]))
    expected = []
    capacity = _win32_uint(values.get("max_per_team", ""), 1)
    classes = _elite_classes(values.get("classes", ELITE_PARAMETERS["classes"]["default"]))
    if _win32_int(values.get("enabled", "")) and 0 < capacity <= 256 and classes:
        expected.append(ELITE_AI_MOD)
    if _win32_int(values.get("player_enabled", "")):
        expected.append(ELITE_PLAYER_MOD)
    return expected


def _find_elite_profile(game, expected):
    if not expected:
        return None
    if len(expected) == 2:
        # Releases before 1.1 used this second name for the combined pack.
        names = ("BF1Bot-Elite-Both", "BF1Bot-Elite-Player")
    else:
        names = ("BF1Bot-Elite-Player",) if ELITE_PLAYER_MOD in expected else ("BF1Bot-Elite-AI", ELITE_AI_PROFILE)
    root = game / "ModData"
    first_error = None
    for name in names:
        profile = root / name
        if profile.is_dir():
            try:
                _check_profile(game, profile, expected, _profile_mods(profile), postspawn=name == ELITE_AI_PROFILE)
            except ConfigError as exc:
                if first_error is None:
                    first_error = exc
                continue
            return profile.absolute()
    matches = []
    if root.is_dir():
        canonical = {name.casefold() for name in (*names, ELITE_AI_PROFILE, ELITE_AI_FRONTLINE_PROFILE, FRONTLINE_PROFILE)}
        for profile in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
            if profile.name.casefold() in canonical or not (profile / "Patch" / "mods.json").is_file():
                continue
            try:
                selected = _profile_mods(profile)
            except ConfigError:
                continue
            if {m["name"] for m in selected} != set(expected):
                continue
            try:
                _check_profile(game, profile, expected, selected)
            except ConfigError as exc:
                if first_error is None:
                    first_error = exc
            else:
                matches.append(profile)
    if len(matches) == 1:
        return matches[0].absolute()
    if matches:
        raise ConfigError(f"有多个可用的自定义方案（{'、'.join(p.name for p in matches)}）。请在 Frosty 中将要使用的方案另存并应用为 {names[0]}。")
    if first_error is not None:
        raise first_error
    raise ConfigError(f"未找到已应用的 {names[0]}。请使用发布包里的精英兵资源，或运行「准备精英兵资源.bat」生成资源，然后在 Frosty Mod Manager 中应用对应的包。")


def elite_launch_profile(game):
    return _find_elite_profile(game, _required_elite_mods(game))


def elite_profile_status(game):
    try:
        expected = _required_elite_mods(game)
    except (ValueError, OSError) as exc:
        return dict(enabled=None, ready=False, profile=None, error=str(exc))
    try:
        profile = _find_elite_profile(game, expected)
    except (ValueError, OSError) as exc:
        return dict(enabled=bool(expected), ready=False, profile=None, error=str(exc))
    return dict(enabled=bool(expected), ready=True, profile=profile.name if profile else None, error=None)


def elite_launch_args(game):
    profile = elite_launch_profile(game)
    return f'-dataPath "{profile}"' if profile else ""


def launch_profile_status(game, key="auto"):
    if not is_valid_launch_profile_key(key):
        raise ConfigError(f"未知的启动方案：{key}")
    game = Path(game)
    profile = None
    mods = []
    elite_ai_ready = False
    name = custom_profile_name(key)
    status = dict(key=key, custom=name is not None)
    try:
        if name is not None:
            profile = game / "ModData" / name
            status["elite_ai_ready"] = False
            status["mods_json_present"] = (profile / "Patch" / "mods.json").exists()
            if not profile.is_dir():
                raise ConfigError(f"缺少 ModData/{name} 方案。请在 Frosty 中应用该方案，或选择其他启动方案。")
            _check_frosty_layout(game, profile)
            if status["mods_json_present"]:
                mods = _read_profile_mods(profile, strict=True)
                elite_ai_ready = _custom_elite_ai_ready(profile, mods)
        elif key == "auto":
            expected = _required_elite_mods(game)
            profile = _find_elite_profile(game, expected)
            if profile:
                try:
                    mods = _read_profile_mods(profile)
                except ConfigError:
                    pass
            elite_ai_ready = ELITE_AI_MOD in expected
            if not elite_ai_ready:
                try:
                    elite_ai_ready = _find_elite_profile(game, [ELITE_AI_MOD]) is not None
                except (ValueError, OSError):
                    pass
        elif key != "none":
            name, expected = LAUNCH_PROFILES[key]
            profile = game / "ModData" / name
            if not profile.is_dir():
                hint = "请在 Frosty 中应用 BF1-Verdun-Frontline.fbmod。" if key == "frontline" else "请在 Frosty 中应用对应资源。"
                raise ConfigError(f"缺少 ModData/{name} 方案。{hint}")
            mods = _read_profile_mods(profile)
            _check_profile(game, profile, expected, _managed_profile_mods(mods, include_frontline=True),
                           postspawn=ELITE_AI_MOD in expected)
    except (ValueError, OSError) as exc:
        status.update(ready=False, path=str(profile) if profile else "", reason=str(exc))
    else:
        status.update(ready=True, path=str(profile.absolute()) if profile else "", reason="", elite_ai_ready=elite_ai_ready)
    names = [mod["name"] for mod in mods]
    return dict(status, profile=profile.name if profile else None, mods=names,
                third_party_mods=[name for name in names if name not in _MANAGED_FROSTY_MODS])


def frontline_profile(game):
    return launch_profile_status(game, "frontline")


def respawn_launch_args(game):
    """Both native settings affect every participant. A bot opt-out must keep the stock rules."""
    path = Path(game) / TWEAK_FILE
    settings = _read_numeric_section(_read_ini(path) if path.is_file() else "", "respawn", RESPAWN_PARAMETERS)
    if not settings["enabled"] or not settings["apply_to_bots"]:
        return ""
    seconds = settings["seconds"]
    return (f"-Server.SoldierRespawnTimeScale {seconds / 15:.12g} "
            f"-SyncedGame.ManDownTimeModifier {min(1, seconds / 29):.12g}")


def launch_selection(game, key):
    status = launch_profile_status(game, key)
    if not status["ready"]:
        raise ConfigError(f"启动方案不可用：{status['reason']}")
    args = respawn_launch_args(game)
    if status["profile"]:
        path = status["path"] if key == "auto" else "ModData/" + status["profile"]
        args = f'-dataPath "{path}"' + (" " + args if args else "")
    return status["profile"], args


def launch_args(game, frontline=False, profile=None):
    key = profile if profile is not None else ("frontline" if frontline else "none")
    return launch_selection(game, key)[1]


def load_game_config(game_dir):
    with diagnostics.Operation("game_load", "validate", game_dir="<GAME_DIR>") as op:
        game_dir = _game_path(game_dir)
        op.stage, op.category = "parse", "config_parse_error"
        config, row_count = _parse_config_from_files(game_dir / PATCH_FILE, game_dir / SPOT_FILE,
                                                      game_dir / MOD_FILE, game_dir / MAP_FILE)
        op.emit("Installed configuration loaded", row_count=row_count)
        return dict(game_dir=str(game_dir), config=config)


def version_metadata():
    return dict(release=RELEASE_VERSION, build=BUILD_INFO.copy(), patch_baseline=_baseline()["version"],
                config_schema=CONFIG_SCHEMA_VERSION, upstream_compatibility=UPSTREAM_COMPATIBILITY)


def get_schema():
    extensions = _load_extensions()
    return {
        "version": _baseline()["version"],  # Existing API clients read the patch baseline here.
        **version_metadata(),
        "baseline_rows": len(_baseline()["patches"]),
        "default_patch_count": len(_baseline()["patches"]) + sum(len(e["patches"]) for e in extensions.values() if e["default"]),
        "modules": {
            name: dict(title=MODULE_LABELS[name], default_enabled=True, patch_count=_baseline()["modules"][name],
                       parameters=fields)
            for name, fields in PARAMETERS.items()
        },
        "spot": SPOT_PARAMETERS,
        "rules": RULE_PARAMETERS,
        "elite_kits": ELITE_PARAMETERS,
        "performance": PERFORMANCE_PARAMETERS,
        "aircraft": AIRCRAFT_PARAMETERS,
        "respawn": RESPAWN_PARAMETERS,
        "vehicle_claims": VEHICLE_CLAIM_PARAMETERS,
        "operations": OPERATIONS_PARAMETERS,
        "tweak_operations": TWEAK_OPERATIONS_PARAMETERS,
        "mod_config": {
            **MOD_FIELDS,
            "bots": integer(None, 0, 255, "写入 [Bots] Count 的初始人机数量。null 保留文件现有值。"),
            "bots_switches": {name: boolean(None, "null 保留文件现有值。") for name in BOT_SWITCHES},
        },
        "map_list": {
            "mode": dict(type="string", default=None, choices=list(GAME_MODES),
                         description="写入游戏目录 MapList.txt 的模式字段。null 表示不改动。"),
        },
        "weapon_extensions": [entry for entry in RESERVED_EXTENSIONS if entry["id"] not in extensions] + [
            {k: v for k, v in ext.items() if k != "patches"} | {"patch_count": len(ext["patches"])}
            for ext in extensions.values()
        ],
        "default_config": default_config(extensions),
    }


def preview_config(config):
    with diagnostics.Operation("config_preview", "validate") as op:
        result = _preview_config(config, op)
        if not result["valid"]:
            op.emit("Configuration preview failed", level="WARNING", valid=False, row_count=result["row_count"],
                    error_category="validation_error", root_cause=result["errors"][0], errors=result["errors"])
            return result
        diff, cave = result["diff"], result["cave_map"]
        op.emit("Configuration preview compiled", valid=True, row_count=result["row_count"],
                changed_count=len(diff["changed"]), removed_count=len(diff["removed"]), added_count=len(diff["added"]),
                changed_rvas=diff["changed"], cave_used_bytes=cave["used_bytes"], cave_free_bytes=cave["free_bytes"])
        return result


def _preview_config(config, op):
    try:
        extensions = _load_extensions()
        config = normalize_config(config, extensions)
    except ConfigError as exc:
        return dict(valid=False, errors=exc.errors, config=None, row_count=0, files=None, cave_map=None, diff=None)
    op.stage = "compile"
    rows = _compile(config, extensions)
    op.stage = "validate"
    checked = validate_patch_table(rows, extensions)
    if not checked["valid"]:
        return dict(checked, config=config, files=None, diff=None)
    current = {row["rva"]: row for row in rows}
    baseline = {row["rva"]: row for row in baseline_rows()}
    diff = {
        "added": [rva for rva in current if rva not in baseline],
        "removed": [rva for rva in baseline if rva not in current],
        "changed": [rva for rva in current if rva in baseline and _row_key(current[rva]) != _row_key(baseline[rva])],
        "unchanged": sum(rva in baseline and _row_key(row) == _row_key(baseline[rva]) for rva, row in current.items()),
        "no_ops": [rva for rva, row in current.items() if row["expect"] == row["bytes"]],
    }
    files = {
        PATCH_FILE: format_patch_text(rows, config),
        "all.json": json_text(dict(area=_baseline()["area"], patches=rows)).replace(
            "\n", _line_ending(PATCHES / "all.json")
        ),
        SPOT_FILE: format_spot_ini(config["spot"]),
        TWEAK_FILE: update_tweaks("", config),
        MOD_FILE: update_game_config(OPERATIONS_PREVIEW, config),
    }
    if config["map_list"]["mode"] is not None:
        files[MAP_FILE] = update_map_list(MAP_PREVIEW, config["map_list"])
    if config["bot_names"] is not None:
        files[NAME_FILE] = "".join(name + "\n" for name in config["bot_names"])
    return dict(checked, config=config, files=files, diff=diff)


_verify_baseline()


BACKUP_ROOT = ".bf1bot_gui_backups"
BACKUP_ID = re.compile(r"[0-9]{8}_[0-9]{6}(?:_[0-9]{3,})?")
PATCH_HEAD = re.compile(r"^\[(?P<time>\d{2}:\d{2}:\d{2}\.\d{3}) pid=(?P<pid>\d+)]\s*(?P<body>.*)$")
RUNTIME_NAME = re.compile(r"runtime_(\d+)\.log")


def _game_path(path):
    if not isinstance(path, (str, os.PathLike)) or not os.fspath(path).strip():
        raise ConfigError("game_dir must be a nonempty directory path")
    diagnostics.add_game_dir(path)
    candidate = Path(path).expanduser().resolve()
    diagnostics.add_game_dir(candidate)
    if not candidate.is_dir():
        raise ConfigError(f"game directory not found: {candidate}", category="not_found")
    return candidate


def _safe_entry(path, *, directory=False):
    """Refuse to traverse links or Windows reparse points inside managed directories."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if reparse or not kind(info.st_mode):
        raise ConfigError(f"unsafe {'directory' if directory else 'file'}: {path}", category="security_guard")
    return True


def _atomic_write(path, content):
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".bak-tmp", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _snapshot(directory, names):
    result = {}
    for name in names:
        path = directory / name
        result[name] = path.read_bytes() if _safe_entry(path) else None
    return result


def _vanilla_dir(game_dir):
    return game_dir / VANILLA_DIR


def ensure_vanilla_backup(game_dir):
    """Snapshot the untouched game files once, before this console first writes.

    Kept apart from the per-deployment backups so one pristine copy always
    survives, no matter how many times the player redeploys.
    """
    game_dir = _game_path(game_dir)
    dest = _vanilla_dir(game_dir)
    manifest = dest / "manifest.json"
    with WRITE_LOCK, diagnostics.Operation("vanilla_backup", "write", game_dir="<GAME_DIR>") as op:
        exists = _safe_entry(dest, directory=True)
        if exists and _safe_entry(manifest):
            files = read_json(manifest)
            if not isinstance(files, dict) or not isinstance(files.get("files"), dict):
                raise ConfigError("纯净备份清单无法读取，请检查游戏目录中的备份。")
            return {"created": False, "path": str(dest), "files": files["files"]}
        dest.mkdir(exist_ok=True)
        entries = {}
        for name in VANILLA_FILES:
            source, target = game_dir / name, dest / name
            if not _safe_entry(target):
                if not _safe_entry(source):
                    continue
                _atomic_write(target, source.read_bytes())
            entries[name] = target.stat().st_size
        payload = json_text({"created": datetime.now().isoformat(timespec="seconds"), "files": entries})
        _atomic_write(manifest, payload.encode("utf-8"))
        op.emit("Pristine backup created", target_files=sorted(entries))
        return {"created": True, "path": str(dest), "files": entries}


def vanilla_status(game_dir):
    game_dir = _game_path(game_dir)
    dest = _vanilla_dir(game_dir)
    manifest = dest / "manifest.json"
    if not _safe_entry(dest, directory=True) or not _safe_entry(manifest):
        return {"present": False, "path": str(dest), "files": {}}
    try:
        payload = read_json(manifest)
    except (OSError, ValueError):
        payload = {}
    return {"present": True, "path": str(dest), "created": payload.get("created"),
            "files": payload.get("files", {})}


def _safe_member(name):
    reserved = ntpath.isreserved if hasattr(ntpath, "isreserved") else lambda part: PureWindowsPath(part).is_reserved()
    return all(part and part not in (".", "..") and not part.endswith((" ", "."))
               and not re.search(r'[<>:"|?*\x00-\x1f]', part) and not reserved(part)
               for part in name.split("/"))


def _offline_mod_files(archive):
    entries = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/")
        if not _safe_member(name):
            raise ConfigError(f"压缩包内含有非法路径：{name}")
        path = PurePosixPath(name)
        if path in entries:
            raise ConfigError(f"压缩包中有重复文件：{path}")
        entries[path] = info
    required = set(OFFLINE_MOD_REQUIRED)
    roots = {path.parent for path in entries if path.name == OFFLINE_MOD_REQUIRED[0]
             and all(path.parent / marker in entries for marker in required)}
    if len(roots) != 1:
        raise ConfigError("压缩包须在同一目录包含 BF1OFFLINE.exe、2042LSX.dll 与 dinput8.dll。")
    root = roots.pop()
    files = {}
    seen = set()
    for path, info in entries.items():
        if not path.is_relative_to(root):
            continue
        rel = path.relative_to(root)
        if rel.parts[0].casefold() in (VANILLA_DIR.casefold(), BACKUP_ROOT.casefold()):
            raise ConfigError(f"压缩包不能包含配置台备份目录：{rel}")
        if rel == PurePosixPath(PROXY_FILE):
            if info.file_size < OFFLINE_MOD_MIN_BYTES:
                raise ConfigError("压缩包内的 dinput8.dll 过小，不是原版离线模组。")
            rel = PurePosixPath("bf1bot.dll")
        key = rel.as_posix().casefold()
        if key in seen:
            raise ConfigError(f"压缩包中有重复目标文件：{rel}")
        seen.add(key)
        files[rel] = info
    if sum(info.file_size for info in files.values()) > OFFLINE_MOD_MAX_BYTES:
        raise ConfigError("压缩包解压后的体积超出上限。")
    return files


def _install_import(game_dir, prepared, before, work):
    # Keep original files on the same volume until all replacements succeed.
    restored = []
    saved = work / "original"
    saved.mkdir()
    try:
        for target, staged in prepared.items():
            previous = None
            if before[target]:
                previous = saved / target.relative_to(game_dir)
                previous.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, previous)
            restored.append((target, previous))
            if staged is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, target)
    except OSError as exc:
        failures = []
        for target, previous in reversed(restored):
            try:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    os.replace(previous, target)
            except OSError:
                failures.append(str(target))
        if failures:
            recovery = game_dir / ("bf1bot_import_recovery_" + uuid.uuid4().hex)
            saved.rename(recovery)
            raise ConfigError(f"导入中断。以下文件未能还原：{', '.join(failures)}。原文件保存在 {recovery}。") from exc
        raise ConfigError(f"导入中断，已还原原文件：{exc}") from exc


def import_offline_mod(zip_path, game_dir):
    """Validate and stage the original mod before replacing any game files."""
    diagnostics.add_game_dir(game_dir)
    with WRITE_LOCK, diagnostics.Operation("game_import_mod", "validate", game_dir="<GAME_DIR>") as op:
        if not isinstance(zip_path, str) or not zip_path.strip():
            raise ConfigError("请选择原版离线模组压缩包（BF1BOT_3779779_Pre-Alpha_v0.3.zip）。")
        source = Path(zip_path.strip().strip('"')).expanduser().resolve()
        if not _safe_entry(source):
            raise ConfigError("找不到所选压缩包。", category="not_found")
        if source.suffix.lower() != ".zip" or source.stat().st_size > OFFLINE_MOD_MAX_BYTES:
            raise ConfigError("请选择有效的原版离线模组 .zip 压缩包。")
        game_dir = _game_path(game_dir)
        op.stage = "parse"
        preserved = []
        prepared, before = {}, {}
        with tempfile.TemporaryDirectory(prefix=".bf1bot-import-", dir=game_dir) as temp:
            work = Path(temp)
            try:
                with zipfile.ZipFile(source) as archive:
                    files = _offline_mod_files(archive)
                    settings = {n.casefold() for n in (MOD_FILE, MAP_FILE, PATCH_FILE, SPOT_FILE, TWEAK_FILE)}
                    for index, (rel, info) in enumerate(files.items()):
                        parent = game_dir
                        for part in rel.parts[:-1]:
                            parent /= part
                            _safe_entry(parent, directory=True)
                        target = game_dir / rel
                        exists = _safe_entry(target)
                        if exists and rel.as_posix().casefold() in settings:
                            preserved.append(rel.as_posix())
                            continue
                        staged = work / str(index)
                        with archive.open(info) as handle, staged.open("xb") as out:
                            shutil.copyfileobj(handle, out, 1024 * 1024)
                        prepared[target], before[target] = staged, exists
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
                raise ConfigError(f"无法解压原版离线模组：{exc}") from exc
            proxy = game_dir / PROXY_FILE
            module = prepared[game_dir / "bf1bot.dll"]
            if _safe_entry(proxy) and proxy.stat().st_size == module.stat().st_size:
                # Remove only a byte-identical, unrenamed copy of the upstream
                # module. An installed proxy or unrelated DLL stays in place.
                with proxy.open("rb") as existing, module.open("rb") as imported:
                    if all(block == existing.read(len(block)) for block in iter(lambda: imported.read(1024 * 1024), b"")):
                        prepared[proxy], before[proxy] = None, True
            op.stage = "snapshot"
            backup = ensure_vanilla_backup(game_dir)
            op.stage = "write"
            _install_import(game_dir, prepared, before, work)
        written = sorted(path.relative_to(game_dir).as_posix() for path in prepared)
        op.emit("Offline mod imported", renamed=True, files=len(written))
        return dict(game_dir=str(game_dir), files=written, renamed=True, preserved=sorted(preserved),
                    vanilla_backup=backup["path"], created_backup=backup["created"])


def _conquest_preference():
    local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(local) / "BF1BotPatch" / "conquest-target.txt"


def read_conquest_target():
    try:
        with _conquest_preference().open("rb") as handle:
            raw = handle.read(65)
    except FileNotFoundError:
        return {"target": 1000}
    value = raw.strip()
    if len(raw) <= 64 and re.fullmatch(rb"[0-9]{1,6}", value) and 1 <= int(value) <= 100000:
        return {"target": int(value)}
    raise ConfigError("已保存的征服分数无效，请输入 1 至 100000 的整数并重新保存")


def save_conquest_target(target):
    if type(target) is not int or not 1 <= target <= 100000:
        raise ConfigError("征服基础目标分数须为 1 至 100000 之间的整数")
    with WRITE_LOCK:
        path = _conquest_preference()
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, f"{target}\n".encode("ascii"))
    return {"target": target}


def _commit(directory, desired, before, op, *, verify=False):
    changed = []
    try:
        for name, content in desired.items():
            if content == before[name]:
                continue
            path = directory / name
            if content is None:
                path.unlink()
            else:
                _atomic_write(path, content)
            changed.append(name)
            if verify and (path.read_bytes() if path.exists() else None) != content:
                raise OSError(f"写入后回读校验失败 {name}")
    except OSError as exc:
        recovery, restored = [], []
        for name in reversed(changed):
            try:
                path = directory / name
                if before[name] is None:
                    path.unlink(missing_ok=True)
                else:
                    _atomic_write(path, before[name])
                restored.append(name)
            except OSError as undo:
                recovery.append(f"{name}: {undo}")
        op.stage = "rollback"
        op.emit("Automatic recovery after a failed write", level="ERROR" if recovery else "WARNING",
                error_category="io_error", root_cause=f"{type(exc).__name__}: {exc}", restored=restored, recovery_errors=recovery)
        op.stage = "commit"
        detail = [f"write failed: {exc}", *(f"recovery failed: {message}" for message in recovery)]
        raise ConfigError(*detail) from exc
    return changed


def _checked_preview(config):
    preview = preview_config(config)
    if not preview["valid"]:
        raise ConfigError(*preview["errors"])
    return preview


def save_repo(config):
    with diagnostics.Operation("repo_save", "validate") as op:
        preview = _checked_preview(config)
        names = (PATCH_FILE, "all.json", SPOT_FILE, TWEAK_FILE)
        if preview["config"]["bot_names"] is not None:
            names += (NAME_FILE,)
        op.fields.update(row_count=preview["row_count"], target_files=list(names))
        with WRITE_LOCK:
            op.stage = "snapshot"
            before = _snapshot(PATCHES, names)
            op.stage = "commit"
            desired = {name: preview["files"][name].encode("utf-8") for name in names if name != TWEAK_FILE}
            desired[TWEAK_FILE] = _ini_update_bytes(before[TWEAK_FILE], preview["config"], update_tweaks)
            changed = _commit(PATCHES, desired, before, op)
        op.emit("Repository configuration saved", saved=list(names), written=changed)
        return dict(saved=list(names), row_count=preview["row_count"])


def _ini_update_bytes(before, config, update):
    before = before or b""
    for bom, encoding in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8")):
        if before.startswith(bom):
            text = before[len(bom):].decode(encoding, errors="surrogateescape")
            return bom + update(text, config).encode(encoding, errors="surrogateescape")
    return update(before.decode("utf-8", errors="surrogateescape"), config).encode("utf-8", errors="surrogateescape")


def _create_backup(game_dir, before, writes):
    backups = game_dir / BACKUP_ROOT
    if not _safe_entry(backups, directory=True):
        backups.mkdir(exist_ok=True)
    _safe_entry(backups, directory=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = 0
    while True:
        backup = backups / (stamp if suffix == 0 else f"{stamp}_{suffix:03d}")
        try:
            backup.mkdir()
            break
        except FileExistsError:
            suffix += 1
    files = [name for name, data in before.items() if data is not None and
             (name != MOD_FILE or name in writes and data != writes[name])]
    absent = [name for name in writes if before[name] is None]
    for name in files:
        dest = game_dir / f"{MOD_FILE}.{backup.name}.bak" if name == MOD_FILE else backup / name
        _atomic_write(dest, before[name])
    _atomic_write(backup / "manifest.json", json_text(dict(files=files, absent=absent,
                  config_bak=MOD_FILE in files)).encode("utf-8"))
    return backup.name


def _installed_semver(game_dir):
    try:
        marker = {m[2].lower(): _unquote(m[3]) for section, m, _ in
                  _ini_lines(_read_ini(game_dir / "bf1bot_patch_version.txt")) if not section and m}
        if marker.get("version_scheme") == "semver":
            version = marker.get("version")
            parse_version(version)
            return version
    except (OSError, ValueError):
        pass
    return None


def _proxy_downgrade(installed):
    return installed is not None and (
        parse_version(installed).precedence_key() > parse_version(RELEASE_VERSION.removeprefix("v")).precedence_key())


PROXY_INSTALL_HINT = ("补丁代理需要游戏目录中有效的原版 bf1bot.dll。请从完整补丁包运行「一键安装.bat」，"
                      "确认安装成功时显示的目录与游戏目录一致。若安装器找不到原版，请先导入原版离线模组 ZIP。")


def _has_upstream_module(game_dir):
    # Match Test-OriginalBf1BotDll in the installer. Existing files may be truncated or renamed proxies.
    path = game_dir / "bf1bot.dll"
    if not _safe_entry(path) or path.stat().st_size < OFFLINE_MOD_MIN_BYTES:
        return False
    with path.open("rb") as stream:
        dos = stream.read(64)
        if len(dos) != 64 or not dos.startswith(b"MZ"):
            return False
        pe_offset, = struct.unpack_from("<I", dos, 60)
        if not 64 <= pe_offset <= 0x10000:
            return False
        stream.seek(pe_offset)
        nt = stream.read(84)
    return (len(nt) == 84 and nt[:6] == b"PE\0\0\x64\x86"
            and struct.unpack_from("<H", nt, 22)[0] & 0x2000 != 0
            and struct.unpack_from("<H", nt, 24)[0] == 0x20B
            and struct.unpack_from("<I", nt, 80)[0] > 0xECA368)


def _project_proxy_image(path):
    if _safe_entry(path) and path.stat().st_size <= 2 * 1024 * 1024:
        image = path.read_bytes()
        if b"dinput8 proxy attach" in image:
            return image
    return None


def _proxy_install_hint(game_dir):
    if (game_dir / "BF1OFFLINE.exe").is_file() and not _has_upstream_module(game_dir):
        return PROXY_INSTALL_HINT
    return None


def check_launch_proxy_layout(game_dir):
    target = game_dir / PROXY_FILE
    if not _safe_entry(target):
        if _has_upstream_module(game_dir) or _installed_semver(game_dir):
            raise ConfigError("此游戏目录缺少启动补丁所需的 dinput8.dll。请从完整补丁包运行「一键安装.bat」。")
    elif _project_proxy_image(target) is not None and not _has_upstream_module(game_dir):
        raise ConfigError(PROXY_INSTALL_HINT)


def _proxy_update_available(game_dir):
    if _proxy_downgrade(_installed_semver(game_dir)):
        return False
    source, target = _proxy_dll_path(), game_dir / PROXY_FILE
    if not _has_upstream_module(game_dir) or not source.is_file():
        return False
    if not _safe_entry(target):
        return _project_proxy_image(source) is not None
    if source.samefile(target):
        return False
    # When a DLL already exists, only preselect a replacement for our own proxy.
    installed = _project_proxy_image(target)
    if installed is None:
        return False
    supplied = _project_proxy_image(source)
    return supplied is not None and supplied != installed


def deploy_to_game_dir(config, game_dir, options=None):
    diagnostics.add_game_dir(game_dir)
    with diagnostics.Operation("game_deploy", "validate", game_dir="<GAME_DIR>") as op:
        preview = _checked_preview(config)
        options = _object({} if options is None else options, {"write_mod_config", "copy_proxy_dll"}, "options")
        for name, value in options.items():
            _check_field(value, boolean(False, ""), name)
        game_dir = _game_path(game_dir)
        write_config = options.get("write_mod_config", False)
        op.fields.update(write_mod_config=write_config, row_count=preview["row_count"])
        with WRITE_LOCK:
            if options.get("copy_proxy_dll"):
                installed = _installed_semver(game_dir)
                if _proxy_downgrade(installed):
                    raise ConfigError(f"游戏目录已安装 v{installed}，不能用配置台 {RELEASE_VERSION} 覆盖 dinput8.dll。"
                                      "请使用新版补丁包目录中的「参数控制台.bat」。")
                if not _has_upstream_module(game_dir):
                    raise ConfigError(PROXY_INSTALL_HINT)
            copy_proxy = options["copy_proxy_dll"] if "copy_proxy_dll" in options else _proxy_update_available(game_dir)
            install_hint = None if copy_proxy else _proxy_install_hint(game_dir)
            op.fields["copy_proxy_dll"] = copy_proxy
            op.emit("Deployment preflight passed")
            # Keep one pristine snapshot of the files this console may overwrite.
            ensure_vanilla_backup(game_dir)
            op.stage = "snapshot"
            files = list(DEPLOY_FILES if copy_proxy else (PATCH_FILE, SPOT_FILE, MOD_FILE, TWEAK_FILE))
            if MOD_FILE in files and not write_config and not operations_active(preview["config"]["operations"]):
                files.remove(MOD_FILE)
            if preview["config"]["bot_names"] is not None:
                if NAME_FILE not in files:
                    files.append(NAME_FILE)
            elif NAME_FILE in files:
                files.remove(NAME_FILE)
            if preview["config"]["map_list"]["mode"] is not None and MAP_FILE not in files:
                files.append(MAP_FILE)
            before = _snapshot(game_dir, files)
            desired = {name: preview["files"][name].encode("utf-8") for name in (PATCH_FILE, SPOT_FILE)}
            desired[TWEAK_FILE] = _ini_update_bytes(before[TWEAK_FILE], preview["config"], update_tweaks)
            if NAME_FILE in files:
                desired[NAME_FILE] = preview["files"][NAME_FILE].encode("utf-8")
            if preview["config"]["map_list"]["mode"] is not None:
                op.stage = "parse"
                desired[MAP_FILE] = _ini_update_bytes(before[MAP_FILE], preview["config"]["map_list"], update_map_list)
            if write_config:
                op.stage = "parse"
                if preview["config"]["rules"]["upstream_only"]:
                    for prior in reversed(list_backups(game_dir)):
                        if MOD_FILE in prior["files"] or MOD_FILE in prior["absent"]:
                            backup = game_dir / BACKUP_ROOT / prior["id"]
                            existed = MOD_FILE in prior["files"]
                            original = _game_document(_backup_file(backup, MOD_FILE, prior["config_bak"]).read_bytes()) if existed else ""
                            merged = _game_document(before[MOD_FILE], original, restore_gameplay)
                            desired[MOD_FILE] = merged if merged or existed else None
                            break
                else:
                    desired[MOD_FILE] = _game_document(before[MOD_FILE], preview["config"], update_game_config)
            elif operations_active(preview["config"]["operations"]):
                # Ticket overrides are explicit numbers (-1 keeps the stock value), so
                # they are written even when the [Bots] switches are left untouched.
                op.stage = "parse"
                desired[MOD_FILE] = _game_document(before[MOD_FILE], preview["config"]["operations"],
                                                      update_operations)
            if copy_proxy:
                op.stage = "snapshot"
                source = _proxy_dll_path()
                if not _safe_entry(source):
                    raise ConfigError(f"compiled proxy not found: {source}", category="not_found")
                desired[PROXY_FILE] = source.read_bytes()
            op.stage = "backup"
            backup_id = _create_backup(game_dir, before, desired)
            op.fields["backup_id"] = backup_id
            op.emit("Deployment backup created", target_files=list(desired))
            op.stage = "commit"
            try:
                changed = _commit(game_dir, desired, before, op)
            except ConfigError as exc:
                op.fields["rollback_hint"] = f"Restore backup {backup_id} from the game directory panel"
                raise ConfigError(*exc.errors, f"backup available: {backup_id}") from exc
            elite_profile = elite_profile_status(game_dir)
        op.emit("Deployment committed", written=changed)
        return dict(game_dir=str(game_dir), backup_id=backup_id, written=changed, row_count=preview["row_count"],
                    elite_profile=elite_profile, proxy_install_hint=install_hint)


def _backup_contents(path):
    if not _safe_entry(path, directory=True) or not _safe_entry(path / "manifest.json"):
        raise ConfigError(f"backup not found: {path.name}", category="not_found")
    manifest = read_json(path / "manifest.json")
    if not isinstance(manifest, dict):
        raise ConfigError(f"invalid backup manifest: {path.name}")
    files, absent = manifest.get("files"), manifest.get("absent")
    for names in (files, absent):
        if not isinstance(names, list) or any(name not in DEPLOY_FILES for name in names) or len(names) != len(set(names)):
            raise ConfigError(f"invalid backup manifest: {path.name}")
    if set(files) & set(absent):
        raise ConfigError(f"invalid backup manifest: {path.name}")
    use_bak = manifest.get("config_bak") is True
    if any(not _safe_entry(_backup_file(path, name, use_bak)) for name in files):
        raise ConfigError(f"incomplete backup: {path.name}")
    return dict(id=path.name, files=files, absent=absent, config_bak=use_bak)


def _backup_file(backup, name, config_bak):
    return backup.parent.parent / f"{MOD_FILE}.{backup.name}.bak" if config_bak and name == MOD_FILE else backup / name


def list_backups(game_dir):
    root = _game_path(game_dir) / BACKUP_ROOT
    with WRITE_LOCK:
        if not _safe_entry(root, directory=True):
            return []
        results = []
        for path in sorted(root.iterdir(), key=lambda p: (p.name[:15], int(p.name[16:] or "0")) if BACKUP_ID.fullmatch(p.name) else ("", 0), reverse=True):
            if BACKUP_ID.fullmatch(path.name):
                try:
                    results.append(_backup_contents(path))
                except (ValueError, OSError):
                    continue
    return results


def rollback_backup(game_dir, backup_id):
    with diagnostics.Operation("game_rollback", "validate", game_dir="<GAME_DIR>") as op:
        game_dir = _game_path(game_dir)
        if not isinstance(backup_id, str) or not BACKUP_ID.fullmatch(backup_id):
            raise ConfigError("invalid backup ID")
        op.fields["backup_id"] = backup_id
        root = game_dir / BACKUP_ROOT
        with WRITE_LOCK:
            op.stage = "backup"
            if not _safe_entry(root, directory=True):
                raise ConfigError("backup directory not found", category="not_found")
            backup = root / backup_id
            op.category = "config_parse_error"
            manifest = _backup_contents(backup)
            op.stage, op.category = "snapshot", None
            restore = {name: _backup_file(backup, name, manifest["config_bak"]).read_bytes()
                       for name in manifest["files"]} | dict.fromkeys(manifest["absent"])
            before = _snapshot(game_dir, restore)
            if MOD_FILE in restore and before[MOD_FILE] is not None:
                prior = _game_document(restore[MOD_FILE])
                merged = _game_document(before[MOD_FILE], prior, restore_gameplay)
                if merged or restore[MOD_FILE] is not None:
                    restore[MOD_FILE] = merged
                if restore[MOD_FILE] != before[MOD_FILE]:
                    _create_backup(game_dir, {MOD_FILE: before[MOD_FILE]}, {MOD_FILE: restore[MOD_FILE]})
            op.stage = "commit"
            _commit(game_dir, restore, before, op)
        op.stage = "rollback"
        op.emit("Deployment backup restored", restored=manifest["files"], removed=manifest["absent"])
        return dict(game_dir=str(game_dir), backup_id=backup_id, restored=manifest["files"], removed=manifest["absent"])


def _runtime_logs(game_dir):
    paths = (path for path in (game_dir / "reports").glob("runtime_*.log")
             if RUNTIME_NAME.fullmatch(path.name) and path.is_file())
    return sorted(paths, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)


def _numbers(text, *fields):
    tokens = dict((k, int(v)) for k, v in re.findall(r"\b([a-z_]+)=(\d+)\b", text))
    return {key: tokens[key] for key in fields if key in tokens}


def read_patch_log(path, pid=None):
    path = Path(path)
    if not path.is_file():
        return None
    sessions = {}
    latest = attached = None
    with path.open(encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            match = PATCH_HEAD.match(line)
            if not match or (pid is not None and int(match["pid"]) != pid):
                continue
            body, current_pid = match["body"], int(match["pid"])
            attach = body.startswith("=== dinput8 proxy attach")
            if attach or current_pid not in sessions:
                sessions[current_pid] = dict(
                    pid=current_pid, **runtime.proxy_build_info(body if attach else ""),
                    patch_summary=None, watchdog=None, reverted=[], elite_startup=None, elite_deployment=None,
                    spot_engine=None, spot_hooks=None, spot_config=None, spot_stats=None, spot_stats_samples=[],
                )
            latest = sessions[current_pid]
            if attach:
                attached = latest
            elif body.startswith("elite_startup "):
                latest["elite_startup"] = _numbers(body, "ai_enabled", "player_enabled", "data_path_arg")
            elif body.startswith("elite_deployment ") and ("companion_missing_mask=" in body or "companion_ready_mask=" in body):
                status = _numbers(body, "companion_missing_mask", "companion_ready_mask", "ready_mask", "team",
                                  "carrier_match", "port_mask", "linked_mask", "blueprint_mask", "primary_mask", "rule_blocked_mask")
                if "companion_ready_mask" in status:
                    status["companion_missing_mask"] = 0
                latest["elite_deployment"] = status
            elif body.startswith("perf_topology "):
                topology = re.search(r"requested=(\w+) mode=([\w+]+) l3=(\d+)MB/(\d+)MB eff_tiers=(\d+).*?phys=(\d+) lps=(\d+) applied=([01])", body)
                if topology:
                    latest["topology"] = dict(zip(("requested","mode","l3_top","l3_next","tiers","cores","threads","applied"), topology.groups()))
            elif body.startswith("patch summary:"):
                latest["patch_summary"] = _numbers(body, "ok", "fail", "skipped")
            elif body.startswith("watchdog end:"):
                latest["watchdog"] = _numbers(body, "applied", "failed", "total")
            elif "REVERTED" in body:
                latest["reverted"].append(body)
            elif body.startswith("spot_engine "):
                latest["spot_engine"] = body.removeprefix("spot_engine ")
            elif body.startswith("spot_hooks "):
                if latest["spot_hooks"] is None:
                    latest["spot_hooks"] = dict(status=None, installed=None, watchdog=None)
                hooks = latest["spot_hooks"]
                if body.startswith("spot_hooks watchdog "):
                    hooks["watchdog"] = _numbers(body, "intact", "total")
                else:
                    hooks["status"] = body.removeprefix("spot_hooks ")
                    hooks["installed"] = _numbers(body, "installed").get("installed")
            elif body.startswith("spot_config "):
                latest["spot_config"] = _numbers(body, "inf", "veh", "aa", "bot_cd", "target_cd")
            elif body.startswith("spot_stats "):
                stats = _numbers(body, "total", "infantry", "vehicle", "aa")
                latest["spot_stats"] = stats
                latest["spot_stats_samples"].append(dict(time=match["time"], **stats))
    return attached or latest


def proxy_identity(patch):
    if patch is None:
        return None
    return {key: patch[key] for key in ("pid", "version", "build", "revision", "git_commit")}


def _file_info(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return dict(exists=False, size=None, mtime=None)
    directory = path.is_dir()
    return dict(exists=True, size=None if directory else info.st_size, mtime=info.st_mtime)


def inspect_game_dir(game_dir):
    with diagnostics.Operation("game_inspect", "validate", game_dir="<GAME_DIR>") as op:
        game_dir = _game_path(game_dir)
        op.stage = "inspect"
        with WRITE_LOCK:
            installed = _installed_semver(game_dir)
            downgrade = _proxy_downgrade(installed)
            result = dict(
                game_dir=str(game_dir),
                files={name: _file_info(game_dir / name) for name in GAME_FILES},
                installed_version=installed,
                proxy_downgrade_blocked=downgrade,
                proxy_install_hint=_proxy_install_hint(game_dir),
                proxy_update_available=not downgrade and _proxy_update_available(game_dir),
                elite_profile=elite_profile_status(game_dir),
                patch_log=read_patch_log(game_dir / LOG_FILE),
                runtime_logs=[dict(name=path.name, path=str(path), pid=int(RUNTIME_NAME.fullmatch(path.name)[1]),
                                   **_file_info(path)) for path in _runtime_logs(game_dir)[:20]],
                backups=list_backups(game_dir),
            )
        patch = result["patch_log"]
        summary = None
        if patch:
            hooks = patch["spot_hooks"]
            summary = dict(**proxy_identity(patch), watchdog=patch["watchdog"],
                           reverted_count=len(patch["reverted"]),
                           spot_hooks=dict(installed=hooks["installed"], watchdog=hooks["watchdog"],
                                           status="installed" if hooks["installed"] else "reported") if hooks else None)
        op.emit("Game directory inspected", files={name: info["exists"] for name, info in result["files"].items()},
                patch_log=summary, backup_count=len(result["backups"]), runtime_log_count=len(result["runtime_logs"]))
        return result


def analyze_runtime_log(log_path_or_game_dir, *, game_dir=None):
    diagnostics.add_game_dir(game_dir)
    with diagnostics.Operation("runtime_log_verify", "validate") as op:
        return _analyze_runtime_log(log_path_or_game_dir, game_dir, op)


def _analyze_runtime_log(log_path_or_game_dir, game_dir, op):
    selected = Path(log_path_or_game_dir).expanduser().resolve()
    if selected.name.lower() == MOD_FILE or selected.name.lower().startswith(MOD_FILE + "."):
        raise ConfigError("config.txt 及其备份不能作为诊断日志读取。")
    if selected.is_dir():
        game_dir = selected
        diagnostics.add_game_dir(game_dir)
        candidates = _runtime_logs(game_dir)
        if not candidates:
            raise ConfigError(f"no runtime_<pid>.log found in {game_dir / 'reports'}", category="not_found")
        selected = candidates[0]
    elif not selected.is_file():
        raise ConfigError(f"runtime log not found: {selected}", category="not_found")
    name = RUNTIME_NAME.fullmatch(selected.name)
    pid = int(name[1]) if name else None
    if game_dir is None:
        game_dir = selected.parent.parent if selected.parent.name.lower() == "reports" else selected.parent
    else:
        game_dir = _game_path(game_dir)
    diagnostics.add_game_dir(game_dir)
    op.fields.update(game_dir="<GAME_DIR>", pid=pid)
    op.stage, op.category = "parse", "config_parse_error"
    patch_log = read_patch_log(game_dir / LOG_FILE, pid) if pid is not None else None
    op.fields["runtime_proxy"] = proxy_identity(patch_log)
    count, detail, objectives, points, ranges, movement = Counter(), [], Counter(), Counter(), [], []
    air_deployment = []
    try:
        with selected.open(encoding="utf-8", errors="replace") as handle:
            counts, plans, minutes, bots = runtime.read_log(handle, (count, detail, objectives, points, ranges),
                                                           movement, air_deployment)
        movement_counts, stalls, phases = runtime.movement_stats(movement)
        from_stuck, from_candidate = runtime.vault_delays(movement)
    except (KeyError, ValueError) as exc:
        raise ConfigError(f"malformed runtime telemetry: {type(exc).__name__}", category="config_parse_error") from exc
    op.stage, op.category = "verify_subprocess", None
    op.fields["active_minutes"] = minutes
    try:
        report = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "tools" / "verify_runtime_log.py"), str(selected)],
                                capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError as exc:
        raise ConfigError("runtime verifier could not start", category="subprocess_error") from exc
    op.fields["exit_code"] = report.returncode
    if report.returncode:
        # A verifier can echo file contents in stderr. Keep only the last
        # diagnostic line and let the log sanitizer redact it before truncation.
        stderr = report.stderr.rstrip().rpartition("\n")[2]
        op.fields["stderr"] = stderr
        raise ConfigError(f"runtime verifier exited {report.returncode}", category="subprocess_error")
    op.emit("Runtime verifier completed")


    def delay_stats(samples):
        return dict(count=len(samples), mean_seconds=mean(samples) / 1000 if samples else None,
                    median_seconds=median(samples) / 1000 if samples else None)

    accepted, detours = movement_counts["vault_native_accepted"], movement_counts["route_local_recovery_begin"]
    metrics = dict(
        active_minutes=minutes, effective_bots=sorted(map(int, bots)),
        events={name: dict(count=counts[name], per_minute=counts[name] / minutes if minutes else None)
                for name in runtime.BASE},
        telemetry=dict(count),
        vehicle_crew_plans=plans,
        autoboard_confirmed=len(detail),
        deployment=dict(choices=sum(objectives.values()), objectives=len(objectives), points=len(points),
                        air_assault=air_deployment,
                        squad_spawns=count["operations_defender_squad_spawn"],
                        front_distance_m=dict(min=min(ranges), median=median(ranges), max=max(ranges)) if ranges else None),
        movement=dict(
            counts=dict(movement_counts), stalls=len(stalls), stall_median_seconds=median(stalls) if stalls else None,
            phases=[dict(serial=p["serial"], begin_ms=p["begin"], end_ms=p["end"], prior_goals=len(p["prior"]),
                         changed_goals=len(p["delays"]), stale_goals=len(p["stale"] - p["delays"].keys()),
                         median_switch_seconds=median(p["delays"].values()) if p["delays"] else None)
                    for p in phases],
            vault=dict(candidates=movement_counts["vault_candidate"], accepted=accepted, detours=detours,
                       vault_ratio=accepted / (accepted + detours) if accepted + detours else None,
                       stuck_to_accept=delay_stats(from_stuck), candidate_to_accept=delay_stats(from_candidate)),
        ),
    )
    return dict(log_path=str(selected), pid=pid, metrics=metrics, report=report.stdout, patch_log=patch_log,
                spot_config=patch_log["spot_config"] if patch_log else None,
                spot_stats=patch_log["spot_stats"] if patch_log else None)


def _preset(path, preset_id, builtin):
    entry = read_json(path)
    config = entry["config"]
    if not builtin and isinstance(config, dict):
        switches = config.get("mod_config", {}).get("bots_switches", {})
        for retired in ("Loadout", "Spawn", "Simulate", "RandomClassRanks", "GeometryProbe", "VehicleProbe"):
            switches.pop(retired, None)
    if not builtin and isinstance(config, dict) and "weapon_extensions" not in config:
        # Earlier user presets without this field selected only the baseline.
        config = config | {"weapon_extensions": {}}
    return dict(id=preset_id, builtin=builtin, name=entry["name"], description=entry["description"],
                config=normalize_config(config))


def list_presets():
    with WRITE_LOCK:
        entries = [_preset(PRESETS / f"{key}.json", key, True) for key in BUILTINS]
        users = PRESETS / "user"
        if _safe_entry(users, directory=True):
            entries.extend(_preset(path, path.stem, False) for path in sorted(users.glob("user-*.json"))
                           if ID.fullmatch(path.stem) and _safe_entry(path))
    return entries


def _diagnostic_preset_id(preset_id):
    # User IDs contain a slug derived from the user-supplied display name.
    if preset_id in BUILTINS:
        return preset_id
    match = re.fullmatch(r"user-[a-z0-9-]+-([0-9a-f]{10})", preset_id)
    return f"user-<PRESET>-{match[1]}" if match else "<PRESET>"


def save_preset(name, description, config):
    with diagnostics.Operation("preset_save", "validate") as op:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ConfigError("preset name must contain 1..100 characters")
        if not isinstance(description, str) or len(description) > 1000:
            raise ConfigError("preset description must contain at most 1000 characters")
        preview = _checked_preview(config)
        with WRITE_LOCK:
            op.stage = "commit"
            users = PRESETS / "user"
            if not _safe_entry(users, directory=True):
                users.mkdir(exist_ok=True)
            stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "preset"
            preset_id = f"user-{stem}-{uuid.uuid4().hex[:10]}"
            op.fields["preset_id"] = _diagnostic_preset_id(preset_id)
            item = dict(name=name.strip(), description=description, config=preview["config"])
            _atomic_write(users / f"{preset_id}.json", json_text(item).encode("utf-8"))
        op.emit("User preset saved", row_count=preview["row_count"])
        return dict(id=preset_id, builtin=False, **item)


def delete_preset(preset_id):
    with diagnostics.Operation("preset_delete", "validate") as op:
        if isinstance(preset_id, str):
            op.fields.update(preset_id=_diagnostic_preset_id(preset_id), builtin=preset_id in BUILTINS)
        if not isinstance(preset_id, str) or not ID.fullmatch(preset_id) or not preset_id.startswith("user-"):
            category = "security_guard" if isinstance(preset_id, str) and preset_id in BUILTINS else "validation_error"
            raise ConfigError("only user preset IDs can be deleted", category=category)
        with WRITE_LOCK:
            users = PRESETS / "user"
            path = users / f"{preset_id}.json"
            if not _safe_entry(users, directory=True) or not _safe_entry(path):
                raise FileNotFoundError("user preset not found")
            op.stage = "commit"
            path.unlink()
        op.emit("User preset deleted")


def proxy_status():
    with diagnostics.Operation("proxy_status", "inspect") as op:
        result = _proxy_status()
        op.emit("Proxy status checked", exists=result["dll"]["exists"], needs_recompile=result["needs_recompile"],
                gcc_available=result["gcc_available"])
        return result


PROXY_OVERRIDE = None


def _proxy_dll_path():
    return PROXY_OVERRIDE or PROXY / PROXY_FILE


def _proxy_status():
    dll = _proxy_dll_path()
    source = PROXY / "proxy.c"
    source_info, dll_info = _file_info(source), _file_info(dll)
    gcc = shutil.which("gcc") or next(
        (str(path) for location in (r"C:\msys64\ucrt64\bin", r"C:\msys64\mingw64\bin", r"C:\msys64\clang64\bin")
         if (path := Path(location) / "gcc.exe").is_file()), None,
    )
    needs_recompile = not dll_info["exists"] or (
        source_info["mtime"] is not None and source_info["mtime"] > dll_info["mtime"]
    )
    return dict(dll=dict(path=str(dll), **dll_info), source=dict(path=str(source), **source_info),
                gcc_available=gcc is not None, gcc_path=gcc, needs_recompile=needs_recompile)
