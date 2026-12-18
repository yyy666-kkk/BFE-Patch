> 本文保留 v1 逆向分析。当前生效补丁以 [bf1bot_patches.txt](bf1bot_patches.txt) 与 [CHANGELOG.md](../docs/CHANGELOG.md) 为准（v2 起额外增加 `0x11EFED`，移除 heal 的 `-40` 评分偏置使其与 ammo 同权竞争，共 9 条）。

# support 区补丁报告（医疗包 / 弹药包主动投放）

目标：让人机像真人医疗兵/支援兵，附近队友（含玩家本人）血少或缺弹时**主动**丢 MedicBag/Bandages 与
AmmoPouch/AmmoCrate/AmmoBag，且不破坏 revive 主流程、不刷屏。

所有地址均为 **RVA**（IDA 地址 = 0x180000000 + RVA），IDA 会话 `d6c8247e`（模块 `dinput8_code.pe`）。
字节以 `work/bin/dinput8_unpacked.bin`（文件偏移 == RVA）逐字节复核。

---

## 0. 结论

| # | RVA | 改动 | 原始 | 新值 |
|---|-----|------|------|------|
| P1 | `0x11EFE0` | 医疗血量门槛（retarget 常量池槽0 = 95.0f） | health < **85** | health < **95** |
| P2 | `0x11F01E` | 支援目标搜索半径（retarget 槽1 = 15.0f） | **9 m** | **15 m** |
| P3 | `0x11EF88` | 竖直方向差上限（retarget 槽2 = 4.0f） | **2.5** | **4.0** |
| P4 | `0x11F00B` | 弹药门槛（纯立即数） | reserve <= **15** | reserve <= **40** |
| P5 | `0x11F70F` | heal/ammo 冷却（纯立即数） | **900 tick**（60Hz≈15s） | **360 tick**（≈6s） |

外加 3 个常量池写入（`0x227800/04/08`）。共 8 条等长字节补丁，全部无基址绝对立即数。

**不需要**为了"允许战斗中丢"做任何改动 —— 目标选择块（`0x11EC49`–`0x11F12F`）内没有任何战斗/待机判断，
revive 30 分钟 2305 次已证明该入口在交战中持续运行。

---

## 1. 原逻辑

### 1.1 入口与调用链（回答"支援任务在哪里发起"）

`sub_18011E3D0(ctx, botIndex, &selfPos, dt, flag5, ptr6, flag7)`，RVA `0x11E3D0`，长度 `0x1EBD`。

- **唯一直接调用点：RVA `0x1339B4`**（`E8 17 AA FE FF`，目标 `0x11E3D0`）。
  该调用位于一个巨大的"所有 bot 每帧更新"函数内，函数入口 **RVA `0x130C50`**
  （`40 53 55 57 41 57 / 48 8D AC 24 B8 F6 FF FF / 48 81 EC 48 0A 00 00`，约 15.7 KB，`0x130C50`–`0x1349F6`）。
  调用现场字节解码（供复核）：

      RVA 0x133989  mov rcx,[rbp-50h]              ; a1 = bot ctx
      RVA 0x133993  mov edx,esi                    ; a2 = botIndex
      RVA 0x133997  imul rax,rax,1F8h              ; 每 bot 0x1F8 的全局数组
      RVA 0x13399E  movsd [rbp+230h],xmm8
      RVA 0x1339A7  movzx eax,byte [rax+rsi+629FACh]
      RVA 0x1339B0  mov [rsp+20h],al               ; a5
      RVA 0x1339B4  call sub_18011E3D0
      RVA 0x1339B9  test al,al
      RVA 0x1339BB  jz    0x133A6F                 ; 返回 0 → 走普通战斗/移动分支

  → **每帧、每个 bot 调一次**；返回 1 表示本帧处于支援任务中，调用方跳过普通 AI。
  未发现"仅在非战斗/待机时调用"的上游判断（IDA 自动分析没有覆盖 `0x130C50` 这段，故此处为字节级解码 +
  日志量互证，而非完整反编译）。

- **目标选择就在 `sub_18011E3D0` 内部**，块 `0x11EC49`–`0x11F12F`。这就是"哪个函数计算队友需要治疗/弹药"的答案：
  没有任何独立的需求扫描函数，需求判定直接内联在这个循环里。

