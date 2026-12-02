"""构造题目中的六个教学现场：回执同源、东西馆分立、缺西馆乙、同人并馆、
三组低权限残留、三组高权限冗余。所有纸件都经过分片传输与摘要核对。
"""
from __future__ import annotations

from typing import Dict, List

try:  # 同时支持包导入与把本目录加入 sys.path 的直接脚本运行
    from .museum_common import (
        FIXED_NOW,
        Item,
        Policy,
        ArrangementGroup,
        CaseSpec,
        PaperDoc,
        canonical_bytes,
        inspect_document,
        make_paper,
        sign_object,
        transport_document,
    )
except ImportError:  # pragma: no cover - 直接运行场景模块时
    from museum_common import (  # type: ignore
        FIXED_NOW,
        Item,
        Policy,
        ArrangementGroup,
        CaseSpec,
        PaperDoc,
        canonical_bytes,
        inspect_document,
        make_paper,
        sign_object,
        transport_document,
    )

E_SIGNER = "E-SIGNER-SHEN"
W_SIGNER = "W-SIGNER-GU"
CHECK_SIGNER = "CHECK-VERIFIER-LU"
INQUIRY_SIGNER = "INQUIRY-DESK-QI"
CUSTODY_SIGNER = "CUSTODY-OFFICER-ZHOU"
BORROWER_SIGNER = "BRANCH-BORROWER-LIN"

POLICY_V1 = Policy(
    policy_id="POL-MUSEUM-V1",
    version=1,
    effective_at="2026-11-01T00:00:00+08:00",
    allowed_categories=["CERAMIC_A", "BRONZE_B"],
    restricted_categories=[],
    note="旧单签发时有效的全类别借出政策。",
)

POLICY_V2_AFTER_W_DEPARTURE = Policy(
    policy_id="POL-MUSEUM-V2",
    version=2,
    effective_at="2026-12-01T12:00:00+08:00",
    allowed_categories=["CERAMIC_A"],
    restricted_categories=["BRONZE_B"],
    departed_person_id="P-W1-GU",
    note="西馆顾衡离岗后，新政策限制其负责过的铜器乙类；不得追溯旧单。",
)


def base_items() -> Dict[str, Item]:
    return {
        "JIA": Item(
            item_id="JIA",
            name="甲·虚构青瓷尊",
            category="CERAMIC_A",
            exact_mark="JIA-MARK-SET-2026-001",
            description="一套珍品中的甲样物件，教学虚构。",
        ),
        "YI": Item(
            item_id="YI",
            name="乙·虚构铜爵",
            category="BRONZE_B",
            exact_mark="YI-MARK-SET-2026-002",
            description="一套珍品中的乙样物件，教学虚构。",
        ),
    }


def _condition_fields(item: Item, hall_note: str) -> Dict[str, object]:
    return {
        "object_name": item.name,
        "category": item.category,
        "exact_mark": item.exact_mark,
        "condition_summary": f"{hall_note}查验：器形完整，状态与情况单一致（虚构）。",
    }


