#!/usr/bin/env python3
"""博物馆珍品借出值班中断核验：一键实际办理与报告生成。

运行：python3 src/museum_demo.py
产物：outputs/museum/museum_custody_report.json 与 payloads/*.bin
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from museum_pkg.museum_common import canonical_bytes, sha256_hex, verify_object_signature, write_json  # noqa: E402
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
    audit_offline_possession_receipts,
    check_subpage_outage,
    compile_subpage_set,
    evaluate_case_decision,
    query_case,
    run_route_a,
)

DEFAULT_OUT = os.path.join(ROOT, "outputs", "museum")


def build_payload_files(cases: Dict[str, Any], out_dir: str) -> Dict[str, Any]:
    payload_dir = os.path.join(out_dir, "payloads")
    os.makedirs(payload_dir, exist_ok=True)
    manifest: Dict[str, Any] = {}
    for case_key, case in cases.items():
        for doc in case.docs:
            envelope = {
                "kind": "museum-paper-envelope-v1",
                "payload": doc.signed_payload(),
                "signature": doc.signature,
            }
            blob = canonical_bytes(envelope)
            filename = f"{case.case_id}__{doc.doc_id}.bin"
            with open(os.path.join(payload_dir, filename), "wb") as fh:
                fh.write(blob)
            manifest[f"{case_key}/{doc.doc_id}"] = {
                "file": f"payloads/{filename}",
                "envelope_sha256": sha256_hex(blob),
                "transport_sha256": (doc.delivery or {}).get("sha256"),
                "frame_count": (doc.delivery or {}).get("frame_count"),
                "complete": (doc.delivery or {}).get("complete"),
                "usable": (doc.delivery or {}).get("usable"),
                "signer_id": doc.signer_id,
            }
    write_json(os.path.join(out_dir, "payload_manifest.json"), manifest)
    return manifest


def _transaction(case: Any, route: str, evidence_result: Dict[str, Any],
                 order_id: str, ledger: Optional[CustodyLedger] = None) -> Dict[str, Any]:
    ledger = ledger or CustodyLedger(case.items)
    try:
        order = ledger.issue_order(
            case, route, evidence_result, policy=case.policy, order_id=order_id
        )
        transfer = ledger.execute_transfer(order["order_id"])
        return {
            "issued": True,
            "order": order,
            "transfer": transfer,
            "evidence_query": query_case(case),
            "ledger_review": ledger.query_order(order["order_id"]),
        }
    except CustodyRejected as exc:
        return {"issued": False, "rejection": str(exc), "ledger": None}


def _cert_signature_ok(cert: Dict[str, Any]) -> bool:
    return verify_object_signature(
        {k: v for k, v in cert.items() if k != "signature"},
        cert.get("signer_id", ""),
        cert.get("signature"),
    )


def run_demo(out_dir: str = DEFAULT_OUT) -> Dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    cases = build_all_cases()
    checks: List[Dict[str, Any]] = []

    def check(name: str, passed: bool, detail: Any = "") -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    payload_manifest = build_payload_files(cases, out_dir)

    case_reports: Dict[str, Any] = {}
    for case_key, case in cases.items():
        decision = evaluate_case_decision(case)
        route_a = run_route_a(case)
        desk_b = LiveInquiryDesk(network_up=True)
        route_b = desk_b.submit_inquiry(case, f"INQ-{case.case_id}")
        cert_b = route_b.get("certificate") or {}
        cert_a = route_a["certificate"]

        check(
            f"{case_key}/expected_decision",
            decision["can_issue"] == (case.expected_decision == "ISSUE"),
            {
                "expected": case.expected_decision,
                "actual": "ISSUE" if decision["can_issue"] else "BLOCK",
                "failed_groups": decision["coverage"]["failed_outage_groups"],
                "uncovered": decision["coverage"]["ever_uncovered_items"],
            },
        )
        check(
            f"{case_key}/route_a_matches_engine",
            route_a["can_issue"] == decision["coverage_can_issue"],
            {"route_a": route_a["can_issue"], "engine": decision["coverage_can_issue"]},
        )
        check(
            f"{case_key}/route_b_matches_engine_and_signature",
            bool(cert_b)
            and cert_b.get("evidence_can_issue") == decision["coverage_can_issue"]
            and _cert_signature_ok(cert_b),
            {"route_b": cert_b.get("evidence_can_issue"), "signed": _cert_signature_ok(cert_b)},
        )
        check(
            f"{case_key}/route_a_certificate_signature",
            _cert_signature_ok(cert_a),
            cert_a.get("result_id"),
        )

        receipt_audit = audit_offline_possession_receipts(case)
        check(
            f"{case_key}/offline_desk_admits_only_authorized_station_receipts",
            bool(receipt_audit) and all(row["admitted"] for row in receipt_audit),
            receipt_audit,
        )

        tx_a = _transaction(case, "A", route_a, f"HO-A-{case.case_id}")
        tx_b = _transaction(case, "B", route_b, f"HO-B-{case.case_id}")

        if case.expected_decision == "ISSUE":
            for route_name, tx in (("A", tx_a), ("B", tx_b)):
                transfer = tx.get("transfer") or {}
                check(
                    f"{case_key}/route_{route_name}_actual_handover",
                    tx.get("issued") is True
                    and transfer.get("actual_handover") is True
                    and transfer.get("custody_signature_valid") is True
                    and transfer.get("branch_signature_valid") is True
                    and all(item["to_state"] == "handed_over" for item in transfer.get("items", [])),
                    {
                        "order_id": (tx.get("order") or {}).get("order_id"),
                        "transfer_id": transfer.get("transfer_id"),
                        "items": [i["item_id"] for i in transfer.get("items", [])],
                    },
                )
                check(
                    f"{case_key}/route_{route_name}_evidence_source_recorded",
                    bool((tx.get("ledger_review") or {}).get("usage_rows"))
                    and all(row.get("source_id") and row.get("verification_credential_id")
                            for row in (tx.get("ledger_review") or {}).get("usage_rows", [])),
                    len((tx.get("ledger_review") or {}).get("usage_rows", [])),
                )
        else:
            check(
                f"{case_key}/route_A_blocks_without_order",
                tx_a.get("issued") is False and "交接单" in tx_a.get("rejection", ""),
                tx_a.get("rejection"),
            )
            check(
                f"{case_key}/route_B_blocks_without_order",
                tx_b.get("issued") is False and "交接单" in tx_b.get("rejection", ""),
                tx_b.get("rejection"),
            )

        case_reports[case_key] = {
            "case_id": case.case_id,
            "title": case.title,
            "note": case.note,
            "expected_decision": case.expected_decision,
            "decision": decision,
            "route_a": {
                "can_issue": route_a["can_issue"],
                "stale": route_a["stale"],
                "certificate": cert_a,
                "normal_check_summary": _summarize_outage(route_a["normal_check"]),
                "outage_check_summary": {
                    gid: _summarize_outage(res) for gid, res in route_a["outage_checks"].items()
                },
                "subpage_set": route_a["subpage_set"],
            },
            "route_b": {
                "status": route_b.get("status"),
                "certificate": cert_b,
                "request": route_b.get("request"),
            },
            "transaction_A": _compact_transaction(tx_a),
            "transaction_B": _compact_transaction(tx_b),
            "offline_possession_audit": receipt_audit,
            "query": query_case(case),
        }

    # ---- 同一批物件切换两份故障组配置：路线 A 副页改版演示 ----
    split_case = cases["split_halls_valid"]
    merged_case = cases["merged_same_person"]
    old_split_set = compile_subpage_set(split_case, version="v1-split")
    stale_on_merged = check_subpage_outage(merged_case, old_split_set, "G-MERGED-TEMP")
    merged_set_v2 = compile_subpage_set(merged_case, version="v2-merged")
    route_a_merged_v2 = run_route_a(merged_case, merged_set_v2, version="v2-merged")
    check(
        "primary_switch/stale_split_subpage_detected_on_merged_config",
        stale_on_merged.get("status") == "stale"
        and stale_on_merged["validation"]["revision_current"] is False,
        stale_on_merged.get("validation"),
    )
    check(
        "primary_switch/correct_v2_subpage_blocks_merged_person",
        route_a_merged_v2["can_issue"] is False
        and route_a_merged_v2["outage_checks"]["G-MERGED-TEMP"]["covered"] is False,
        route_a_merged_v2["certificate"],
    )
    primary_switch = {
        "same_batch_id": "BATCH-SET-01",
        "question": "同一批甲乙两样物件换出两份不同故障组配置",
        "config_1_split_halls": {
            "revision": split_case.config_revision,
            "groups": [
                {"group_id": g.group_id, "name": g.name, "person_ids": g.person_ids, "box_ids": g.box_ids}
                for g in split_case.groups
            ],
            "decision": case_reports["split_halls_valid"]["decision"]["can_issue"],
            "route_A_order": (case_reports["split_halls_valid"]["transaction_A"].get("order") or {}).get("order_id"),
            "route_B_order": (case_reports["split_halls_valid"]["transaction_B"].get("order") or {}).get("order_id"),
        },
        "config_2_merged_person": {
            "revision": merged_case.config_revision,
            "groups": [
                {"group_id": g.group_id, "name": g.name, "person_ids": g.person_ids, "box_ids": g.box_ids}
                for g in merged_case.groups
            ],
            "source_count_remains_four": merged_case and evaluate_case_decision(merged_case)["coverage"]["independent_source_count"],
            "decision": case_reports["merged_same_person"]["decision"]["can_issue"],
            "route_A_rejection": case_reports["merged_same_person"]["transaction_A"].get("rejection"),
            "route_B_rejection": case_reports["merged_same_person"]["transaction_B"].get("rejection"),
        },
        "route_a_revision_cost": {
            "old_set_version": old_split_set["version"],
            "old_set_revision": old_split_set["revision"],
            "used_against": merged_case.config_revision,
            "stale_result": stale_on_merged["validation"],
            "published_new_version": merged_set_v2["version"],
            "new_revision": merged_set_v2["revision"],
            "new_check_can_issue": route_a_merged_v2["can_issue"],
            "conclusion": "换班/依存关系修改后必须发布正确改版；旧副页不得继续用于新故障配置。",
        },
    }

    # ---- 路线 B 断线期间复查早先已交物件 ----
    outage_case = build_split_case()
    outage_desk = LiveInquiryDesk(network_up=True)
    old_inquiry = outage_desk.submit_inquiry(outage_case, "INQ-OUTAGE-OLD-001")
    outage_ledger = CustodyLedger(outage_case.items)
    old_order = outage_ledger.issue_order(
        outage_case, "B", old_inquiry, policy=outage_case.policy, order_id="HO-OUTAGE-OLD-001"
    )
    old_transfer = outage_ledger.execute_transfer(old_order["order_id"])
    old_order_query = outage_ledger.query_order(old_order["order_id"])
    old_evidence_query = query_case(outage_case)

    outage_desk.set_network(False)
    new_inquiry_down = outage_desk.submit_inquiry(outage_case, "INQ-OUTAGE-NEW-002")
    try:
        outage_ledger.issue_order(
            outage_case, "B", new_inquiry_down, order_id="HO-OUTAGE-NEW-002"
        )
        new_order_attempt: Dict[str, Any] = {"issued": True}
    except CustodyRejected as exc:
        new_order_attempt = {"issued": False, "rejection": str(exc)}
    offline_order_review = outage_ledger.query_order(old_order["order_id"])
    outage_desk.set_network(True)
    retry_inquiry = outage_desk.submit_inquiry(outage_case, "INQ-OUTAGE-RECONNECT-003")

    check(
        "route_b_outage/old_order_already_actually_handed",
        old_order["status"] == "fulfilled" and old_transfer["actual_handover"]
        and old_transfer["custody_signature_valid"] and old_transfer["branch_signature_valid"],
        old_transfer["transfer_id"],
    )
    check(
        "route_b_outage/offline_review_of_earlier_evidence",
        offline_order_review["order"]["status"] == "fulfilled"
        and len(offline_order_review["usage_rows"]) >= 4
        and all(q["recognized_independent_sources"] for q in old_evidence_query["queries"]),
        {"usage_rows": len(offline_order_review["usage_rows"]),
         "sources": [q["recognized_independent_sources"] for q in old_evidence_query["queries"]]},
    )
    check(
        "route_b_outage/new_inquiry_waits_when_desk_disconnected",
        new_inquiry_down["status"] == "waiting_network"
        and new_order_attempt.get("issued") is False
        and retry_inquiry["status"] == "certified",
        {"down": new_inquiry_down["request"]["status"], "attempt": new_order_attempt,
         "reconnect": retry_inquiry["status"]},
    )
    outage_demo = {
        "network_sequence": ["up: 早先询证并签发", "down: 新询单等待、旧单离线复查", "up: 重连后询单可办"],
        "earlier_order": {
            "order_id": old_order["order_id"],
            "route": "B_live_inquiry",
            "certificate_id": old_inquiry["certificate"]["certificate_id"],
            "status": old_order["status"],
            "transfer": old_transfer,
            "used_evidence": old_order_query["usage_rows"],
            "offline_query": old_evidence_query,
        },
        "during_disconnect": {
            "new_inquiry": new_inquiry_down["request"],
            "new_order_attempt": new_order_attempt,
            "offline_order_review": offline_order_review,
        },
        "after_reconnect": {"inquiry": retry_inquiry["status"],
                           "certificate_id": retry_inquiry.get("certificate", {}).get("certificate_id")},
    }

    # ---- 新政策限制离岗人负责类别；旧单快照不被挪用 ----
    policy_case = build_split_case()
    policy_route_a = run_route_a(policy_case)
    policy_ledger = CustodyLedger(policy_case.items)
    old_policy_order = policy_ledger.issue_order(
        policy_case, "A", policy_route_a, policy=POLICY_V1, order_id="HO-POLICY-OLD-V1"
    )
    old_policy_transfer = policy_ledger.execute_transfer(old_policy_order["order_id"])
    new_policy_ledger = CustodyLedger(policy_case.items)
    try:
        new_policy_order = new_policy_ledger.issue_order(
            policy_case, "A", run_route_a(policy_case), policy=POLICY_V2_AFTER_W_DEPARTURE,
            order_id="HO-POLICY-NEW-V2",
        )
        new_policy_attempt: Dict[str, Any] = {"issued": True, "order_id": new_policy_order["order_id"]}
    except CustodyRejected as exc:
        new_policy_attempt = {"issued": False, "rejection": str(exc)}
    old_policy_review = policy_ledger.query_order(old_policy_order["order_id"])
    check(
        "policy_version/old_order_remains_valid_under_v1_snapshot",
        old_policy_order["policy_snapshot"]["version"] == 1
        and old_policy_order["status"] == "fulfilled"
        and old_policy_transfer["actual_handover"],
        old_policy_order["order_id"],
    )
    check(
        "policy_version/new_v2_blocks_departed_person_category",
        new_policy_attempt.get("issued") is False
        and "BRONZE_B" in new_policy_attempt.get("rejection", "")
        and POLICY_V2_AFTER_W_DEPARTURE.restricted_categories == ["BRONZE_B"],
        new_policy_attempt,
    )
    policy_demo = {
        "old_order": {
            "order_id": old_policy_order["order_id"],
            "policy_snapshot": old_policy_order["policy_snapshot"],
            "status": old_policy_order["status"],
            "transfer_id": old_policy_transfer["transfer_id"],
            "review": old_policy_review,
        },
        "new_policy": POLICY_V2_AFTER_W_DEPARTURE.snapshot(),
        "new_order_attempt": new_policy_attempt,
        "no_retroactive_change": "旧单仍按 POL-MUSEUM-V1 兑现并可查；POL-MUSEUM-V2 只阻止新单。",
    }

    receipt_case = cases["receipts_three_same_source"]
    question_answer = {
        "question": "分馆要借出一套珍品，三份到件凭证够不够撑住一次值班中断？",
        "three_receipts_sufficient": False,
        "direct_answer": "不够作为充分条件。三张到件回执只证明传输到件；若它们对应同一原件的原本、转抄页和副页，来源去重后只有一项，且还要通过钥匙组单组中断覆盖。",
        "constructed_counterexample": {
            "case_id": receipt_case.case_id,
            "arrival_receipt_count": len(receipt_case.arrival_receipts),
            "receipt_ids": [r["receipt_id"] for r in receipt_case.arrival_receipts],
            "independent_source_count": case_reports["receipts_three_same_source"]["decision"]["coverage"]["independent_source_count"],
            "source_lineage": case_reports["receipts_three_same_source"]["decision"]["coverage"]["source_lineage"],
            "decision": "BLOCK",
            "failed_groups": case_reports["receipts_three_same_source"]["decision"]["coverage"]["failed_outage_groups"],
        },
        "issuance_rule": [
            "每份纸件由登记原签发人签名，分片重组与 SHA256 清单核对通过；",
            "站点完整收验后才登记验成凭据并签联单；副页登记依据凭据编号与已点交物件；",
            "同一原件转抄/派生只算一个来源；",
            "任意一个当班共用钥匙安排组中断后，每种指定物件至少有一份授权且可追溯见证；",
            "政策按签发时版本快照适用，新限制不回溯旧单；",
            "核证可选预编副页（快但需随依存关系改版）或实时询证核件席（暴露图少但断联要等）。",
        ],
    }

    report = {
        "title": "博物馆珍品借出：三份到件凭证与值班中断核验教具",
        "date_context": "2026-12-01",
        "implementation": "Python3 标准库；复用 src/framing.py 的 CRC32 分片重组与 SHA256 清单核对",
        "all_checks_passed": all(c["passed"] for c in checks),
        "checks": checks,
        "question_answer": question_answer,
        "cases": case_reports,
        "primary_two_fault_configs": primary_switch,
        "route_b_outage_and_offline_review": outage_demo,
        "policy_versioning": policy_demo,
        "payload_manifest": payload_manifest,
        "artifacts": {
            "report": os.path.join(out_dir, "museum_custody_report.json"),
            "payload_manifest": os.path.join(out_dir, "payload_manifest.json"),
            "payload_dir": os.path.join(out_dir, "payloads"),
        },
    }
    write_json(os.path.join(out_dir, "museum_custody_report.json"), report)
    return report


def _summarize_outage(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("status") == "stale":
        return {"status": "stale", "covered": False, "validation": result.get("validation")}
    return {
        "status": result.get("status", "ok"),
        "outage_group_id": result.get("outage_group_id"),
        "outage_group_name": result.get("outage_group_name"),
        "covered": result.get("covered"),
        "items": {
            iid: {"covered": item.get("covered"), "available_source_ids": item.get("available_source_ids")}
            for iid, item in result.get("items", {}).items()
        },
    }


def _compact_transaction(tx: Dict[str, Any]) -> Dict[str, Any]:
    if not tx.get("issued"):
        return {"issued": False, "rejection": tx.get("rejection")}
    order = tx["order"]
    transfer = tx["transfer"]
    return {
        "issued": True,
        "order_id": order["order_id"],
        "status": order["status"],
        "route": order["route"],
        "policy_version": order["policy_snapshot"]["version"],
        "evidence_result_id": order["evidence_result_id"],
        "evidence_used": order["evidence_used"],
        "transfer": {
            "transfer_id": transfer["transfer_id"],
            "actual_handover": transfer["actual_handover"],
            "items": transfer["items"],
            "custody_signature_valid": transfer["custody_signature_valid"],
            "branch_signature_valid": transfer["branch_signature_valid"],
        },
        "evidence_query_summary": [
            {
                "item_id": q["item_id"],
                "from_where": q["query_answer"]["from_where"],
                "who_verified_complete": q["query_answer"]["who_verified_complete"],
                "recognized_independent_sources": q["recognized_independent_sources"],
                "missing_summary": q["missing_or_incomplete"],
            }
            for q in tx["evidence_query"]["queries"]
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="博物馆珍品借出值班中断核验教具")
    parser.add_argument("--output-dir", default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    report = run_demo(args.output_dir)
    print("== 博物馆珍品借出核验 ==")
    print(f"检查项 {len(report['checks'])} 条，全部通过：{report['all_checks_passed']}")
    print("直接结论：", report["question_answer"]["direct_answer"])
    for key, case in report["cases"].items():
        decision = case["decision"]["can_issue"]
        tx_a = case["transaction_A"]
        tx_b = case["transaction_B"]
        print(
            f"- {key}: 引擎={'可办' if decision else '暂停'} "
            f"路线A={case['route_a']['can_issue']} 实交A={tx_a.get('issued')} "
            f"路线B={case['route_b']['status']} 实交B={tx_b.get('issued')}"
        )
    print("报告已写出 →", report["artifacts"]["report"])
    if not report["all_checks_passed"]:
        for check in report["checks"]:
            if not check["passed"]:
                print("FAILED:", check["name"], check["detail"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
