> 本文保留 v1 逆向分析。当前生效补丁以 [bf1bot_patches.txt](bf1bot_patches.txt) 与 [CHANGELOG.md](../docs/CHANGELOG.md) 为准（v2 起已移除 v1 的 C3 `0x7D3A2` 与 C4 `0x96733`，改由 `0x227300–0x2274B5` 代码洞穴校验本地人类司机、在 `0x7D45E` 过滤空模型/巨兽、并补齐 `0x7D565`/`0x7D568` 座位上限，共 15 条）。

# 区域 crew —— 人机补位坐满载具剩余座位（问题 3）

分析目标：`BF1BOT_3779779_Pre-Alpha_v0.3` 的 `dinput8.dll`（Themida 解密后内存镜像 `work/bin/dinput8_unpacked.bin`，
IDA 会话 `d6c8247e`，模块基址 0x180000000，**IDA 地址 = 0x180000000 + RVA**）。

> 结论一句话：**普通载具不补位不是缺功能，而是一行硬编码的模型白名单**。
> `sub_18007C710` 里那条补位分支被 `strstr(model,"MarkV") || strstr(model,"A7V")` 锁死，
> 只有 Mark V / A7V 陆行舰能走通；整套 `vehicle_crew_plan -> vehicle_crew_request -> native crew spawn`
> 链路本身是**载具类型无关**的通用代码，改一个跳转就能给所有载具复用。

---

## 1. 触发链与入参（问题 1）

| 环节 | 函数 | 说明 |
|---|---|---|
| 规划 | `sub_18007C710` (RVA 0x7C710, 0xF01) | 唯一静态调用点在 `sub_1800F63C0` 的 0x1800F64D4；入参 a2 = bot 索引、按索引读写 104 字节规划记录，故为逐 bot 调度 |
| 执行 | `sub_1800EFDC0` (RVA 0xEFDC0, 0x3DD) | 读同一个规划记录，真正向引擎下单（native crew spawn / deploy request） |
| 落地确认 | `sub_180085050` (RVA 0x85050, 0xD36) | `vehicle_crew_release / delivery / occupancy_confirmed`，带 float 距离参数 |

调用点实参（`0x1800F64C2..0x1800F64D4`）：

```
mov  rcx, r13                 ; a1 = bot 上下文 / 载具 AI context
mov  edx, esi                 ; a2 = bot 索引 (uint)  <- 也是规划记录的下标
mov  r8,  rdi                 ; a3 = 兵种/出生类列表对象 (其 +0x28 处取 kit 名数组)
mov  r9d, esi
shr  r9d, 1
and  r9d, 3                   ; a4 = (bot索引>>1)&3
call sub_18007C710
```

规划记录 = 定长 **104 (0x68) 字节**，数组基址 `0x180A0CB80 + 104*botIndex`（下文记作 `P`）：

| 偏移 | 含义 |
|---|---|
| +0x00 | qword 部署用载具实体 |
| +0x08 | qword **补位(crew)用载具实体** |
| +0x10 | dword 本方队伍（= `MEMORY[0x180CB0908]`） |
| +0x14 | dword 规划队伍 |
| +0x18 | dword kit 索引（这里始终是 Tanker kit） |
| +0x1C | dword 状态：0=空 1=deploy 已请求 2=crew 已请求 |
| +0x20 | dword **座位索引** |
| +0x28 | qword 规划时刻 tick |
| +0x30 | qword 下次可规划 tick |
| +0x38 | char[48] 模型名 / `"crew"` / `"horse"` |

`sub_18007C710` 顶层前置门槛（都不改）：
`Bots/Vehicles` 与 `Bots/VehicleDeploy` 两个配置开关必须为真；
`tick >= P+0x30`；`sub_1800A54C0`（bot 处于不可用状态）为假；
出生类列表里必须存在 `"Tanker"` 这一项（`v120 != -1`，坦克类地图恒成立）；
巨兽规划 `sub_180114480`、海军规划 `sub_180114BD0`、`sub_1800F2A70` 都返回 0。

## 2. 为什么普通载具不补位（问题 2）