def _four_independent_originals() -> List[PaperDoc]:
    items = base_items()
    return [
        make_paper(
            doc_id="ORIG-E-JIA",
            role="witness_original",
            title="东馆自身见证原本·甲",
            item_ids=["JIA"],
            signer_id=E_SIGNER,
            required_signer_id=E_SIGNER,
            station_id="E-HALL",
            issued_at="2026-12-01T08:20:00+08:00",
            source_id="SRC-JIA-E",
            fields=_condition_fields(items["JIA"], "东馆"),
            allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
            box_id="BOX-E-JIA",
            authority="authorized",
            custodian_checked_item_ids=["JIA"],
        ),
        make_paper(
            doc_id="ORIG-E-YI",
            role="witness_original",
            title="东馆自身见证原本·乙",
            item_ids=["YI"],
            signer_id=E_SIGNER,
            required_signer_id=E_SIGNER,
            station_id="E-HALL",
            issued_at="2026-12-01T08:25:00+08:00",
            source_id="SRC-YI-E",
            fields=_condition_fields(items["YI"], "东馆"),
            allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
            box_id="BOX-E-YI",
            authority="authorized",
            custodian_checked_item_ids=["YI"],
        ),
        make_paper(
            doc_id="ORIG-W-JIA",
            role="witness_original",
            title="西馆自身见证原本·甲",
            item_ids=["JIA"],
            signer_id=W_SIGNER,
            required_signer_id=W_SIGNER,
            station_id="W-HALL",
            issued_at="2026-12-01T08:30:00+08:00",
            source_id="SRC-JIA-W",
            fields=_condition_fields(items["JIA"], "西馆"),
            allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
            box_id="BOX-W-JIA",
            authority="authorized",
            custodian_checked_item_ids=["JIA"],
        ),
        make_paper(
            doc_id="ORIG-W-YI",
            role="witness_original",
            title="西馆自身见证原本·乙",
            item_ids=["YI"],
            signer_id=W_SIGNER,
            required_signer_id=W_SIGNER,
            station_id="W-HALL",
            issued_at="2026-12-01T08:35:00+08:00",
            source_id="SRC-YI-W",
            fields=_condition_fields(items["YI"], "西馆"),
            allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
            box_id="BOX-W-YI",
            authority="authorized",
            custodian_checked_item_ids=["YI"],
        ),
    ]


def _split_groups(revision: str = "CFG-SPLIT-v1") -> tuple[List[ArrangementGroup], Dict[str, str]]:
    groups = [
        ArrangementGroup(
            group_id="G-EAST",
            name="东馆当班共用钥匙组",
            shared_key_id="KEY-EAST-01",
            seat_ids=["SEAT-E-1", "SEAT-E-2"],
            person_ids=["P-E1-SHEN", "P-E2-CLERK"],
            box_ids=["BOX-E-JIA", "BOX-E-YI"],
            config_revision=revision,
        ),
        ArrangementGroup(
            group_id="G-WEST",
            name="西馆当班共用钥匙组",
            shared_key_id="KEY-WEST-01",
            seat_ids=["SEAT-W-1"],
            person_ids=["P-W1-GU"],
            box_ids=["BOX-W-JIA", "BOX-W-YI"],
            config_revision=revision,
        ),
    ]
    box_group = {
        "BOX-E-JIA": "G-EAST",
        "BOX-E-YI": "G-EAST",
        "BOX-W-JIA": "G-WEST",
        "BOX-W-YI": "G-WEST",
    }
    return groups, box_group


def prepare_case(case: CaseSpec) -> None:
    """传输、重组、摘要、签名核验并登记验成凭据。"""
    for doc in case.docs:
        plan = case.delivery_plans.get(doc.doc_id, {})
        transport_document(doc, **plan)
        if doc.delivery and doc.delivery["usable"]:
            inspect_document(case.case_id, doc)

    # 转抄页/副页必须登记其依据原件在本台验成的凭据编号；
    # 显式给出的 basis_credential_id（如后补副页）优先。
    by_id = {d.doc_id: d for d in case.docs}
    for doc in case.docs:
        if doc.basis_credential_id or not doc.root_doc_id:
            continue
        root = by_id.get(doc.root_doc_id)
        if root and root.verifications:
            doc.basis_credential_id = root.verifications[-1]["credential_id"]


