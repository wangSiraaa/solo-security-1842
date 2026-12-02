"""博物馆凭证/钥匙组/双路线教具的离线回归（纯标准库，可直接运行）。"""
from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from museum_pkg.museum_common import make_paper, transport_document  # noqa: E402
from museum_pkg.museum_scenarios import (  # noqa: E402
    POLICY_V1,
    POLICY_V2_AFTER_W_DEPARTURE,
    build_all_cases,
    build_split_case,
)
from museum_pkg.museum_engine import (  # noqa: E402
    CustodyLedger,
    CustodyRejected,
    LiveInquiryDesk,
    admit_possession_receipt,
    audit_offline_possession_receipts,
    check_subpage_outage,
    compile_subpage_set,
    evaluate_case_decision,
    evaluate_coverage,
    query_case,
    run_route_a,
)
from museum_demo import run_demo  # noqa: E402


def test_transport_fragment_reassembly_signature_and_crc() -> None:
    doc = make_paper(
        doc_id="TEST-PAPER",
        role="witness_original",
        title="测试藏品情况单",
        item_ids=["JIA"],
        signer_id="E-SIGNER-SHEN",
        required_signer_id="E-SIGNER-SHEN",
        station_id="E-HALL",
        issued_at="2026-12-01T08:00:00+08:00",
        source_id="SRC-TEST",
        fields={"exact_mark": "JIA-MARK-SET-2026-001", "blob": "藏品情况单" * 20},
        box_id="BOX-TEST",
    )
    result = transport_document(doc, chunk_size=24)
    assert result["frame_count"] > 3, result
    assert result["complete"] and result["manifest_verified"] and result["signature_valid"]
    assert result["usable"] and doc.status == "accepted"

    bad = make_paper(
        doc_id="TEST-BAD",
        role="witness_original",
        title="损坏测试",
        item_ids=["JIA"],
        signer_id="E-SIGNER-SHEN",
        required_signer_id="E-SIGNER-SHEN",
        station_id="E-HALL",
        issued_at="2026-12-01T08:00:00+08:00",
        source_id="SRC-TEST-BAD",
        fields={"exact_mark": "JIA-MARK-SET-2026-001"},
        box_id="BOX-TEST-BAD",
    )
    bad_result = transport_document(bad, chunk_size=24, corrupt_seqs=[0])
    assert bad_result["crc_failures"] == 1
    assert not bad_result["usable"] and bad.status == "incomplete"
    print("分片重组、摘要与签名/CRC 核验测试通过")


def test_three_receipts_are_not_three_independent_sources() -> None:
    case = build_all_cases()["receipts_three_same_source"]
    coverage = evaluate_coverage(case)
    decision = evaluate_case_decision(case)
    assert len(case.arrival_receipts) == 3
    assert coverage["arrival_receipt_count"] == 3
    assert coverage["independent_source_count"] == 1
    assert coverage["source_lineage"][0]["source_id"] == "SRC-JIA-E"
    assert decision["can_issue"] is False
    assert coverage["failed_outage_groups"] == ["G-EAST"]
    assert set(coverage["ever_uncovered_items"]) == {"JIA", "YI"}
    query = query_case(case)
    yi = next(q for q in query["queries"] if q["item_id"] == "YI")
    assert yi["recognized_independent_sources"] == []
    assert any("YI" in line for line in query["missing_summary"])
    print("三张回执同源去重与缺件查询测试通过")


def test_split_halls_valid_two_routes_actually_transfer() -> None:
    case = build_split_case()
    decision = evaluate_case_decision(case)
    assert decision["can_issue"] is True
    coverage = evaluate_coverage(case)
    assert coverage["failed_outage_groups"] == []
    assert {g: r["covered"] for g, r in coverage["single_group_outages"].items()} == {
        "G-EAST": True,
        "G-WEST": True,
    }

    route_a = run_route_a(case)
    assert route_a["can_issue"] is True
    ledger_a = CustodyLedger(case.items)
    order_a = ledger_a.issue_order(case, "A", route_a, order_id="TEST-HO-A")
    transfer_a = ledger_a.execute_transfer(order_a["order_id"])
    assert transfer_a["actual_handover"]
    assert transfer_a["custody_signature_valid"] and transfer_a["branch_signature_valid"]
    assert all(v["state"] == "handed_over" for v in ledger_a.items.values())
    assert len(ledger_a.evidence_usage) == 4
    assert all(row["verification_credential_id"] for row in ledger_a.evidence_usage)

    desk = LiveInquiryDesk(network_up=True)
    route_b = desk.submit_inquiry(case, "TEST-INQ-B")
    assert route_b["status"] == "certified"
    assert desk.verify_certificate(route_b["certificate"])
    ledger_b = CustodyLedger(case.items)
    order_b = ledger_b.issue_order(case, "B", route_b, order_id="TEST-HO-B")
    transfer_b = ledger_b.execute_transfer(order_b["order_id"])
    assert transfer_b["actual_handover"] and transfer_b["branch_signature_valid"]

    query = query_case(case)
    for item_id, expected_sources in {
        "JIA": {"SRC-JIA-E", "SRC-JIA-W"},
        "YI": {"SRC-YI-E", "SRC-YI-W"},
    }.items():
        q = next(q for q in query["queries"] if q["item_id"] == item_id)
        assert set(q["recognized_independent_sources"]) == expected_sources
        assert set(q["query_answer"]["who_verified_complete"]) == {"CHECK-VERIFIER-LU"}
    print("东西馆分立基线：两路核证、实交与证据来源测试通过")


