"""BF1BOT offline acceptance. No argument: newest runtime_<pid>.log."""
import os
import re
import sys
from collections import Counter
from math import isfinite
from pathlib import Path
from statistics import mean, median

REPORTS = Path(os.environ["BF1_REPORTS_DIR"]) if os.environ.get("BF1_REPORTS_DIR") else Path.cwd() / "reports"
BASE = dict(grenade_prepare=53, grenade_native_throw_input=43, heal=159, ammo=16,
            flare=83, revive=2305, vehicle_crew_plan=10)
V3_ROWS = 78
V3_1_ROWS = 79
V3_2_ROWS = 97
V3_4_ROWS = 107
V3_5_ROWS = 111
V3_5_R2_ROWS = 113
V3_EVENTS = set("""mortar_deploy_begin mortar_native_shot mortar_replenished mortar_seat_exit
vehicle_crew_autoboard vehicle_native_enter vehicle_approach_selected mounted_weapon mounted_native_discharge fixed_native_discharge
operations_defender_spawn_choice operations_defender_squad_spawn""".split())
SPOT_EVENTS = {"spot", "spotting", "commorose", "mark_target", "enemy_spotted", "spot_native_input"}
TELEMETRY = V3_EVENTS | SPOT_EVENTS
RECORDED_MIN = 798203/60000  # runtime_22636.log, same bot-active windows
HEADER = re.compile(r"^ms=(\d+) thread=\d+ (\w+)")
FIELDS = re.compile(r"(\w+)=([^\s]+)")
MOVEMENT = set("""operations_retreat_phase_begin operations_retreat_phase_end navigation_goal
frontline_task_invalidated navigation_stuck infantry_obstruction_probe vault_candidate vault_native_accepted vault_result
route_local_recovery_begin route_local_recovery_result corridor_path_suspended alpha_infantry_spawn_actual""".split())
SWITCH_MS = 30000
MORTAR_MODEL = "gameplay/gadgets/support/mortar/mortar_deployed_he"
MORTAR_WINDOW_MS = 15000  # Stock Mortar_Projectile_Frag.TimeToLive is 15 seconds.
MORTAR_EVENTS = {"mortar_seat_entered", "mortar_seat_exit", "mortar_deploy_begin", "mortar_native_shot",
                 "mortar_impact_assets", "native_damage", "native_vehicle_damage", "alpha_infantry_spawn_actual",
                 "vehicle_native_enter", "bots_level", "sparta_level_loaded_ready", "native_round_phase"}
MORTAR_BINDINGS = {"stock": "原版路径", "other_shell": "其他炮弹", "no_blueprint": "缺蓝图", "data_mismatch": "蓝图与炮弹数据不符",
                   "no_explosion": "缺爆炸数据", "disabled": "爆炸数据停用", "no_effect": "缺效果引用",
                   "other_effect": "其他效果", "unreadable": "无法读取", "unchecked": "未核验"}


def entity_id(value):
    if not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,16}", value or ""):
        return None
    address = int(value, 16)
    return address if 0 < address < 0xffffffffffffffff else None