补位循环位于 `0x18007D29D..0x18007D583`，遍历玩家槽位 `i = 0 .. MEMORY[0x180BADC18]`
（`0x180BB1C00 + 8*i` = 玩家对象，`0x180BB23F0 + 4*i` = 队伍）。逐槽位门槛：

| 地址 | 门槛 |
|---|---|
| 0x18007D2CD | `i != self` |
| 0x18007D2E2 | 该槽位队伍 == 本方队伍 |
| 0x18007D2F0 | `veh = player->[7480]` 非空 |
| 0x18007D305 | `veh != player->[7448]` |
| 0x18007D31C | `player->[7472] == 0` |
| 0x18007D322 | `sub_1800E2E50(veh, 0x3E31630)` = 游戏模块 RTTI 区间 is-a 判定（"这东西确实是载具"） |
| 0x18007D344 | `veh->flags(+0x18) & 0x800000`（载具已激活/已登场） |
| 0x18007D360 | 32 项环形冷却表 `0x180A26DD0` 无该 (veh, 队伍) 的未过期条目 |
| 0x18007D39F..0x18007D40A | 5 项 **AI 司机驾驶状态**校验（见第 3 节） |
| **0x18007D488** | **`strstr(model,"MarkV") || strstr(model,"A7V")` <- 硬编码白名单** |
| 0x18007D4D8 | 座位数 `= (seatEnd-seatBegin)/8`，上限被写死 `min(count,3)`，从 1 号座位开始扫 |
| 0x18007D50A | 该座位 `seat->[0xA8]`（占用者）为 nullptr 才算空 |
| 0x18007D540 | 别的 bot 没在规划同一个 (veh, seat) |

### 2.1 主因：模型白名单

```
18007d422 | lea  rcx, [rdi+30h]          ; veh->asset
18007d426 | call sub_1800413E0
18007d42b | lea  rcx, [rax+1D8h]         ; asset->modelName (char*)
18007d432 | call sub_1800413E0
18007d437 | mov  r14, rax
18007d441 | (拷贝最多 0xBF 字节到栈缓冲)
18007d465 | lea  rcx, [rsp+var_140]
18007d46a | call sub_18019C068           ; strstr-ish(buf, "MarkV")
18007d46f | test rax, rax
18007d472 | jnz  loc_18007D48E           ; 命中 MarkV -> 进补位扫描
18007d474 | lea  rdx, aA7v_0             ; "A7V"
18007d480 | call sub_18019C068
18007d485 | test rax, rax
18007d488 | jz   loc_18007D576           ; <=== 两个都不命中就整辆跳过
18007d48e | loc_18007D48E:  (座位扫描 + 写规划 + vehicle_crew_plan 日志)
```

`MarkV` / `A7V` 是 BF1 里仅有的两种"陆行舰 / Landship"重型坦克模型名。基线里 30 分钟 10 次
`vehicle_crew_plan` 且全是 landship，与这段代码完全吻合。

### 2.2 次因

* **座位上限 3**：`if (seatCount > 3) cap = 3`，扫描从座位 1 起 -> 最多只补 2 个人。
  运输卡车(5 座)、装甲车、轰炸机、鱼雷艇等即使命中白名单也补不满。
* **`n0xE >= 14` 节流**：`sub_1800E2A90(队伍, bot)` 统计"本队已有载具安排的人数"，
  `>= 14` 时 `sub_18007C710` 在该 bot 上**整段提前返回**（连 deploy 都不做）。90 人机的对局里很容易触顶。
  （本条列为可选补丁，未放进 crew.json。）

### 2.3 明确否定项

* **不是**"只处理 AI 自己部署(vehicle_deploy_plan)的载具"：补位取的是 `0x180BB1C00` 玩家数组里
  **任意同队槽位**当前所在的载具，与 deploy 规划无关；deploy 分支在它的前面，只是**顺序**关系。
* **不存在**"要求车辆空车 / 无人驾驶"的条件。
* **不存在**距离门槛：补位是 native 召唤流程（见第 4 节），不走路、不比距离。

## 3. 玩家当司机 vs bot 当司机（问题 3）