def test_missing_west_yi_subpage_cannot_survive_east_outage() -> None:
    case = build_all_cases()["missing_west_yi"]
    coverage = evaluate_coverage(case)
    assert coverage["can_issue"] is False
    assert coverage["failed_outage_groups"] == ["G-EAST"]
    east = coverage["single_group_outages"]["G-EAST"]["items"]["YI"]
    west = coverage["single_group_outages"]["G-WEST"]["items"]["YI"]
    assert east["covered"] is False
    assert any("root_source_group_G-EAST_interrupted" in c["root_block"] or c["root_block"]
               for c in east["candidates"] if c["doc_id"] == "SUB-YI-E-ONLY")
    assert west["covered"] is True  # 东馆乙原件在停西馆时仍在
    route_a = run_route_a(case)
    assert route_a["can_issue"] is False
    desk = LiveInquiryDesk(True)
    route_b = desk.submit_inquiry(case, "TEST-MISSING-B")
    assert route_b["certificate"]["evidence_can_issue"] is False
    ledger = CustodyLedger(case.items)
    for route, result in (("A", route_a), ("B", route_b)):
        try:
            ledger.issue_order(case, route, result, order_id=f"TEST-BLOCK-{route}")
        except CustodyRejected:
            pass
        else:
            raise AssertionError(f"{route} 路线不应为缺西馆乙的配置签发交接单")
    query = query_case(case, item_id="YI")
    yi = query["queries"][0]
    assert any(m["doc_id"] == "ORIG-W-YI" for m in yi["missing_or_incomplete"])
    assert "SUB-YI-E-ONLY" in [d["doc_id"] for d in yi["origin_and_verification"]]
    print("缺西馆乙 + 东馆依据副件的暂停条件测试通过")


def test_merged_person_blocks_four_independent_pieces() -> None:
    split = build_split_case()
    merged = build_all_cases()["merged_same_person"]
    coverage = evaluate_coverage(merged)
    assert coverage["independent_source_count"] == 4
    assert coverage["failed_outage_groups"] == ["G-MERGED-TEMP"]
    assert not coverage["single_group_outages"]["G-MERGED-TEMP"]["covered"]

    stale_set = compile_subpage_set(split, version="v1-split")
    stale_check = check_subpage_outage(merged, stale_set, "G-MERGED-TEMP")
    assert stale_check["status"] == "stale"
    assert stale_check["validation"]["revision_current"] is False
    v2 = compile_subpage_set(merged, version="v2-merged")
    rerun = run_route_a(merged, v2, version="v2-merged")
    assert rerun["can_issue"] is False
    print("四张独立件遇同人并馆、副页必须改版的测试通过")


def test_three_groups_low_privilege_vs_redundant() -> None:
    low = build_all_cases()["three_groups_low_priv"]
    low_cov = evaluate_coverage(low)
    assert low_cov["failed_outage_groups"] == ["G1-MAIN"]
    g1 = low_cov["single_group_outages"]["G1-MAIN"]
    for item_id in ("JIA", "YI"):
        item = g1["items"][item_id]
        assert item["covered"] is False
        assert "low" in item["residual_authorities"]
        assert any("only_low_privilege" in reason for reason in item["reasons"])

    redundant = build_all_cases()["three_groups_redundant"]
    red_cov = evaluate_coverage(redundant)
    assert red_cov["can_issue"] is True and red_cov["failed_outage_groups"] == []
    route_a = run_route_a(redundant)
    assert route_a["can_issue"] is True
    ledger = CustodyLedger(redundant.items)
    order = ledger.issue_order(redundant, "A", route_a, order_id="TEST-3G-RED")
    transfer = ledger.execute_transfer(order["order_id"])
    assert transfer["actual_handover"] and len(transfer["items"]) == 2
    print("三值班组低权限残留阻断与高权限冗余可办测试通过")