- 复活分支独立：`sub_1800F3D10`（RVA `0xF3D10`），日志 `support_begin ... kind=revive`（串 RVA `0x268140`），
  抢占日志 `support_preempted`（串 `0x268108`）。它与本次改动的 kind 2/3 分支互不影响（见 §5）。

### 1.2 目标选择（唯一一处）

bot 支援状态块基址 **`0x180D9C010`，stride `0x478`**：`r14 = 0x180D9C010 + botIndex*0x478`。

选择块逻辑（逐条对应反汇编，地址为 RVA）：

    0x11ED10  slots[2] = { 2, 5 }                     ; 候选 = bot 的两个"小工具槽"索引

    0x11ED40  for (slotCursor = &slots[0]; slotCursor != &slots[2]; ++slotCursor) {
    0x11ED40      slot = *slotCursor;
    0x11ED6D      if (!sub_1800A8F90(ctx, botIdx, slot, &eq))  continue;
                      // eq = { +0x00 gadget实体, +0x08 子对象, +0x10 slot, +0x14 kind,
                      //        +0x18 chargesA, +0x1C chargesB }
    0x11ED7A      kind = eq.kind;
    0x11ED7D      if (tick < state.cooldownEnd[kind])                            continue;  // 冷却
    0x11ED8F      if (eq.chargesA == 0 && eq.chargesB == 0)                      continue;  // 无存量
    0x11ED9F      if (kind == 1)                                                 continue;  // revive 另有分支
    0x11EDA8      if (kind == 2 || kind == 3)   goto HEAL_OR_AMMO;                          // 本次改动的路径
                      // 否则 kind 4/5/6 走 0x11EDB4 的另一段（repair/flare/tripwire 地形判定）

      HEAL_OR_AMMO (0x11EE99):
    0x11EEA9      playerCount = [playerMgr+0x10];  if (playerCount == 0 || playerCount > 0xFF) skip;
    0x11EED0      for (i = 0; i < playerCount; ++i) {
    0x11EEDC          player = deref(playerMgrArray + i*8);       if (!player) continue;
    0x11EEF4          if (player->teamId != selfTeamId)           continue;   // 队伍过滤（无小队限制）
    0x11EF08          pawn = player->[0x1D18];  为空则 sub_1800A8880 兜底
    0x11EF2E          comp = pawn->[0x210];     类型校验失败 continue
    0x11EF68          sub_1800F3220(pawn, &pos);  取目标坐标
    0x11EF80          if (abs(pos.y - selfPos.y) > 2.5)           continue;   // P3 竖直过滤
    0x11EF99          health = sub_180040E50(comp+0x20);                      // 目标血量（0..100）
    0x11EFC4          dist   = sub_1801D10A0(pos.x-self.x, pos.z-self.z);     // 水平距离 hypot
    0x11EFCF          reserve= sub_1800A86B0(pawn);                           // 目标备弹
    0x11EFD4          if (kind == 2 /*heal*/) {
    0x11EFE0              thr = 85.0f;                                        // P1
    0x11EFDA              ok = health > 0 && health < thr;   score = -40.0f;
                      } else /*kind 3 ammo，同时也包含 kind 5 flare*/ {
    0x11F00B              ok = health > 0 && (unsigned)reserve <= 15;          // P4
    0x11F014              score = 0.0f;
                      }
    0x11F01C          if (!ok) continue;
    0x11F026          if (dist > 9.0f) continue;                               // P2
    0x11F02B          score += dist;                                           // 越近越优先
    0x11F02F          if (score < best) { best = score; 记住 target/health/reserve/kind; }
    0x11F0C8      }
    0x11F130  }
    0x11F13F  if (best.kind == 0) return 0;      // 无目标 → 本帧不做支援
    0x11F14D  state.kind = kind; state.target = ...; 写 support_begin 日志(0x268450)

要点：

- **玩家本人不会被排除**：循环只过滤 `player == null` 和 `teamId != 自身`，没有"玩家 slot 跳过"。
  同队玩家血量低于门槛、在半径内，就会被选为目标。
