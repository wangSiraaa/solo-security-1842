# 博物馆珍品借出与值班中断核验教具

本目录在原“共享光路离线教具”的 **CRC32 分片重组 + SHA256 清单核对** 之上，新增一套完全离线、仅用 Python3 标准库的博物馆凭证/钥匙组/交接台账模拟。它把题目中的自然语言规则变成可执行的来源去重、单组故障覆盖、双路线核证和实际移交记录。

运行：

```bash
python3 tests/test_museum_custody.py
python3 src/museum_demo.py
# 或一键复跑新旧两套教具
./run_all.sh
```

主要产物：

- `outputs/museum/museum_custody_report.json`：53 条自动断言、六场景决策、两路线证书、实际交接、断线复查、政策版本记录。
- `outputs/museum/payload_manifest.json` 与 `outputs/museum/payloads/*.bin`：26 份纸件签名信封的分片传输对象与摘要。

## 直接结论

**三张到件凭证本身不够。** 到件回执只证明传输到件，不证明三张纸件来自三个独立来源，也不证明它们在某个共用钥匙组/值班人中断后仍可用。

只有同时满足以下条件，保管处才能签出可兑现交接单：

1. 纸件经既有分片重组完整收齐，CRC32 与 SHA256 核对通过；
2. 每份证据纸件由登记的原签发人签署，角色签名校验通过；
3. 站点完整收验后才登记 `VC-...` 验成凭据，并签出站点联单；
4. 获准副页登记根原件的本台验成凭据编号和保管员已点交物件；
5. 同一原件的转抄页/派生副页按 `source_id` 合并，只算一个来源；
6. 对每个当前激活的“共用钥匙安排组”分别做一次单组中断反事实；
7. 每种客户指定物件在每次中断后至少保留一份 **授权、可追溯、物理可取** 的见证；
8. 政策按交接单签发时的版本快照适用；离岗人类别新限制不得回溯旧单。

## 题目场景 → 可执行用例

| 题目场景 | 代码场景 | 自动结果 |
| --- | --- | --- |
| 三张回执可能只是同一原件的原本、转抄页、副页 | `CASE-RECEIPTS-3` | 3 张回执，来源去重后仅 `SRC-JIA-E` 1 项；乙缺件；`G-EAST` 中断后甲也失证 → `BLOCK` |
| 甲乙两样由东西馆分别签自身原本，实收、未借原件、东西不合班 | `CASE-SPLIT` | 4 个独立来源；停 `G-EAST` 西馆两件仍在，停 `G-WEST` 东馆两件仍在 → `ISSUE` |
| 乙的西馆原凭证未送齐，只收到引用东馆依据的副件 | `CASE-MISSING-W-YI` | `ORIG-W-YI` 分片未齐；`SUB-YI-E-ONLY` 追溯 `SRC-YI-E`；停东馆后乙无授权见证 → `BLOCK` |
| 原四张独立件，但两馆临时都交同一人 | `CASE-MERGED-PERSON` | 纸件来源仍为 4 个，但四箱均并入 `G-MERGED-TEMP`；停该组后甲乙全失 → `BLOCK` |
| 三个值班组，失去一组后只剩低权限凭件 | `CASE-3G-LOW` | `G1-MAIN` 中断后只剩 `LOW-JIA-G2`、`LOW-YI-G3`；低权限件可查但不能作珍品授权见证 → `BLOCK` |
| 三个值班组的高权限冗余配置（对照） | `CASE-3G-REDUNDANT` | 每组中断后甲乙仍各有高权限来源 → `ISSUE`，并实际移交 |
| 同一批甲乙换两份故障组配置 | `BATCH-SET-01`：`CFG-SPLIT-v1` vs `CFG-MERGED-v2` | 分立配置可办；同人并馆配置暂停；路线 A 旧副页被判 stale，发布 v2 后仍正确阻断 |
| 核件席断线期间复查早先已交物件 | `route_b_outage_and_offline_review` | 旧单 `HO-OUTAGE-OLD-001` 已实际移交，断网后本地复查成功；新询单 `INQ-OUTAGE-NEW-002` 为 `waiting_network` |
| 新政策限制已离岗人负责类别，不能挪用旧单 | `policy_versioning` | 旧单 `HO-POLICY-OLD-V1` 锁定 `POL-MUSEUM-V1` 并已兑现；`POL-MUSEUM-V2` 阻止乙类新单 |
| 离线验件席只收本站获准递出的持件证明 | `audit_offline_possession_receipts` | 本站联单全部 admitted；陌生站联单与篡改联单被拒绝 |