def finalize_case(case: CaseSpec) -> None:
    """为完整收验的纸件签站点联单，并生成当班验全凭单。"""
    case.joint_receipts = []
    for doc in case.docs:
        if not (doc.delivery and doc.delivery["usable"]):
            continue
        credential = doc.verifications[-1]["credential_id"] if doc.verifications else None
        joint = make_paper(
            doc_id=f"JOINT-{doc.doc_id}",
            role="station_joint_receipt",
            title=f"完整收验联单·{doc.doc_id}",
            item_ids=list(doc.item_ids),
            signer_id=CHECK_SIGNER,
            required_signer_id=CHECK_SIGNER,
            station_id="CHECK-DESK",
            issued_at=FIXED_NOW,
            source_id=doc.source_id,
            root_doc_id=doc.doc_id,
            root_signer_id=doc.signer_id,
            fields={
                "certification": "站点已分片收齐、CRC/SHA256/原签发人签名均通过，确有此件。",
                "based_on_doc_id": doc.doc_id,
                "verified_credential_id": credential,
                "corresponds_item_ids": list(doc.item_ids),
            },
            allowed_fields=["certification", "based_on_doc_id", "verified_credential_id"],
            box_id="BOX-CHECK-JOINT",
            authority="receipt",
            protocol_recognized=True,
            depends_on_root=True,
        )
        case.joint_receipts.append(joint)

    accepted = [d for d in case.docs if d.status == "accepted"]
    sheet_payload = {
        "sheet_id": f"SHIFT-SHEET-{case.case_id}",
        "case_id": case.case_id,
        "batch_id": case.batch_id,
        "config_revision": case.config_revision,
        "shift_verified_at": FIXED_NOW,
        "doc_ids": [d.doc_id for d in accepted],
        "credential_ids": [v["credential_id"] for d in accepted for v in d.verifications],
        "all_complete": all(d.delivery and d.delivery["complete"] for d in case.docs),
        "signer_id": CHECK_SIGNER,
        "note": "当班验全凭单：只列本台实际重组并核验通过的纸件。",
    }
    sheet_payload["signature"] = sign_object(
        {k: v for k, v in sheet_payload.items() if k != "signature"}, CHECK_SIGNER
    )
    case.shift_sheet = sheet_payload


def build_split_case() -> CaseSpec:
    groups, box_group = _split_groups()
    case = CaseSpec(
        case_id="CASE-SPLIT",
        title="甲乙两样：东西馆各签自身原本且不合班",
        batch_id="BATCH-SET-01",
        item_ids=["JIA", "YI"],
        items=base_items(),
        docs=_four_independent_originals(),
        groups=groups,
        box_group=box_group,
        policy=POLICY_V1,
        config_revision="CFG-SPLIT-v1",
        expected_decision="ISSUE",
        note="四份独立见证原本；停东馆仍有西馆两件，停西馆仍有东馆两件。",
    )
    prepare_case(case)
    finalize_case(case)
    return case