- 没有"存活人数/敌情/交火"判断，也没有 squad 限制，只有队伍。
- heal 的 score 被加了 **-40**，所以只要同一帧存在可治疗目标，**heal 永远压过 ammo**（ammo 的 score 是 0 + dist）。
  这是 ammo 长期偏低的第二个原因。
- 每个 bot 有 16 个装备槽（`0x180EB5540 + botIdx*128 + slot*8`），代码只探测 **槽 2 与槽 5**。
  槽里是 Syringe→1 / Bandages,MedicBag→2 / AmmoCrate,AmmoBag,AmmoPouch→3 / FlareGun→5 / TripWire→6
  （`sub_1800A8F90`，RVA `0xA8F90`；名字表 `sub_1800A92E0`，RVA `0xA92E0`）。

### 1.3 阈值常量（都是 .rdata 共享常量，本次一律不原地改）

| 值 | 出现处指令 RVA | 原用途 |
|----|----------------|--------|
| 85.0f @ RVA 0x2735D0 | 0x11EFE0 | heal 血量门槛 |
| 9.0f  @ RVA 0x273528 | 0x11F01E | 支援目标搜索半径 |
| 2.5f  @ RVA 0x2734DC | 0x11EF88 | 竖直方向差上限 |
| 立即数 0x0F | 0x11F00B | 目标备弹上限 |
| 立即数 0x384 | 0x11F70F | heal/ammo 冷却 tick |

基线日志完全印证：heal 触发时目标血量 0.5–84.9（<85），ammo 触发时备弹 0–15（<=15）。

### 1.4 冷却 / 节流（回答"冷却机制"）

1. **每 kind 的绝对 tick 截止表**：`state + 0x68 + kind*8`（heal→+0x78，ammo→+0x80，flare→+0x90，
   tripwire→+0x98，repair→+0x88，revive→+0x70）。
   - 检查：`0x11ED7D  mov rcx,[r14+rbx*8+68h]` / `0x11ED82  cmp tick,rcx` / `jb → 跳过`
   - 写入：`0x11F72C  mov [r14+rax*8+68h], rcx`，其中 `rcx = tick + N`，N 按 kind 取：
     - revive：成功 12 tick / 失败 6 tick（`0x11F6E1`..`0x11F6EB`）
     - repair：0xB4 = 180 tick ≈3s（`0x11F714` + `cmovz`）
     - **flare：0x4B0 = 1200 tick ≈20s（`0x11F6F9`）**
     - **tripwire：0x708 = 1800 tick ≈30s（`0x11F705`）**
     - **默认（heal / ammo）：0x384 = 900 tick ≈15s（`0x11F70F`）** ← P5 改这里
2. **任务预算（超时）**：`0x11F595  mov eax,1E0h`（480 tick ≈8s；revive 用 0x168 ≈6s），
   `elapsed = tick - state[+0x30]`，超时 → 收尾（reason=task_timeout）并照常进冷却。
3. **逼近停滞判定**：每帧 `sub_180073EC0(...) → shr rax,8 → test al`，没取得"身体推进"就把任务置完成并
   记 `support_approach_stalled`（串 `0x268400`，日志点 `0x11E845`）。**这是天然的防原地循环守卫**。
4. **相位机 `state[+0x20]`**：0(未开始) → 1(装备/蓄力 charge_ticks) → 2(结算) → 3(收尾) / 4(空闲)。
   - `charge_ticks`：非 revive 固定 0x1E=30 tick（`0x180120153  mov ebx,1Eh`）；revive 按距离/速度算（`0x120116`），
     失败兜底 0x4B=75 tick（`0x120122`）。
   - 相位 2 超时 = `charge_ticks + 0x2D`（45 tick，`0x1201F9`）。
   - 完成后 `0x11F74A` 调 `sub_1800A8DC0(botIdx, 0, state)` 顺带做一次 **bot 级派发限流**：
     `state[+0x40] = tick + 24`（revive）/ `tick + 6`（其它）。
5. **观测旗标**：`state[+0xC8]` = 本 bot 物件存量减少（真丢出去了）；`state[+0xC9]` = 收件人血量涨 >1 或备弹涨
   （`0x11F43E / 0x11F463`）；`state[+0xCA]` = radio_supply 模式。`state[+0x400/0x401]` 每帧清零（`0x11E7D0`）。