class MortarEvidence:
    """Associate health records with a firing seat and its latest recorded target."""

    def __init__(self):
        self.seats = {}
        self.shots = {}
        self.round = None

    def clear(self):
        self.seats.clear()
        self.shots.clear()
        self.round = None

    def observe(self, ms, event, data, count):
        if event == "mortar_impact_assets":
            count["mortar_asset_rows"] += 1
        if event in ("bots_level", "sparta_level_loaded_ready"):
            self.clear()
            return
        if event == "native_round_phase":
            phase = data.get("entity"), data.get("generation"), data.get("phase")
            if phase != self.round:
                self.clear()
                self.round = phase
            return
        bot = data.get("index", data.get("shooter"))
        if not bot or len(bot) > 3 or not bot.isascii() or not bot.isdecimal():
            return
        if event in ("mortar_seat_entered", "mortar_seat_exit", "mortar_deploy_begin", "alpha_infantry_spawn_actual"):
            self.seats.pop(bot, None)
            self.shots.pop(bot, None)
            entity = entity_id(data.get("entity"))
            if (event == "mortar_seat_entered" and entity and data.get("seat") == "0"
                    and data.get("model", "").lower() == MORTAR_MODEL):
                self.seats[bot] = entity, ms
            return
        seat = self.seats.get(bot)
        if not seat or seat[1] > ms:
            return
        entity = seat[0]
        if event == "vehicle_native_enter":
            if data.get("confirmed") == "1" and entity_id(data.get("entity")) != entity:
                self.seats.pop(bot)
                self.shots.pop(bot, None)
            return
        if event == "mortar_native_shot":
            self.shots.pop(bot, None)
            before, after = data.get("ammo_before", ""), data.get("ammo_after", "")
            target = entity_id(data.get("target"))
            if (target and data.get("kind") in ("0", "1") and len(before) <= 10 and len(after) <= 10
                    and before.isdecimal() and after.isdecimal()
                    and int(before) > int(after)):
                self.shots[bot] = dict(ms=ms, kind=data["kind"], target=target, rounds=data.get("rounds"), local=None)
            return
        shot = self.shots.get(bot)
        if event == "mortar_impact_assets":
            if entity_id(data.get("entity")) == entity:
                count["mortar_asset_samples"] += 1
                for field in ("shell", "impact", "dud"):
                    status = data.get(field)
                    count[f"mortar_{field}_{status if status in MORTAR_BINDINGS else 'unreadable'}"] += 1
                role = data.get("target_role")
                if (shot and shot["local"] is None and shot["kind"] == "0" and 0 <= ms - shot["ms"] <= MORTAR_WINDOW_MS and shot["rounds"]
                        and shot["rounds"] == data.get("rounds") and shot["target"] == entity_id(data.get("target"))
                        and role in ("local_soldier", "other_soldier")):
                    shot["local"] = role == "local_soldier"
                    count["mortar_soldier_identity_samples"] += 1
                    count["mortar_local_soldier_targets"] += shot["local"]
            return
        if not shot or not 0 <= ms - shot["ms"] <= MORTAR_WINDOW_MS:
            return
        if self.round and self.round[1] and data.get("generation", self.round[1]) != self.round[1]:
            return
        vehicle = event == "native_vehicle_damage"
        if (shot["kind"] != ("1" if vehicle else "0") or
                entity_id(data.get("attacker_vehicle" if vehicle else "shooter_vehicle")) != entity or
                entity_id(data.get("target" if vehicle else "victim_body")) != shot["target"]):
            return
        try:
            flags = int(data["flags"], 0)
            before, after = float(data["before"]), float(data["after"])
        except (KeyError, ValueError):
            return
        # The upstream cavalry observer at 0x13c2ba..0x13c373 names bit 2
        # of the original DamageInfo flags "explosive".
        if flags >= 0 and flags & 4 and isfinite(before) and isfinite(after) and before > 0 and before > after:
            count["mortar_target_vehicle_damage" if vehicle else "mortar_target_soldier_damage"] += 1
            if shot["local"]:
                count["mortar_local_soldier_damage"] += 1


def proxy_build_info(line):
    """Read current release fields and the older (build N / vX.Y) attachment."""
    legacy = re.search(r"proxy attach \(build (\d+) / ([^)]+)\)", line)
    fields = dict(re.findall(r"(?:^|\s)(version|revision|commit)=([a-zA-Z0-9.+_-]+)(?=\s|$)", line))
    commit = fields.get("commit", "")
    return {
        "build": int(legacy[1]) if legacy else None,
        "version": fields.get("version") or (legacy[2] if legacy else None),
        "revision": fields.get("revision"),
        "git_commit": commit if re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit) else None,
    }


def vehicle_class(model):
    if not model or model == "unknown":
        return "未知"
    m = model.lower()
    big = any(k in m for k in ("armoredtrain", "armouredtrain", "ironduke", "char2c", "char_2c"))
    air = ("zeppelin" in m or "airship" in m) and not ("astratorres" in m or "coastalairship" in m)
    return "巨兽" if big or air else "普通"