def build_receipts_three_case() -> CaseSpec:
    items = base_items()
    original_jia = make_paper(
        doc_id="ORIG-E-JIA",
        role="witness_original",
        title="东馆见证原本·甲（三张回执的共同根件）",
        item_ids=["JIA"],
        signer_id=E_SIGNER,
        required_signer_id=E_SIGNER,
        station_id="E-HALL",
        issued_at="2026-12-01T08:20:00+08:00",
        source_id="SRC-JIA-E",
        fields=_condition_fields(items["JIA"], "东馆"),
        allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
        box_id="BOX-E-JIA",
        authority="authorized",
        custodian_checked_item_ids=["JIA"],
    )
    transcript = make_paper(
        doc_id="COPY-JIA-E-TRANSCRIPT",
        role="same_original_transcription",
        title="同一东馆原本的转抄页·甲",
        item_ids=["JIA"],
        signer_id=E_SIGNER,
        required_signer_id=E_SIGNER,
        station_id="E-HALL",
        issued_at="2026-12-01T08:40:00+08:00",
        source_id="SRC-JIA-E",
        root_doc_id="ORIG-E-JIA",
        root_signer_id=E_SIGNER,
        fields={
            "object_name": items["JIA"].name,
            "exact_mark": items["JIA"].exact_mark,
            "transcribed_by": "E-CLERK-02",
            "transcription_note": "系 ORIG-E-JIA 的转抄，不构成第二个来源。",
        },
        allowed_fields=["object_name", "exact_mark", "transcription_note"],
        box_id="BOX-E-JIA",
        authority="authorized",
        depends_on_root=True,
    )
    subpage = make_paper(
        doc_id="SUB-JIA-E-FIELDS",
        role="approved_field_subpage",
        title="从东馆已核原件编出的甲获准副页",
        item_ids=["JIA"],
        signer_id=E_SIGNER,
        required_signer_id=E_SIGNER,
        station_id="E-HALL",
        issued_at="2026-12-01T08:45:00+08:00",
        source_id="SRC-JIA-E",
        root_doc_id="ORIG-E-JIA",
        root_signer_id=E_SIGNER,
        fields={
            "object_name": items["JIA"].name,
            "category": items["JIA"].category,
            "exact_mark": items["JIA"].exact_mark,
            "condition_summary": "仅保留稿约允许字段。",
        },
        allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
        box_id="BOX-OFFLINE-SUB-JIA",
        authority="authorized",
        depends_on_root=True,
    )
    groups = [
        ArrangementGroup(
            group_id="G-EAST",
            name="东馆当班共用钥匙组",
            shared_key_id="KEY-EAST-01",
            seat_ids=["SEAT-E-1"],
            person_ids=["P-E1-SHEN"],
            box_ids=["BOX-E-JIA"],
            config_revision="CFG-RECEIPTS-v1",
        )
    ]
    case = CaseSpec(
        case_id="CASE-RECEIPTS-3",
        title="三张到件凭证只指向同一原件",
        batch_id="BATCH-RECEIPT-01",
        item_ids=["JIA", "YI"],
        items=items,
        docs=[original_jia, transcript, subpage],
        groups=groups,
        box_group={"BOX-E-JIA": "G-EAST"},
        policy=POLICY_V1,
        config_revision="CFG-RECEIPTS-v1",
        expected_decision="BLOCK",
        expected_failed_groups=["G-EAST"],
        expected_uncovered_items=["JIA", "YI"],
        note="三张回执分别对应原本、转抄页、副页；来源去重后只有 SRC-JIA-E，且乙完全缺件。",
    )
    prepare_case(case)
    for idx, doc in enumerate(case.docs, start=1):
        delivery = doc.delivery or {}
        case.arrival_receipts.append(
            {
                "receipt_id": f"ARR-00{idx}",
                "related_doc_id": doc.doc_id,
                "receipt_kind": "transport_arrival",
                "arrived_at": "2026-12-01T09:00:00+08:00",
                "frame_count": delivery.get("frame_count"),
                "sha256": delivery.get("sha256"),
                "ack_signer_id": "OPTICAL-ROUTE-ACK",
                "independent_evidence": False,
                "note": "到件回执只证明传输到件，不证明三个独立来源。",
            }
        )
    finalize_case(case)
    return case


def build_missing_west_yi_case() -> CaseSpec:
    groups, box_group = _split_groups()
    docs = _four_independent_originals()
    case = CaseSpec(
        case_id="CASE-MISSING-W-YI",
        title="乙的西馆原凭证未送齐，只有引用东馆依据的副件",
        batch_id="BATCH-SET-01",
        item_ids=["JIA", "YI"],
        items=base_items(),
        docs=docs,
        groups=groups,
        box_group=box_group,
        policy=POLICY_V1,
        config_revision="CFG-SPLIT-v1",
        expected_decision="BLOCK",
        expected_failed_groups=["G-EAST"],
        expected_uncovered_items=["YI"],
        delivery_plans={"ORIG-W-YI": {"drop_last": True}},
        note="西馆乙原本分片未齐；已到副页的根来源是东馆乙，停东馆后乙无授权见证。",
    )
    prepare_case(case)
    east_yi = next(d for d in case.docs if d.doc_id == "ORIG-E-YI")
    basis = east_yi.verifications[0]["credential_id"]
    sub_yi = make_paper(
        doc_id="SUB-YI-E-ONLY",
        role="approved_field_subpage",
        title="物件乙·引用东馆依据的获准副页",
        item_ids=["YI"],
        signer_id=E_SIGNER,
        required_signer_id=E_SIGNER,
        station_id="E-HALL",
        issued_at="2026-12-01T09:10:00+08:00",
        source_id="SRC-YI-E",
        root_doc_id="ORIG-E-YI",
        root_signer_id=E_SIGNER,
        fields={
            "object_name": case.items["YI"].name,
            "category": case.items["YI"].category,
            "exact_mark": case.items["YI"].exact_mark,
            "condition_summary": "仅据东馆已核原件摘出的获准字段。",
        },
        allowed_fields=["object_name", "category", "exact_mark", "condition_summary"],
        basis_credential_id=basis,
        custodian_checked_item_ids=["YI"],
        box_id="BOX-OFFLINE-SUB-YI",
        authority="authorized",
        depends_on_root=True,
    )
    case.docs.append(sub_yi)
    transport_document(sub_yi)
    inspect_document(case.case_id, sub_yi)
    finalize_case(case)
    return case