---

## 2. 四个问题的答案

**Q1 支援任务在哪发起、哪个分支选 target、谁算"需要治疗/弹药"？**
每帧每 bot 由 RVA `0x1339B4`（函数入口 `0x130C50` 的"全体 bot 更新"）调用 `sub_18011E3D0`。
目标选择**内联在同一函数**的 `0x11EC49`–`0x11F12F`：外层遍历装备槽 `{2,5}`（`0x11ED1B` 处 `C7 45 D8 02 00 00 00`
/ `0x11ED22` 处 `C7 45 DC 05 00 00 00`），内层遍历全服玩家（`[playerMgr+0x10]` 计数、`[playerMgr+0x2C0]`
指针数组，stride 8）。
"需要治疗" = `sub_180040E50(pawn->[0x210] + 0x20) < 85`；
"需要弹药" = `sub_1800A86B0(pawn) <= 15`（该函数取目标弹药子对象 +548，解析失败返回 `0xFFFFFFFF`，安全跳过）。
**没有独立的需求扫描函数。**

**Q2 触发阈值？**
血量 < 85（目标 0..100 标度）；备弹 <= 15；水平距离 <= 9 m；竖直差 <= 2.5 m；
必须**同队**（`player->teamId == selfTeamId`，无小队限制）；目标必须存活（health > 0）且能取到 pawn；
bot 自身槽 2 或槽 5 必须装着对应支援装备且 chargesA/B 至少一个非 0；该 kind 冷却已过。
**不排除玩家 slot**（只比 teamId）。

**Q3 冷却/节流？**
见 §1.4。主因是 `state+0x68+kind*8` 的绝对 tick 截止表，heal/ammo 默认 **900 tick ≈15 s**；
再加最坏 8 s 任务预算，单 bot 单 kind 周期最长可达约 23 s。另有逼近停滞中止、相位机、bot 级 6/24 tick 派发限流。

**Q4 为什么 ammo 只有 16 次？**
1. **备弹门槛极苛刻**：reserve <= 15 近似"打空"，是罕见的瞬时状态；对比血量 < 85 在拉锯战中很常见
   （heal 159 vs ammo 16 的 10 倍差基本由这一条解释）。
2. **heal 在打分上永远赢**：heal score = -40 + dist，ammo score = 0 + dist，同一帧两者都合格时 ammo 必被淘汰。
3. **结构性供给不足**：只有槽 2/5 里是 AmmoPouch/AmmoCrate/AmmoBag 的支援兵才走 kind 3；不是所有 bot 都有弹药装备。
4. **同样是 9 m 半径 + 15 s 冷却**，且 ammo 执行前还要"逼近到 3.0 m"（`0x11F900  movaps xmm0,xmm12`，xmm12=3.0）。
   不存在"队友主动 request"的路径 —— 判定完全是本地轮询。

---

## 3. 补丁清单（逐条前后对照 + disp32 换算）

常量池：**RVA `0x227800` / `0x227804` / `0x227808`**（每槽 4 字节 float）。
该区间位于 `.text`（VA `0x1000`，VirtualSize `0x22625C`，真实代码到 RVA `0x22725C` 结束）之后的
**页内零填充**（`.rdata` 从 RVA `0x228000` 开始），镜像 dump 里逐字节为 00，被 loader 映射且零填充，可写可读。
（原建议的 `0x71CC000` 已弃用：本 PE `SizeOfImage = 0x305000`，`0x71CC000` 根本不在模块镜像内。）

通用换算：`disp32 = 目标RVA - (指令RVA + 指令长度)`，4 字节小端；改后自检 `指令RVA + 指令长度 + disp32 == 目标RVA`。
RIP 相对寻址与模块基址无关，ASLR 安全，故 `expect` 里不需要 `??`。