def family(model):
    m = model.lower()
    if m == "xpack1/gameplay/vehicles/gbr_bl9/gbr_bl9":
        return "BL 9.2"
    groups = (
        ("MG", ("vickershmg", "heavy_machine_gun", "dummydualmgs", "stationarymg", "maxim_hmg")),
        ("AA", ("qf1", "stationaryaa")),
        ("野战炮", ("fieldgun", "fk_96", "howitzer", "fortressturret")),
        ("飞机", ("scoutplane", "2seater", "bomber", "halberstadt", "caproni", "bristol", "albatros",
                  "gothagiv", "spad_s", "rumpler", "salmson", "fokker", "sopwith", "plane", "hansa_", "airco_", "ilya")),
    )
    return next((kind for kind, names in groups if any(n in m for n in names)), "其他" if m else "未知")

def read_log(lines, extra=None, movement=None, air_deployment=None):
    counts, plans, active, models, bots = Counter(), [], {}, {}, set()
    mortar = MortarEvidence() if extra is not None else None
    last = start = None
    air = None
    match = 1
    played = 0
    for line in lines:
        h = HEADER.match(line)
        if not h:
            continue
        ms, event = int(h[1]), h[2]
        last = ms if last is None else max(last, ms)
        if movement is not None and (event in MOVEMENT or event == "sparta_level_unload_cleanup"):
            movement.append((ms, event, dict(FIELDS.findall(line))))
        if event == "sparta_level_unload_cleanup":
            if mortar is not None:
                mortar.clear()
            air = None
            if start is not None:
                played += max(0, ms-start)
            start = None
            active.clear()
            models.clear()
            match += 1
            continue
        if air_deployment is not None:
            if event in ("navigation_resource", "navigation_resource_unavailable"):
                d = dict(FIELDS.findall(line))
                air = None
                if d.get("mode") == "AirAssault0" and d.get("map"):
                    air = dict(map=d["map"], navigation_missing=event.endswith("_unavailable") or d.get("loaded") == "0",
                               peak_points=None, wait_events=0)
                    air_deployment.append(air)
            elif air is not None:
                if event == "vehicle_deployment_census":
                    points_seen = dict(FIELDS.findall(line)).get("points", "")
                    if points_seen.isdecimal():
                        air["peak_points"] = max(air["peak_points"] or 0, int(points_seen))
                elif event == "bots_spawn_wait" and "reason=no_enabled_team_spawn" in line.split():
                    air["wait_events"] += 1
                elif event == "vehicle_navigation_resource":
                    d = dict(FIELDS.findall(line))
                    if d.get("mode", "AirAssault0") != "AirAssault0" or d.get("map", air["map"]) != air["map"]:
                        air = None
        mortar_event = mortar is not None and event in MORTAR_EVENTS
        if not mortar_event and event not in BASE and event not in TELEMETRY and event not in ("support_begin", "vehicle_crew_request",
                "vehicle_occupancy_confirmed", "vehicle_crew_release", "vehicle_crew_delivery",
                "native_vehicle_census", "setbot_command", "alpha_infantry_spawn_actual", "bots_spawn_requested"):
            continue
        d = dict(FIELDS.findall(line))
        if extra is not None:
            count, detail, objectives, points, ranges = extra
            if mortar_event:
                mortar.observe(ms, event, d, count)
            if event in TELEMETRY:
                count[event] += 1
            if event == "mortar_deploy_begin":
                count["mortar_limit_"+d["team_limit"]] += 1
            if event == "vehicle_crew_autoboard":
                detail.append(line.strip())
            if event in ("native_vehicle_census", "vehicle_approach_selected", "vehicle_native_enter", "fixed_native_discharge"):
                model = d.get("model") or models.get(d.get("entity"), (0, ""))[1]
                if family(model) == "BL 9.2":
                    if event == "native_vehicle_census":
                        count["bl9_seen"] += 1
                    elif event == "vehicle_approach_selected" and d.get("fixed") == "1":
                        count["bl9_approach"] += 1
                    elif event == "fixed_native_discharge":
                        count["bl9_discharge"] += 1
            if event in ("vehicle_native_enter", "vehicle_approach_selected") and d.get("fixed") == "1":
                count["fixed_approach" if event == "vehicle_approach_selected" else
                      "fixed_enter" if d.get("confirmed") == "1" else "fixed_failed"] += 1
                if event == "vehicle_native_enter" and d.get("confirmed") == "1":
                    count["fixed_"+family(models.get(d["entity"], (0,""))[1])] += 1
            if event == "operations_defender_spawn_choice":
                objectives[match,d["objective"]] += 1
                points[match,d["point"]] += 1
                ranges.append(float(d["front_distance"]))
            if event in ("mounted_weapon", "mounted_native_discharge") and int(d["seat"]) > 0:
                source = family(models.get(d["entity"], (0,""))[1])
                if d["target"].strip("0") and source == "飞机":
                    target = family(models.get(d["target"], (0,""))[1])
                    count["air_"+event+"_"+target] += 1
                if d["target"].strip("0") and source == "未知":
                    count["air_source_unknown"] += 1
        if event == "support_begin":
            event = d.get("kind")
        if event in BASE or event == "alpha_infantry_spawn_actual" or (event == "bots_spawn_requested" and d.get("result") == "0"):
            if start is None:
                start = ms
        if event in BASE:
            counts[event] += 1
        if event == "setbot_command":
            bots.add(d["effective"])
        if event == "native_vehicle_census":
            models[d["entity"]] = ms, d["model"]
        if event == "vehicle_crew_plan":
            entity = d["entity"]
            seen, model = models.get(entity, (-10000, ""))
            model = d.get("model", model if 0 <= ms-seen <= 5000 else "")
            p = dict(ms=ms, index=d["index"], entity=entity, seat=d["seat"],
                     model=model, local=d.get("driver_local", "?"), request="—", occupied=False)
            plans.append(p)
            active[p["index"]] = p
        if event in ("vehicle_crew_request", "vehicle_occupancy_confirmed", "vehicle_crew_release", "vehicle_crew_delivery"):
            p = active.get(d["index"])
            if not p or p["entity"] != d["entity"] or ms < p["ms"]:
                continue
            if event in ("vehicle_crew_release", "vehicle_crew_delivery"):
                del active[d["index"]]
            elif d["seat"] == p["seat"]:
                if event == "vehicle_crew_request":
                    p["request"] = d["result"]
                elif p["request"] == "0" and d.get("player","").strip("0") and d["player"] == d.get("occupant"):
                    p["occupied"] = True
    if start is not None:
        played += last-start
    return counts, plans, played/60000, bots