def build_merged_person_case() -> CaseSpec:
    docs = _four_independent_originals()
    groups = [
        ArrangementGroup(
            group_id="G-MERGED-TEMP",
            name="临时轮值：东西两馆交由同一人",
            shared_key_id="KEY-TEMP-BOTH",
            seat_ids=["SEAT-E-1", "SEAT-W-1"],
            person_ids=["P-BOTH-ROTATION"],
            box_ids=["BOX-E-JIA", "BOX-E-YI", "BOX-W-JIA", "BOX-W-YI"],
            config_revision="CFG-MERGED-v2",
        )
    ]
    box_group = {
        "BOX-E-JIA": "G-MERGED-TEMP",
        "BOX-E-YI": "G-MERGED-TEMP",
        "BOX-W-JIA": "G-MERGED-TEMP",
        "BOX-W-YI": "G-MERGED-TEMP",
    }
    case = CaseSpec(
        case_id="CASE-MERGED-PERSON",
        title="四张独立原件仍被同一人/同一钥匙组集中控制",
        batch_id="BATCH-SET-01",
        item_ids=["JIA", "YI"],
        items=base_items(),
        docs=docs,
        groups=groups,
        box_group=box_group,
        policy=POLICY_V1,
        config_revision="CFG-MERGED-v2",
        expected_decision="BLOCK",
        expected_failed_groups=["G-MERGED-TEMP"],
        expected_uncovered_items=["JIA", "YI"],
        note="纸件来源仍有四个，但实际轮值把两馆凭据箱并入一个安排组；停此人即全部失去。",
    )
    prepare_case(case)
    finalize_case(case)
    return case