### P1 — 医疗血量门槛 85.0 → 95.0

    RVA 0x11EFE0  原: F3 0F 10 05 E8 45 15 00   movss xmm0, cs:dword_1802735D0   ; = 85.0f (0x42AA0000)
                  新: F3 0F 10 05 18 88 10 00   movss xmm0, [rip+0x108818]       ; = 池 0x227800
    自检: 0x11EFE0 + 8 = 0x11EFE8 ; 0x11EFE8 + 0x00108818 = 0x227800      OK
    disp 计算: 0x227800 - 0x11EFE8 = 0x108818  -> 18 88 10 00
    池写入: 0x227800 : 00 00 00 00 -> 00 00 BE 42   (95.0f = 0x42BE0000)

上下文（不变）：

    0x11EFDA  comiss xmm6, xmm11      ; health vs 0，必须 > 0
    0x11EFDE  jbe  -> 不合格
    0x11EFE0  movss xmm0, thr         ; <-- 改这里
    0x11EFE8  comiss xmm0, xmm6       ; thr vs health
    0x11EFEB  jbe  -> 不合格           ; 合格条件 = thr > health，即 health < thr

### P2 — 支援目标搜索半径 9.0 → 15.0

    RVA 0x11F01E  原: F3 0F 10 0D 02 45 15 00   movss xmm1, cs:dword_180273528   ; = 9.0f (0x41100000)
                  新: F3 0F 10 0D DE 87 10 00   movss xmm1, [rip+0x1087DE]       ; = 池 0x227804
    自检: 0x11F01E + 8 = 0x11F026 ; 0x11F026 + 0x001087DE = 0x227804      OK
    disp 计算: 0x227804 - 0x11F026 = 0x1087DE  -> DE 87 10 00
    池写入: 0x227804 : 00 00 00 00 -> 00 00 70 41   (15.0f = 0x41700000)

上下文（不变）：

    0x11F01E  movss xmm1, dmax        ; <-- 改这里
    0x11F026  comiss xmm1, xmm7       ; dmax vs dist
    0x11F029  jb   -> 跳过             ; 合格条件 = dist <= dmax

### P3 — 竖直方向差上限 2.5 → 4.0

    RVA 0x11EF88  原: 0F 2F 05 4D 45 15 00   comiss xmm0, cs:dword_1802734DC   ; = 2.5f (0x40200000)
                  新: 0F 2F 05 79 88 10 00   comiss xmm0, [rip+0x108879]       ; = 池 0x227808
    自检: 0x11EF88 + 7 = 0x11EF8F ; 0x11EF8F + 0x00108879 = 0x227808      OK
    disp 计算: 0x227808 - 0x11EF8F = 0x108879  -> 79 88 10 00
    池写入: 0x227808 : 00 00 00 00 -> 00 00 80 40   (4.0f = 0x40800000)

上下文（不变）：

    0x11EF75  movss xmm8,[rsp+..+4]   ; 目标 y
    0x11EF80  subss xmm0, xmm15       ; y - self.y
    0x11EF85  andps xmm0, xmm6        ; 取绝对值
    0x11EF88  comiss xmm0, dmaxY      ; <-- 改这里
    0x11EF8F  ja  -> 跳过              ; 合格条件 = |dy| <= dmaxY

说明：`sub_1801D10A0` 是 `hypot(a,b)`，水平距离只用 (x,z) 两轴，故第 1 分量是竖直轴，P3 放宽的正是"上下层"过滤。

### P4 — 弹药门槛 15 → 40

    RVA 0x11F00B  原: 83 F8 0F   cmp eax, 0Fh
                  新: 83 F8 28   cmp eax, 28h        ; 目标备弹 <= 40 才补弹

上下文（不变）：

    0x11F005  comiss xmm6, xmm11   ; health vs 0
    0x11F009  jbe  -> 不合格
    0x11F00B  cmp eax, 0Fh         ; <-- 改这里（eax = sub_1800A86B0(target)）
    0x11F00E  ja   -> 不合格        ; 合格条件 = reserve <= thr（无符号比较）
    0x11F014  ...

无符号比较天然安全：`sub_1800A86B0` 解析失败返回 `0xFFFFFFFF`，仍然 > 0x28，于是跳过。

### P5 — heal/ammo 冷却 900 → 360 tick

    RVA 0x11F70F  原: B9 84 03 00 00   mov ecx, 384h    ; 900 tick ≈ 15 s @60Hz
                  新: B9 68 01 00 00   mov ecx, 168h    ; 360 tick ≈  6 s @60Hz（30Hz 下 12 s）