def movement_stats(records):
    counts = Counter()
    stalls, phases, goals, repeated = [], [], {}, {}
    phase = None
    for ms, event, data in records:
        counts[event] += 1
        if event == "sparta_level_unload_cleanup":
            goals.clear()
            repeated.clear()
            phase = None
        elif event == "operations_retreat_phase_begin":
            prior = {key: goal for key,(t,goal) in goals.items() if 0 <= ms-t <= SWITCH_MS}
            phase = dict(serial=data["serial"], begin=ms, end=None, prior=prior, delays={}, stale=set())
            phases.append(phase)
        elif event == "operations_retreat_phase_end" and phase and data["serial"] == phase["serial"]:
            phase["end"] = ms
        elif event == "navigation_goal":
            key, goal = (data["team"],data["index"]), data["goal"]
            goals[key] = ms, goal
            if phase and 0 <= ms-phase["begin"] <= SWITCH_MS and key in phase["prior"] and key not in phase["delays"]:
                if goal == phase["prior"][key]:
                    phase["stale"].add(key)
                else:
                    phase["delays"][key] = (ms-phase["begin"])/1000
        elif event == "navigation_stuck":
            stalls.append(float(data["measured_seconds"]))
            key = data["index"], data["goal"]
            if key in repeated and 0 <= ms-repeated[key] <= 10000:
                counts["repeat_stuck"] += 1
            repeated[key] = ms
        elif event == "vault_result":
            counts["vault_crossed"] += data["crossed"] == "1"
        elif event == "route_local_recovery_result":
            counts["recovery_moved"] += data["moved"] == "1"
    return counts, stalls, phases