def test_policy_version_does_not_retrofit_old_order() -> None:
    case = build_split_case()
    route_a = run_route_a(case)
    ledger = CustodyLedger(case.items)
    old = ledger.issue_order(case, "A", route_a, policy=POLICY_V1, order_id="TEST-POL-OLD")
    ledger.execute_transfer(old["order_id"])
    assert old["policy_snapshot"]["version"] == 1 and old["status"] == "fulfilled"

    new_ledger = CustodyLedger(case.items)
    try:
        new_ledger.issue_order(
            case, "A", run_route_a(case), policy=POLICY_V2_AFTER_W_DEPARTURE,
            order_id="TEST-POL-NEW",
        )
    except CustodyRejected as exc:
        assert "BRONZE_B" in str(exc)
    else:
        raise AssertionError("新政策应限制离岗人负责的乙类新单")

    review = ledger.query_order(old["order_id"])
    assert review["order"]["policy_snapshot"]["version"] == 1
    assert review["order"]["status"] == "fulfilled"
    print("政策版本快照与旧单不被新限制挪用测试通过")


def test_offline_desk_trust_boundary() -> None:
    case = build_split_case()
    audit = audit_offline_possession_receipts(case)
    assert len(audit) == 4 and all(row["admitted"] for row in audit)
    assert admit_possession_receipt(case.joint_receipts[0], case)["admitted"]

    rogue = make_paper(
        doc_id="JOINT-ROGUE",
        role="station_joint_receipt",
        title="未获准站点联单",
        item_ids=["JIA"],
        signer_id="ROGUE-STATION-CLERK",
        required_signer_id="ROGUE-STATION-CLERK",
        station_id="ROGUE-STATION",
        issued_at="2026-12-01T10:00:00+08:00",
        source_id="SRC-JIA-E",
        fields={
            "certification": "伪称确有此件",
            "based_on_doc_id": case.docs[0].doc_id,
            "verified_credential_id": "VC-FAKE",
        },
        authority="receipt",
    )
    rogue_row = admit_possession_receipt(rogue, case)
    assert not rogue_row["admitted"]
    assert any("not_authorized_to_dispatch" in reason for reason in rogue_row["reasons"])

    tampered = case.joint_receipts[0]
    tampered.fields["certification"] = tampered.fields["certification"] + "（篡改）"
    tampered_row = admit_possession_receipt(tampered, case)
    assert not tampered_row["admitted"]
    assert any("signature_invalid" in reason for reason in tampered_row["reasons"])
    print("离线验件席只收本站获准持件证明及篡改拒绝测试通过")


def test_demo_end_to_end_report_and_outage_review() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        report = run_demo(tmp)
        assert report["all_checks_passed"]
        assert len(report["checks"]) >= 40
        outage = report["route_b_outage_and_offline_review"]
        assert outage["earlier_order"]["status"] == "fulfilled"
        assert outage["earlier_order"]["transfer"]["actual_handover"] is True
        assert outage["during_disconnect"]["new_inquiry"]["status"] == "waiting_network"
        assert outage["during_disconnect"]["new_order_attempt"]["issued"] is False
        assert outage["after_reconnect"]["inquiry"] == "certified"
        policy = report["policy_versioning"]
        assert policy["old_order"]["policy_snapshot"]["version"] == 1
        assert policy["new_order_attempt"]["issued"] is False
        switch = report["primary_two_fault_configs"]
        assert switch["config_1_split_halls"]["decision"] is True
        assert switch["config_2_merged_person"]["decision"] is False
        assert switch["route_a_revision_cost"]["stale_result"]["revision_current"] is False
        assert switch["route_a_revision_cost"]["new_check_can_issue"] is False
        assert os.path.exists(os.path.join(tmp, "museum_custody_report.json"))
        assert os.path.exists(os.path.join(tmp, "payload_manifest.json"))
    print("端到端演示报告、断线旧单复查与两配置切换测试通过")


def main() -> None:
    test_transport_fragment_reassembly_signature_and_crc()
    test_three_receipts_are_not_three_independent_sources()
    test_split_halls_valid_two_routes_actually_transfer()
    test_missing_west_yi_subpage_cannot_survive_east_outage()
    test_merged_person_blocks_four_independent_pieces()
    test_three_groups_low_privilege_vs_redundant()
    test_policy_version_does_not_retrofit_old_order()
    test_offline_desk_trust_boundary()
    test_demo_end_to_end_report_and_outage_review()
    print("全部博物馆教具测试通过")


if __name__ == "__main__":
    main()