上下文（不变）：

    0x11F6F0  mov eax,[r14+18h]           ; kind
    0x11F6F4  cmp eax,5 ; jnz 0x11F700     -> flare 走 0x4B0（20s），不受影响
    0x11F700  cmp eax,6 ; jnz 0x11F70C     -> tripwire 走 0x708（30s），不受影响
    0x11F70C  cmp eax,4
    0x11F70F  mov ecx,384h                ; <-- 改这里（默认分支：heal / ammo）
    0x11F714  mov edx,0B4h                ; repair 用这个（3s），不受影响
    0x11F719  cmovz ecx,edx
    0x11F71C  ...
    0x11F723  add rcx, tick
    0x11F72C  mov [r14+rax*8+68h], rcx    ; 写冷却截止
    0x11F742  mov dword ptr [r14+20h], 4  ; 相位回空闲

**只有 kind 2 / 3 受影响**，revive / repair / flare / tripwire 的冷却数值全部原样保留。

---

## 4. 预期效果

- heal：门槛 85→95 且半径 9→15 m（覆盖面积 x2.78）、冷却 15→6 s（x2.5），触发机会数量级上升。
  保守估计 **6–12x**（目标 5–10x）。
- ammo：门槛 15→40 是最主要杠杆（"接近打空"→"弹药偏低"），叠加同半径/同冷却收益，
  预计 **8–20x**；绝对次数仍受"只有支援兵才带弹药装备"的结构上限约束。
- 玩家本人：只要同队且在 15 m 内血量 <95 或备弹 <=40，就会被同一个选择循环选中，无需额外补丁。
- revive：完全不受影响（`0x11ED9F  cmp kind,1 → continue` 先于本次所有改动点，且 revive 的血量/距离/冷却
  都在 `sub_1800F3D10` 与 kind==1 专用分支里）。
- flare 会顺带变多：kind 5 与 kind 3 共用 `0x11F005` 那条"备弹 <= thr"分支，门槛 15→40 对它同样生效。
  flare 自身冷却 20 s（0x4B0 未改）会封顶，属于可接受副作用（见 §6）。

## 5. 为什么不会刷屏 / 原地循环丢包

改动只放宽了"什么时候值得做"，没有动任何**节流**；下列守卫全部保留，且是叠层的：

1. **每 kind 冷却表**（`state+0x68+kind*8`）仍然生效，只是把 heal/ammo 从 15 s 缩到 6 s；
   同一 bot 对同一 kind 的最短间隔仍是硬性的。
2. **gear 存量门**（`0x11ED8F`：chargesA==0 且 chargesB==0 → 跳过）：物件真的用光了就不会再做。
3. **单任务串行**：一个 bot 同时只跑一个支援任务（单一相位机 `state+0x20`），任务期间返回 1、跳过普通 AI，
   不可能并发丢两个包。
4. **8 s 任务预算**（`0x11F595` 未改）：目标跑远/走不到就 task_timeout 收尾，不会无限追。
5. **逼近停滞判定**（`0x11E798` → `0x11E83D`，support_approach_stalled）**未改**：
   卡住不动会在 1–2 帧内中止任务，这正是"原地循环丢包"的解药。
6. **丢出后校验**：`state+0xC8` 只在物件存量减少时置 1（`0x11F234`），`state+0xC9` 只在收件人血量涨 >1
   或备弹变大时置 1（`0x11F43E / 0x11F463`），结果记进 `support_result ... discharged= observed_recipient_change=`，
   可据此在日志里核对是否真的生效。
7. **bot 级派发限流**（`sub_1800A8DC0` 里 `state+0x40 = tick + 6`）未改。

因此最坏情况下单个 bot 每 6 s 一次，且必须"有合格队友 + 物件有存量 + 能走到 + 没停滞"，不会刷屏。
若实机仍觉偏多，把 P5 的 `0x168` 改回 `0x1E0`(8s) 即可；若要更激进可用 `0x12C`(5s)。

## 6. 风险与回退