def vault_delays(records):
    stuck, candidates = {}, {}
    from_stuck, from_candidate = [], []
    for ms, event, data in records:
        index = data.get("index")
        if event == "sparta_level_unload_cleanup":
            stuck.clear()
            candidates.clear()
        elif event == "alpha_infantry_spawn_actual":
            stuck.pop(index, None)
            candidates.pop(index, None)
        elif event == "navigation_stuck":
            stuck[index] = ms
        elif event == "vault_candidate":
            candidates[index] = ms
        elif event == "vault_native_accepted":
            for pending, window, paired in ((stuck, 5000, from_stuck), (candidates, 1500, from_candidate)):
                start = pending.pop(index, None)
                if start is not None and 0 <= ms-start <= window:
                    paired.append(ms-start)
    return from_stuck, from_candidate


def print_vault(records, counts):
    print("\nv3.4 翻越响应")
    vault, detour = counts["vault_native_accepted"], counts["route_local_recovery_begin"]
    fraction = f"（翻越占 {vault/(vault+detour):.1%}）" if vault+detour else ""
    print(f"  翻越候选 {counts['vault_candidate']}；原生触发 : 侧移绕路 = {vault} : {detour}{fraction}")
    stuck, candidate = vault_delays(records)
    for label, samples, seconds in (("卡死日志 → 原生接受", stuck, 5), ("候选 → 原生接受", candidate, 1.5)):
        duration = f"平均 {mean(samples)/1000:.3f}s / 中位 {median(samples)/1000:.3f}s" if samples else "无配对样本"
        print(f"  {label}：{duration}（同局同 bot，≤{seconds:g}s，n={len(samples)}）")
    print("  卡死日志晚于实际碰墙；该项不是首触墙延迟。")


def print_movement(records):
    counts, stalls, phases = movement_stats(records)
    print("\nv3.2 推进与脱困（旧版日志也可对照）")
    print(f"  原生任务作废：{counts['frontline_task_invalidated']}；目标选择记录：{counts['navigation_goal']}")
    for phase in phases:
        ds = list(phase["delays"].values())
        stale = len(phase["stale"]-phase["delays"].keys())
        unknown = len(phase["prior"])-len(ds)-stale
        delay = f"中位 {median(ds):.2f}s / 最慢 {max(ds):.2f}s" if ds else "无可配对记录"
        window = f"{phase['begin']}–{phase['end']}" if phase["end"] is not None else str(phase['begin'])
        print(f"  战区序号 {phase['serial']} ({window} ms)：30s 内已换目标 {len(ds)}（{delay}）；仍重报旧目标 {stale}；无后续目标样本 {unknown}")
    if not phases:
        print("  未见战区切换；目标切换延迟无样本。")
    print("  仅配对切换前后 30s 中同队同槽的目标输出；没有记录不算滞留。")
    seconds = f"；检测中位 {median(stalls):.2f}s" if stalls else ""
    print(f"  卡死 {len(stalls)}；10s 内同槽同目标重复 {counts['repeat_stuck']}{seconds}；障碍探测 {counts['infantry_obstruction_probe']}")
    print(f"  翻越接受 {counts['vault_native_accepted']}，成功跨过 {counts['vault_crossed']}/{counts['vault_result']}；"
          f"侧移触发 {counts['route_local_recovery_begin']}，位移成功 {counts['recovery_moved']}/{counts['route_local_recovery_result']}；"
          f"共享路径暂避 {counts['corridor_path_suspended']}")
    print_vault(records, counts)