def build_three_groups_low_case() -> CaseSpec:
    items = base_items()
    docs = [
        make_paper(
            doc_id="ORIG-JIA-G1",
            role="witness_original",
            title="一组主见证原本·甲",
            item_ids=["JIA"],
            signer_id="G1-SIGNER-MAIN",
            required_signer_id="G1-SIGNER-MAIN",
            station_id="GROUP-1-HALL",
            issued_at="2026-12-01T07:50:00+08:00",
            source_id="SRC-JIA-G1",
            fields=_condition_fields(items["JIA"], "一组"),
            box_id="BOX-G1-JIA",
            authority="authorized",
        ),
        make_paper(
            doc_id="ORIG-YI-G1",
            role="witness_original",
            title="一组主见证原本·乙",
            item_ids=["YI"],
            signer_id="G1-SIGNER-MAIN",
            required_signer_id="G1-SIGNER-MAIN",
            station_id="GROUP-1-HALL",
            issued_at="2026-12-01T07:55:00+08:00",
            source_id="SRC-YI-G1",
            fields=_condition_fields(items["YI"], "一组"),
            box_id="BOX-G1-YI",
            authority="authorized",
        ),
        make_paper(
            doc_id="LOW-JIA-G2",
            role="low_privilege_voucher",
            title="二组低权限凭件·甲（仅查询）",
            item_ids=["JIA"],
            signer_id="G2-LOW-CLERK",
            required_signer_id="G2-LOW-CLERK",
            station_id="GROUP-2-STORE",
            issued_at="2026-12-01T08:00:00+08:00",
            source_id="SRC-JIA-LOW-G2",
            fields={"access_level": "low", "usable_for_exact_handoff": False, "note": "只能查件，不能作珍品授权见证。"},
            box_id="BOX-G2-LOW-JIA",
            authority="low",
            protocol_recognized=True,
            depends_on_root=False,
        ),
        make_paper(
            doc_id="LOW-YI-G3",
            role="low_privilege_voucher",
            title="三组低权限凭件·乙（仅查询）",
            item_ids=["YI"],
            signer_id="G3-LOW-CLERK",
            required_signer_id="G3-LOW-CLERK",
            station_id="GROUP-3-STORE",
            issued_at="2026-12-01T08:05:00+08:00",
            source_id="SRC-YI-LOW-G3",
            fields={"access_level": "low", "usable_for_exact_handoff": False, "note": "只能查件，不能作珍品授权见证。"},
            box_id="BOX-G3-LOW-YI",
            authority="low",
            protocol_recognized=True,
            depends_on_root=False,
        ),
    ]
    groups = [
        ArrangementGroup("G1-MAIN", "一组：高权限主凭证组", "KEY-G1", ["SEAT-G1-1"], ["P-G1-MAIN"], ["BOX-G1-JIA", "BOX-G1-YI"], "CFG-3G-LOW-v1"),
        ArrangementGroup("G2-LOW", "二组：低权限甲凭件", "KEY-G2", ["SEAT-G2-1"], ["P-G2-CLERK"], ["BOX-G2-LOW-JIA"], "CFG-3G-LOW-v1"),
        ArrangementGroup("G3-LOW", "三组：低权限乙凭件", "KEY-G3", ["SEAT-G3-1"], ["P-G3-CLERK"], ["BOX-G3-LOW-YI"], "CFG-3G-LOW-v1"),
    ]
    box_group = {
        "BOX-G1-JIA": "G1-MAIN",
        "BOX-G1-YI": "G1-MAIN",
        "BOX-G2-LOW-JIA": "G2-LOW",
        "BOX-G3-LOW-YI": "G3-LOW",
    }
    case = CaseSpec(
        case_id="CASE-3G-LOW",
        title="三个值班组；失去一组后只剩低权限凭件",
        batch_id="BATCH-3G-01",
        item_ids=["JIA", "YI"],
        items=items,
        docs=docs,
        groups=groups,
        box_group=box_group,
        policy=POLICY_V1,
        config_revision="CFG-3G-LOW-v1",
        expected_decision="BLOCK",
        expected_failed_groups=["G1-MAIN"],
        expected_uncovered_items=["JIA", "YI"],
        note="G1 中断后，G2/G3 的低权限凭件仍可查询，但不满足每种指定物件至少一份授权见证。",
    )
    prepare_case(case)
    finalize_case(case)
    return case