| 风险 | 说明 | 缓解 / 回退 |
|------|------|-------------|
| flare 顺带变多 | kind 5 走同一条 reserve <= thr 分支 | 保持 flare 冷却 20 s 不变；如不可接受，把 P4 阈值降到 0x0A(10) 或直接撤 P4 |
| 高地形"远距离投放" | **原有瑕疵**：非 revive 路径上 heal 的"逼近判定阈值"取自 xmm15，而 `movss xmm15,2.0f` 只在 revive 分支 `0x11F798` 执行；非 revive 时 xmm15 = `0x11ECFD` 装入的自身坐标第 1 分量（= 高度）。地面高度 > 半径时判定恒真，bot 会先用远距离判定进入投放。半径 9→15 会放大这一现象 | 本次不改（改成常量需要变更指令长度，违反等长约束）。短期可把 P2 保守到 12 m |
| 任务失败率上升 | 半径变大后更多目标需要走 12 m，可能撞上限时 8 s | 失败只影响一次冷却，不影响正确性；如实机失败率高，可另加 `0x11F595  mov eax,1E0h -> 2D0h`(12 s)（未纳入本次） |
| 弹药门槛偏严/偏松 | 40 是经验值，BF1 各兵种备弹基数 40–200，40 对支援兵约 25%、对侦察约 100% | 可调：0x28(40) / 0x30(48) / 0x18(24)，只改 P4 第三个字节 |
| 共享常量被污染 | **已规避**：85.0 / 9.0 / 2.5 被几十个函数共用，本次一律不写 .rdata，只把单条指令的 RIP 相对 disp32 重定向到自建池 | 回退时把 8 条补丁的 expect/bytes 互换即 100% 还原（池写回 0 也不影响，代码已不指向它） |
| 常量池被覆盖 | 0x227800 位于 .text 尾部零填充页 | loader 已在数秒内复查补丁；若被改写，用同一 expect 可重写 |

**回退方法**：按 `support.json` 的 expect/bytes 反向写回（8 条全等长、无位移、无基址依赖），
即先还原 5 条指令、再把 3 个池槽写回 `00 00 00 00`。顺序无关，因为池槽还原后代码已不再引用。

## 7. 验证方法

1. 反汇编复核：`0x11EFE0 / 0x11F01E / 0x11EF88` 三条 movss/comiss 的 disp32 应解析到 `0x227800/04/08`，
   且读到的 float 应为 95.0 / 15.0 / 4.0。
2. 运行 30 分钟 90 bot，与基线（`reports/runtime_22636.log`）对比：
   `support_begin ... kind=heal` 159 → 期望 900–1900；`kind=ammo` 16 → 期望 130–320。
3. 抽取 support_begin 行的 before_health / before_reserve 分布：heal 应出现 85–94.99 的新区间
   （原基线完全没有）；ammo 应出现 16–40 的新区间。
4. 检查 support_result：discharged=1 / observed_recipient_change=1 占比不应显著下降（否则说明半径放大后
   "投不到"的问题变严重，需回退 P2）。
5. 检查 support_approach_stalled 条数不应暴涨（暴涨 = 半径太大导致大量走不到）。
6. 玩家侧观感：站在同队 bot 附近故意掉血到 90 左右 / 打空弹匣到 40 发以内，应在约 6 s 量级看到有人过来丢包。

## 8. 未做 / 已知遗留

- 未改 revive（`sub_1800F3D10`）：本次所有改动点都在 kind 2/3 路径，与 revive 无交集。
- 未改"候选装备槽 {2,5}"：这是栈上每次调用现初始化的两个 dword（`0x11ED1B / 0x11ED22`），
  循环上界固定为 `&var_A40`，无法在不改指令长度的前提下扩成 3 个槽。
- 未改 heal 的"逼近距离"瑕疵（见 §6 第 2 行）：需要变更指令长度。
- IDA 自动分析未覆盖 RVA `0x130C50`–`0x1349F6` 的"全体 bot 更新"函数（`define_func` 在该区段失败），
  故 §1.1 的调用现场是字节级手工解码 + 日志量互证；这不影响补丁本身（补丁全部落在已分析、已逐字节复核的
  `sub_18011E3D0` 内）。