**代码层没有任何"排除 human"的判断**——循环对所有玩家槽位一视同仁（只查队伍）。
真正的差别在第 2 节表里那 5 项 **AI 驾驶状态**校验（状态结构 = `0x180522D10 + 0xF30*i`，
与 `sub_1800922E0` 里 `[rsi+0xC97] / [rsi+0xD80]` 是同一个结构）：

```
18007d38e | imul rcx, r15, 0F30h
18007d395 | lea  rax, cs:180522D10h
18007d39c | add  rcx, rax
18007d39f | cmp  [rcx], rdi        ; AI 认为"我这个槽位在 veh 里"
18007d3a2 | jnz  loc_18007D57D     ;   <== 玩家槽位通常在此失败
18007d3a8 | cmp  [rcx+8], edx      ; AI 队伍一致
18007d3ab | jnz  loc_18007D57D
18007d3b1 | cmp  byte [rcx+0D4Ch], 0 ; "驾驶中"标志
18007d3b8 | jz   loc_18007D57D
18007d3be | mov  rdx, [rcx+0D80h]  ; 最近一次路线推进 tick
18007d3c8 | jz   loc_18007D57D     ;   为 0 -> 失败
18007d3d8 | cmp  rax, 1C2h         ; 7.5s 内要有推进
18007d3e7 | jz   loc_18007D57D
18007d3f4 | jb   loc_18007D57D
18007d40a | jz   loc_18007D57D
```

`0xD4C / 0xD80 / 0xC54 / 0xC97` 全是**驾驶 AI 的运行时字段**，只有 AI 司机才会被
`sub_1800922E0`（AutoBoard / 驾驶 AI）持续刷新。玩家开车时这些字段没人写 -> 整辆载具被跳过。
所以：**只打前 3 条补丁，AI 队友开的普通载具会被补满；玩家自己开的载具大概率仍然不补**。
第 4 条补丁就是为这个准备的。

## 4. 可复用的 boarding 流程（问题 4）

链路其实很短，而且**是"召唤 / 瞬移进座"，不是"走到车边"**：

```
sub_18007C710  选空座位 -> 写 P+0x08=veh, P+0x20=seat, P+0x1C=0, P+0x28=tick
               log "vehicle_crew_plan index=%u entity=%p seat=%u"
sub_1800EFDC0  校验 P+0x10==本方队伍、is-a(veh)、座位仍在界内、
               seat->[0xA8]==nullptr、tick - P+0x28 <= 0x708(30s)
               -> (gameBase+0x158D2F0)(&soldier->vehicle, veh)   // native crew spawn
               log "vehicle_crew_request index=%u entity=%p seat=%u result=%u"
               成功: P+0x1C=2; 每 bot 重试冷却 0x180EBDC30[i] = tick + 90 (1.5s)
sub_180085050  落地确认 / 释放（vehicle_crew_release / delivery / occupancy_confirmed）
```

* 全程**没有距离判断**，所以"放宽距离"对本功能无意义；距离只出现在另一条
  **AutoBoard / transport** 路径（`sub_1800922E0`、`sub_18006C400`、`coastal_transport_board ... distance=%.3f`）。
* 补位冷却表是 32 项环形 `0x180A26DD0`（每项 24 字节 = {entity, team, expiry}，写索引在 `0x180A270D0`）。
  只有 AutoBoard / transport 路径会写它：`transport_delivered` 用 45，`driver_no_route_progress` 用 **90**
  （`expiry = tick + 30 * seconds`）。补位规划循环会读它 —— 一旦某载具被判"AI 司机没在推进"，它会被
  **90** 挡在规定时间外，普通载具连补位都不再尝试。这就是任务里说的 90s boarding cooldown。

---

## 5. 补丁详解

所有补丁都是**等长、指令级**（只改 opcode / 立即数 / 相对位移），不含任何随模块基址变化的立即数，
因此 `expect` 里不需要 `??`，也**不需要** 0x227800 / 0x71CC000 常量池（本区域没有要改的浮点常量，
5 条全是分支/立即数改动）。

### P1 · RVA 0x7D488（核心）——去掉 MarkV/A7V 白名单