## 两条核证路线

### 路线 A：提前编制轻量副页

实现：`museum_engine.py: compile_subpage_set / run_route_a`。

- 从已验成的见证原本抽取 `subpage_id`、`source_id`、根指纹、出处站、原签发人、凭据箱、必须在岗的组/人员、允许字段和验成凭据号。
- 同一来源可对多个中断组反复做本地局部核查，不需要连接核件席。
- 副页集合带 `revision` 与根指纹；换班导致钥匙/人员依存关系变化时，旧版会返回 `SUBPAGE_REVISION_OR_SOURCE_FINGERPRINT_STALE`。
- 演示中先把 `CFG-SPLIT-v1` 副页用于 `CFG-MERGED-v2`，系统识别改版失效；发布 `v2-merged` 后得到正确的 `BLOCK`。

### 路线 B：保留原凭联，向专门核件席实时询证

实现：`museum_engine.py: LiveInquiryDesk`。

- 保管处提交 `INQ-...`，核件席读取原凭联与 `SHIFT-SHEET-...` 当班验全凭单。
- 核件席为本次批次、物件和现场班组签 `CLEAR-...`，内容是每个当前安排组单独中断后的逐项覆盖结果，并附 HMAC 教学签名。
- 证书只回传组级安全结论和使用证据 ID，不向保管台展开全部钥匙箱关系图。
- 模拟 `network_up=False` 时，未提前备好的新询单进入 `waiting_network`，不能签发新交接单；已存在的旧单和证据台账仍可离线复查。恢复链路后重连询单可签发。

两条路线在全部六场景上的 `can_issue` 与权威覆盖引擎一致；两个可办场景均由 A、B 各走了一次完整保管交接。

## 实际移交与证据查询

`CustodyLedger` 维护物件状态：

```text
in_custody -> reserved -> handed_over
```

`issue_order` 先验证核证结果和政策快照，再选择每件的主见证及全部冗余核查证据，写入 `evidence_usage`。`execute_transfer` 生成保管处点交确认和分馆接收确认，双方各有教学签名；报告中的 `transfer.items` 记录物件名称、精确标记和状态变化。

`query_case` 对每个物件返回：

- 证据从哪个站/哪个根来源来；
- 谁在哪个台、用哪个 `VC-...` 凭据核齐；
- 对应哪样物品和精确标记；
- 认可的原本与副页清单；
- 同源转抄合并后的独立来源；
- 未收齐或缺件文档及具体传输结果。

## 代码结构

```text
src/museum_pkg/museum_common.py      模型、教学签名、分片传输桥接
src/museum_pkg/museum_scenarios.py   六场景、纸件/钥匙组/政策构造与收验
src/museum_pkg/museum_engine.py     来源去重、中断覆盖、A/B 路线、台账、查询
src/museum_demo.py                  一键演示、报告与全部检查
tests/test_museum_custody.py        9 组回归测试
outputs/museum/                     JSON 报告、清单和纸件信封载荷
```

签名使用 HMAC-SHA256 仅用于教学角色约束；分片与摘要直接复用 `src/framing.py` 的 `fragment / ReassemblyBuffer / crc32_hex / sha256_hex / verify_manifest`。