def main(path):
    count, detail, objectives, points, ranges = Counter(), [], Counter(), Counter(), []
    movement, air_deployment = [], []
    with path.open(encoding="utf8", errors="replace") as f:
        counts, plans, minutes, bots = read_log(f, (count, detail, objectives, points, ranges), movement, air_deployment)
    print(f"{path.name} | bot 活动窗口 {minutes:.2f} min | setbot effective={','.join(sorted(bots)) or '未记录'}")
    print("时长：各局首次出生请求成功、实际出生或目标事件，至卸图或日志末尾。")
    print("对照：指定 90 bot / 30 min；原 runtime_22636.log 实记 effective=63，活动 13.30 min、全日志 15.98 min。")
    print('事件                              次数  本次/min  指定基线/min  历史实录/min  相对指定基线')
    for key, total in BASE.items():
        rate = counts[key]/minutes if minutes else None
        result = f"{rate:8.2f}  {total/30:12.2f}  {total/RECORDED_MIN:12.2f}  {rate/(total/30):.2f}x" if minutes else f"     N/A  {total/30:12.2f}  {total/RECORDED_MIN:12.2f}  N/A"
        print(f"{key:<30} {counts[key]:5d}  {result}")
    for title, subset in (("非战争巨兽", [p for p in plans if vehicle_class(p['model']) == '普通']),
                          ("玩家驾驶（座位 0 已核对）", [p for p in plans if p['local'] == '1'])):
        print(f"\n{title}：{len(subset)} 条计划")
        for p in subset:
            print(f"  ms={p['ms']} bot={p['index']} entity={p['entity']} seat={p['seat']} "
                  f"model={p['model']} driver_local={p['local']} request={p['request']} "
                  f"同座占用确认={'是' if p['occupied'] else '未见'}")
    print(f"巨兽进入普通补位={sum(vehicle_class(p['model']) == '巨兽' for p in plans)}；"
          f"型号未知={sum(vehicle_class(p['model'])=='未知' for p in plans)}；司机身份未记录={sum(p['local']=='?' for p in plans)}。")
    if not plans:
        print("未观察到补位计划；本次不能判定玩家补位是否生效。")
    print("\nv3 指标（迫击炮 v2 实测对照：191 次部署、536 发、104 次自动补弹 / 14.89 min）")
    for name in ("mortar_deploy_begin", "mortar_native_shot", "mortar_replenished", "mortar_seat_exit"):
        rate = f"{count[name]/minutes:.2f}/min" if minutes else "N/A"
        print(f"  {name}: {count[name]} ({rate})")
    caps = ", ".join(f"{k.rsplit('_',1)[1]} 席={v} 次" for k,v in sorted(count.items()) if k.startswith("mortar_limit_"))
    print(f"  迫击炮部署记录的队伍上限：{caps or '未见'}")
    if count["mortar_native_shot"] or count["mortar_asset_rows"]:
        print(f"  HE 炮位扣弹后 15 秒内，同一人机、炮位与最近目标的原生爆炸伤害掉血记录"
              f"（步兵 {count['mortar_target_soldier_damage']} 条，载具 {count['mortar_target_vehicle_damage']} 条）。")
        if count["mortar_soldier_identity_samples"]:
            print(f"  已核对身份的步兵目标有 {count['mortar_soldier_identity_samples']} 条扣弹记录，"
                  f"其中本地玩家 {count['mortar_local_soldier_targets']} 条，关联该玩家实际掉血 {count['mortar_local_soldier_damage']} 条。")
        else:
            print("  本日志未记录可核验的步兵目标身份，玩家本人是否掉血待确认。")
        if count["mortar_asset_samples"]:
            for field, label in (("shell", "炮弹蓝图"), ("impact", "正常弹着效果"), ("dud", "哑弹效果")):
                counts_text = "，".join(f"{label_text} {count['mortar_'+field+'_'+status]}"
                                       for status, label_text in MORTAR_BINDINGS.items() if count['mortar_'+field+'_'+status])
                print(f"  炮位实际读取的{label}（{counts_text}）。")
        unmatched_assets = count["mortar_asset_rows"] - count["mortar_asset_samples"]
        if unmatched_assets:
            print(f"  另有 {unmatched_assets} 条资源记录未能匹配已入座的 HE 炮位。")
        if not count["mortar_asset_rows"]:
            print("  此日志未记录炮位实际加载的炮弹和弹着效果引用。")
        print("  日志按目标实体关联掉血，逐发命中和客户端特效播放仍需单独证据。")
    print(f"  存活 bot 就近补位确认：{len(detail)} 次")
    for line in detail:
        print("    " + line)
    weapons = ", ".join(f"{k}={count['fixed_'+k]}" for k in ("AA","MG","野战炮","BL 9.2","其他","未知"))
    print(f"  定点武器：接近 {count['fixed_approach']}，原生上座成功 {count['fixed_enter']}（{weapons}），失败 {count['fixed_failed']}")
    if count["bl9_seen"]:
        print(f"  BL 9.2 攻城炮观测 {count['bl9_seen']} 条，AI 接近 {count['bl9_approach']} 次，"
              f"确认入座 {count['fixed_BL 9.2']} 次，实际出弹记录 {count['bl9_discharge']} 条")
    for event, label in (("mounted_weapon","选敌采样"), ("mounted_native_discharge","实际出弹采样")):
        prefix = "air_"+event+"_"
        n = sum(v for k,v in count.items() if k.startswith(prefix))
        print(f"  飞机非驾驶席{label}：{n}（目标 AA {count[prefix+'AA']}，目标未识别 {count[prefix+'未知']}）")
    print(f"  非驾驶席有目标但载具型号未知：{count['air_source_unknown']} 条，不归因飞机")
    print(f"  行动防守部署：{sum(objectives.values())} 条 / {len(objectives)} 局内据点 / {len(points)} 局内部署点；小队部署记录 {count['operations_defender_squad_spawn']}")
    if ranges:
        rs = sorted(ranges)
        print(f"    前线距离：中位 {rs[len(rs)//2]:.1f} m，范围 {rs[0]:.1f}–{rs[-1]:.1f} m")
        for (game, obj), n in objectives.most_common():
            print(f"    局 {game} objective={obj}：{n}")
    print(f"  主动标记相关遥测：{sum(count[e] for e in SPOT_EVENTS)} 条（v3 未注入标记）")
    print_movement(movement)
    if air_deployment:
        print("\n空中突击部署（按服务端地图加载）")
        for i, air in enumerate(air_deployment, 1):
            navigation = "缺失" if air["navigation_missing"] else "已加载"
            peak = "未记录" if air["peak_points"] is None else air["peak_points"]
            print(f"  第 {i} 次 {air['map']}，导航资源{navigation}，载具部署点峰值 {peak}，"
                  f"等待可用阵营出生点 {air['wait_events']} 次")
    patchlog = path.parent / "bf1bot_patch.log"
    if not patchlog.is_file() and path.parent.name.lower() == "reports":
        patchlog = path.parent.parent / "bf1bot_patch.log"
    pid = path.stem.split('_')[-1]
    if patchlog.is_file():
        own = [line for line in patchlog.read_text(encoding="utf8",errors="replace").splitlines() if f"pid={pid}]" in line]
        starts = [i for i,line in enumerate(own) if "proxy attach" in line]
        own = own[starts[-1]:] if starts else []
        if own:
            info = proxy_build_info(own[0])
            hooks = next((m[1] for line in own if (m := re.search(r"\bv35_hooks installed=(\d+)", line))), None)
            print(f"同 PID 代理版本 {info['version'] or '未记录'}，修订 {info['revision'] or '未记录'}，"
                  f"Git 提交 {info['git_commit'] or '未记录'}，载具与行动钩子数 {hooks or '未记录'}")
        actual = next((m for line in own if (m := re.search(r"watchdog end: applied=(\d+) failed=0 total=\1\s*$", line))), None)
        if actual and not any("REVERTED" in line for line in own):
            n = int(actual[1])
            label = {V3_5_R2_ROWS:"v3.5-r2 实机候选", V3_5_ROWS:"v3.5 实机候选", V3_4_ROWS:"v3.4 全量", V3_2_ROWS:"v3.2/v3.3 全量", V3_1_ROWS:"v3.1 全量", V3_ROWS:"v3 全量",32:"v2 全量"}.get(n,"部分表")
            print(f"同 PID 代理：{label} / {n} 条通过")
        else:
            print("同 PID 代理：未找到本次完整通过的 watchdog 记录")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print("Usage: verify_runtime_log.py [path/to/runtime_<pid>.log]")
        print("Without arguments, reads the newest runtime_<pid>.log from $BF1_REPORTS_DIR or ./reports.")
        sys.exit(0)
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        if not target.is_file():
            sys.exit(f"error: runtime log not found: {target}")
    else:
        logs = list(REPORTS.glob("runtime_[0-9]*.log"))
        if not logs:
            sys.exit(
                f"error: no runtime_<pid>.log found in {REPORTS} "
                "(pass a log file path or set BF1_REPORTS_DIR)"
            )
        target = max(logs, key=lambda p: p.stat().st_mtime_ns)
    main(target)