```
before: 0F 84 E8 00 00 00   jz  loc_18007D576      ; 两个模型都不匹配 -> 跳过整辆载具
after : 66 0F 1F 44 00 00   6 字节 NOP            ; 直接落到 0x18007D48E 做座位扫描
```
校验：`0x18007D48E + 0xE8 = 0x18007D576`（= LABEL_162 "跳过"），改后顺序执行到 `loc_18007D48E`。
寄存器状态（`rdi`=veh、`r12d`=self、`r13d`=队伍）不受影响；被跳过的只有 0x18007D474..0x18007D488
那次 A7V 的 `strstr`（无副作用，仍会执行）。

### P2 · RVA 0x7D4DC + 0x7D4E1 ——座位上限 3 -> 8

```
before: 48 C1 EE 03 | B9 03 00 00 00 | 83 FE 03 | 8B C6 | BB 01 00 00 00 | 0F 47 C1 | 3B C3 | 0F 86 ..
        shr rsi,3    mov ecx,3         cmp esi,3   mov eax,esi  mov ebx,1      cmova eax,ecx
after :               B9 08 00 00 00               83 FE 08
                      mov ecx,8                    cmp esi,8
```
语义仍是 `cap = min(seatCount, 8)`，扫描 `seat = 1 .. cap-1`：既不会越界（真实座位数兜底），
又能在 5~6 座载具上把座位填满。冲突检查 / 占用者检查都还在。

### P3 · RVA 0x7D3A2（玩家司机关键，风险最高）——跳过 AI 驾驶状态校验

```
before: 0F 85 D5 01 00 00   jnz loc_18007D57D
after : E9 69 00 00 00 90   jmp loc_18007D410 ; padding
```
**rel32 换算（4 字节小端）**：
```
指令 RVA     = 0x7D3A2        VA = 0x18007D3A2
jmp 指令长度  = 5             下一条指令 VA = 0x18007D3A7
目标         = 0x18007D410   (loc_18007D410: xor edx,edx / lea rcx,[rsp+..] / memset / 读模型名)
rel32 = 0x18007D410 - 0x18007D3A7 = 0x00000069  -> 小端 69 00 00 00
原始校验：0x18007D3A8 + 0x1D5 = 0x18007D57D  ✓
拼装：E9 69 00 00 00 | 90          （6 字节 == 原 6 字节，末尾 1 字节用 90 填）
```
跳到的位置 `0x18007D410` 是正常指令边界（IDA 已标注 `loc_18007D410`）。此处 `rdi`=veh、`r12d`=self、
`r13d`=队伍都仍然有效；`r14`（冷却表尾址）此后再无用处，且 0x18007D437 会重新赋值。

### P4 · RVA 0x96733 ——boarding 冷却 90 -> 20

```
before: 41 B8 5A 00 00 00   mov r8d, 5Ah        ; 90
after : 41 B8 14 00 00 00   mov r8d, 14h        ; 20
```
所在片段（`sub_1800922E0`，AutoBoard / 驾驶 AI）：
```
18009672c | lea  r9, aDriverNoRouteP       ; "driver_no_route_progress"
180096733 | mov  r8d, 5Ah                   ; seconds = 90
180096739 | lea  rcx, aVehicleBoardin      ; "vehicle_boarding_cooldown entity=%p seconds=%u reason=%s"
180096740 | call sub_1800C57E0
             ; expiry = tick + 30 * seconds   ->  2700 tick（原） / 600 tick（改后）
```
注意只改这一处（`driver_no_route_progress`）；同一函数里 `transport_delivered` 用的是
`mov r8d, 2Dh`（45，RVA 0x96653），**保持不动**。

---

## 6. 预期效果

* 补位规划从"仅 MarkV/A7V"变成"**任意同队玩家所在的载具**"：坦克、装甲车、运输卡车、飞机、船
  （只要该载具有 >= 2 个座位且有空位、载具已登场、且没有未过期的补位冷却）。