def build_three_groups_redundant_case() -> CaseSpec:
    items = base_items()
    docs = [
        make_paper(
            doc_id="ORIG-JIA-G1", role="witness_original", title="甲·一组高权限原本",
            item_ids=["JIA"], signer_id="G1-SIGNER-MAIN", required_signer_id="G1-SIGNER-MAIN",
            station_id="GROUP-1-HALL", issued_at="2026-12-01T07:50:00+08:00",
            source_id="SRC-JIA-G1", fields=_condition_fields(items["JIA"], "一组"),
            box_id="BOX-G1-JIA", authority="authorized",
        ),
        make_paper(
            doc_id="ORIG-JIA-G2", role="witness_original", title="甲·二组高权限原本",
            item_ids=["JIA"], signer_id="G2-SIGNER-HIGH", required_signer_id="G2-SIGNER-HIGH",
            station_id="GROUP-2-HALL", issued_at="2026-12-01T07:52:00+08:00",
            source_id="SRC-JIA-G2", fields=_condition_fields(items["JIA"], "二组"),
            box_id="BOX-G2-JIA", authority="authorized",
        ),
        make_paper(
            doc_id="ORIG-YI-G2", role="witness_original", title="乙·二组高权限原本",
            item_ids=["YI"], signer_id="G2-SIGNER-HIGH", required_signer_id="G2-SIGNER-HIGH",
            station_id="GROUP-2-HALL", issued_at="2026-12-01T07:54:00+08:00",
            source_id="SRC-YI-G2", fields=_condition_fields(items["YI"], "二组"),
            box_id="BOX-G2-YI", authority="authorized",
        ),
        make_paper(
            doc_id="ORIG-YI-G3", role="witness_original", title="乙·三组高权限原本",
            item_ids=["YI"], signer_id="G3-SIGNER-HIGH", required_signer_id="G3-SIGNER-HIGH",
            station_id="GROUP-3-HALL", issued_at="2026-12-01T07:56:00+08:00",
            source_id="SRC-YI-G3", fields=_condition_fields(items["YI"], "三组"),
            box_id="BOX-G3-YI", authority="authorized",
        ),
        make_paper(
            doc_id="LOW-JIA-G3", role="low_privilege_voucher", title="甲·三组低权限补充件",
            item_ids=["JIA"], signer_id="G3-LOW-CLERK", required_signer_id="G3-LOW-CLERK",
            station_id="GROUP-3-STORE", issued_at="2026-12-01T08:06:00+08:00",
            source_id="SRC-JIA-LOW-G3",
            fields={"access_level": "low", "usable_for_exact_handoff": False},
            box_id="BOX-G3-LOW-JIA", authority="low", depends_on_root=False,
        ),
        make_paper(
            doc_id="LOW-YI-G1", role="low_privilege_voucher", title="乙·一组低权限补充件",
            item_ids=["YI"], signer_id="G1-LOW-CLERK", required_signer_id="G1-LOW-CLERK",
            station_id="GROUP-1-STORE", issued_at="2026-12-01T08:08:00+08:00",
            source_id="SRC-YI-LOW-G1",
            fields={"access_level": "low", "usable_for_exact_handoff": False},
            box_id="BOX-G1-LOW-YI", authority="low", depends_on_root=False,
        ),
    ]
    groups = [
        ArrangementGroup("G1-MAIN", "一组", "KEY-G1", ["SEAT-G1-1"], ["P-G1-MAIN"], ["BOX-G1-JIA", "BOX-G1-LOW-YI"], "CFG-3G-REDUNDANT-v1"),
        ArrangementGroup("G2-HIGH", "二组", "KEY-G2", ["SEAT-G2-1"], ["P-G2-HIGH"], ["BOX-G2-JIA", "BOX-G2-YI"], "CFG-3G-REDUNDANT-v1"),
        ArrangementGroup("G3-HIGH", "三组", "KEY-G3", ["SEAT-G3-1"], ["P-G3-HIGH"], ["BOX-G3-YI", "BOX-G3-LOW-JIA"], "CFG-3G-REDUNDANT-v1"),
    ]
    box_group = {
        "BOX-G1-JIA": "G1-MAIN",
        "BOX-G1-LOW-YI": "G1-MAIN",
        "BOX-G2-JIA": "G2-HIGH",
        "BOX-G2-YI": "G2-HIGH",
        "BOX-G3-YI": "G3-HIGH",
        "BOX-G3-LOW-JIA": "G3-HIGH",
    }
    case = CaseSpec(
        case_id="CASE-3G-REDUNDANT",
        title="三个值班组的高权限冗余配置",
        batch_id="BATCH-3G-REDUNDANT",
        item_ids=["JIA", "YI"],
        items=base_items(),
        docs=docs,
        groups=groups,
        box_group=box_group,
        policy=POLICY_V1,
        config_revision="CFG-3G-REDUNDANT-v1",
        expected_decision="ISSUE",
        note="任意一组中断后，甲乙仍各有至少一份高权限授权见证；低权限件仅作补充查询。",
    )
    prepare_case(case)
    finalize_case(case)
    return case


def build_all_cases() -> Dict[str, CaseSpec]:
    return {
        "receipts_three_same_source": build_receipts_three_case(),
        "split_halls_valid": build_split_case(),
        "missing_west_yi": build_missing_west_yi_case(),
        "merged_same_person": build_merged_person_case(),
        "three_groups_low_priv": build_three_groups_low_case(),
        "three_groups_redundant": build_three_groups_redundant_case(),
    }