* 每个空座位只被一个 bot 认领（0x18007D540 的冲突检查仍在），不会重复塞人。
* 座位上限 3 -> 8 后，5~6 座载具能被真正坐满，而不是只补 2 个。
* `driver_no_route_progress` 冷却 90 -> 20 后，被判"卡住"的载具约 600 tick 后就能重新被补位尝试。
* **不影响**巨兽（`sub_180114480`）、海军（`sub_180114BD0`）、马匹 / 骑兵、以及载具寻路主流程
  —— 这些分支在补位循环之前，且逻辑未改。P4 只缩短一个"放弃"计时器。

预期日志变化（`reports\runtime_<pid>.log`）：
`vehicle_crew_plan` 从"30 分钟 10 次、全 landship"变成高频、且 `entity` / `seat` 覆盖各种载具型号；
随后应能看到对应的 `vehicle_crew_request ... result=0` 与 `vehicle_occupancy_confirmed`。

## 7. 风险与回退

| 补丁 | 风险 | 说明 |
|---|---|---|
| P1 | **低** | 只是让通用分支对更多模型生效；座位 / 占用 / 队伍 / 冷却检查全保留。副作用：飞机、船也会被"补位"，用的是 native crew spawn 的默认装备（Tanker kit 索引写在 P+0x18，但 crew 路径不读它，所以不会误加坦克兵装备）。 |
| P2 | **中** | 原版把上限压到 3 可能是作者实测某些座位 native spawn 不成功（如陆行舰 3 号以后的机枪位）。失败是软失败（`result != 0` 就不置状态、下轮重试），不会崩。若发现某载具座位异常，把 8 退回 3 即可。 |
| P3 | **高** | 放弃了"司机确实在推进 / 确实在开车"的 5 项校验，理论上可能给"停着不动的载具"补位，或对残留句柄出手。上游仍有 is-a(0x3E31630)、`flags & 0x800000`、队伍、载具冷却四道闸门兜底。**若要回退，单独撤掉这一条即可，其余 4 条仍有效。** |
| P4 | **低** | 只影响 AutoBoard 的"放弃这辆车"计时，90 -> 20。同一张表还被 transport_delivered(45) 共用，未改。 |

**回退方法**：每条补丁都有 `rva/expect/bytes`，把 `bytes` 换回 `expect` 原值重新写一遍即可（等长、原地）。
装载器本身也应在写入后数秒复查补丁是否被还原；按 area 整体回退 = 撤销 crew.json 里全部 5 条。

## 8. 未纳入的候选补丁（可选，需额外测试）

```
RVA 0x7CA0B: 83 F8 0E -> 83 F8 40    ; n0xE 节流 cmp eax,14 -> 64（sub_1800E2A90 计数上限）
RVA 0x7CA58: 83 FE 0E -> 83 FE 40    ; 同一阈值的第二处 cmp esi,14 -> 64
```
缓解"本队已有 14 人上了载具后，其余 bot 完全不再做载具规划"的节流。风险中等偏高：它同时放宽
`vehicle_deploy_plan`（bot 直接出生在载具里）的数量，可能造成载具抢占 / 出生点拥塞，属于另一个 area 的
行为面，因此**没有放进 crew.json**。若 baseline 显示补位仍偏少，再单独评估。

## 9. 验证方法

1. 启动离线局，玩家自己开一辆**普通**载具（先从坦克 / 装甲车试，再试运输卡车、飞机），停稳后观察
   `reports\runtime_<pid>.log`：
   - 出现 `vehicle_crew_plan ... entity=<你的车> seat=1..N`
   - 出现 `vehicle_crew_request ... result=0`
   - 出现 `vehicle_occupancy_confirmed`
2. 用 `native_vehicle_census` 的 `model=... seats=%u` 交叉确认座位数与补位数量是否一致（坐满）。
3. 回归：确认 `behemoth_crew_plan`（`sub_180114480`）与 `marine_crew_plan`（`sub_180114BD0`）仍正常；
   确认载具寻路没有异常（`driver_no_route_progress` 日志频率不异常升高）。
4. 若出现 bot 卡在某载具反复 `vehicle_crew_request result!=0`，先撤 P2；若出现 bot 往停着不动的车
   上凑，先撤 P3。
