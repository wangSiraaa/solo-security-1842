"""来源去重、单组中断覆盖、两条核证路线与可兑现交接台账。"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional

try:  # 支持包导入与把包目录加入 sys.path 的直接运行
    from .museum_common import (
        FIXED_NOW,
        CaseSpec,
        PaperDoc,
        Policy,
        sign_object,
        verify_object_signature,
        fingerprint_doc,
    )
    from .museum_scenarios import (
        BORROWER_SIGNER,
        CHECK_SIGNER,
        CUSTODY_SIGNER,
        INQUIRY_SIGNER,
    )
except ImportError:  # pragma: no cover
    from museum_common import (  # type: ignore
        FIXED_NOW,
        CaseSpec,
        PaperDoc,
        Policy,
        sign_object,
        verify_object_signature,
        fingerprint_doc,
    )
    from museum_scenarios import (  # type: ignore
        BORROWER_SIGNER,
        CHECK_SIGNER,
        CUSTODY_SIGNER,
        INQUIRY_SIGNER,
    )

AUTHORIZED_ROLES = {"witness_original", "approved_field_subpage"}
QUERYABLE_ROLES = {
    "witness_original",
    "approved_field_subpage",
    "same_original_transcription",
    "low_privilege_voucher",
}
ROLE_LABELS = {
    "witness_original": "见证原本",
    "approved_field_subpage": "获准字段副页",
    "same_original_transcription": "同一原件转抄页",
    "low_privilege_voucher": "低权限凭件",
    "station_joint_receipt": "站点收验联单",
    "arrival_receipt": "到件回执",
}


class CustodyRejected(RuntimeError):
    pass


def paper_view(doc: PaperDoc) -> Dict[str, Any]:
    data = asdict(doc)
    data["role_label"] = ROLE_LABELS.get(doc.role, doc.role)
    data["signature_valid"] = doc.signature_valid()
    return data


def _assess_doc_under_outage(
    doc: PaperDoc, case: CaseSpec, outage_group_id: Optional[str], item_id: str
) -> Dict[str, Any]:
    blocking: List[str] = []
    signature_ok = doc.signature_valid()
    transport_ok = bool(doc.delivery and doc.delivery.get("usable"))
    if not signature_ok:
        blocking.append("signature_invalid_or_wrong_signer")
    if not transport_ok:
        blocking.append("paper_not_fully_reassembled_or_verified")

    exact_match = True
    expected_mark = case.items[item_id].exact_mark
    actual_mark = doc.fields.get("exact_mark")
    if actual_mark is not None and actual_mark != expected_mark:
        exact_match = False
        blocking.append("exact_object_mark_mismatch")

    control_group = case.box_group.get(doc.box_id) if doc.box_id else None
    physically_present = doc.status == "accepted" and transport_ok
    physically_available = physically_present and (
        outage_group_id is None or control_group != outage_group_id
    )
    if physically_present and not physically_available:
        blocking.append(f"credential_box_group_{control_group}_interrupted")

    root_block: Optional[str] = None
    root_doc_id = doc.root_doc_id
    if doc.depends_on_root and root_doc_id:
        root = next((d for d in case.docs if d.doc_id == root_doc_id), None)
        if root is None:
            root_block = "root_original_not_in_received_case"
            blocking.append(root_block)
        else:
            root_group = case.box_group.get(root.box_id) if root.box_id else None
            root_ok = root.status == "accepted" and root.signature_valid() and bool(
                root.delivery and root.delivery.get("usable")
            )
            if not root_ok:
                root_block = "root_original_not_accepted"
                blocking.append(root_block)
            elif outage_group_id is not None and root_group == outage_group_id:
                root_block = f"root_source_group_{root_group}_interrupted"
                blocking.append(root_block)

    is_authorized = (
        doc.role in AUTHORIZED_ROLES
        and doc.authority == "authorized"
        and doc.protocol_recognized
        and exact_match
    )
    if is_authorized and doc.authority != "authorized":
        blocking.append("not_authorized_authority_level")
    if doc.role == "low_privilege_voucher":
        blocking.append("low_privilege_cannot_serve_as_exact_treasure_witness")

    available_for_coverage = bool(
        is_authorized
        and signature_ok
        and transport_ok
        and exact_match
        and physically_available
        and not root_block
    )
    return {
        "doc_id": doc.doc_id,
        "role": doc.role,
        "role_label": ROLE_LABELS.get(doc.role, doc.role),
        "source_id": doc.source_id,
        "item_ids": list(doc.item_ids),
        "signer_id": doc.signer_id,
        "required_signer_id": doc.required_signer_id,
        "origin_station_id": doc.station_id,
        "box_id": doc.box_id,
        "control_group_id": control_group,
        "authority": doc.authority,
        "signature_valid": signature_ok,
        "transport_usable": transport_ok,
        "exact_mark_match": exact_match,
        "is_authorized_witness": is_authorized,
        "artifact_present_and_accessible": physically_available,
        "root_doc_id": root_doc_id,
        "root_block": root_block,
        "available_for_coverage": available_for_coverage,
        "blocking_reasons": blocking,
    }


def _evaluate_outage(case: CaseSpec, outage_group_id: Optional[str]) -> Dict[str, Any]:
    group = next((g for g in case.groups if g.group_id == outage_group_id), None)
    item_results: Dict[str, Dict[str, Any]] = {}
    covered_all = True

    for item_id in case.item_ids:
        candidates = [
            _assess_doc_under_outage(d, case, outage_group_id, item_id)
            for d in case.docs
            if item_id in d.item_ids
        ]
        available_sources = sorted(
            {c["source_id"] for c in candidates if c["available_for_coverage"]}
        )
        residual_authorities = sorted(
            {
                c["authority"]
                for c in candidates
                if not c["is_authorized_witness"] and c["artifact_present_and_accessible"]
            }
        )
        covered = len(available_sources) >= 1
        covered_all = covered_all and covered
        reasons: List[str] = []
        if not covered:
            if any(c["authority"] == "low" and c["artifact_present_and_accessible"] for c in candidates):
                reasons.append("after_outage_only_low_privilege_credentials_remain")
            if any(c["root_block"] for c in candidates):
                reasons.append("all_recognized_subpages_trace_to_unavailable_root")
            if not candidates:
                reasons.append("no_document_registered_for_item")
            if any(c["blocking_reasons"] for c in candidates):
                reasons.append("no_authorized_available_source")
        item_results[item_id] = {
            "item_id": item_id,
            "item_name": case.items[item_id].name,
            "exact_mark": case.items[item_id].exact_mark,
            "covered": covered,
            "available_source_ids": available_sources,
            "candidate_count": len(candidates),
            "authorized_candidate_count": sum(1 for c in candidates if c["is_authorized_witness"]),
            "residual_authorities": residual_authorities,
            "reasons": reasons,
            "candidates": candidates,
        }

    return {
        "outage_group_id": outage_group_id,
        "outage_group_name": group.name if group else "无中断（正常态）",
        "config_revision": case.config_revision,
        "covered": covered_all,
        "items": item_results,
    }


def source_lineage(case: CaseSpec) -> List[Dict[str, Any]]:
    groups: Dict[str, List[PaperDoc]] = {}
    for doc in case.docs:
        groups.setdefault(doc.source_id, []).append(doc)
    result = []
    for source_id, docs in sorted(groups.items()):
        roots = [d for d in docs if d.role == "witness_original" or not d.root_doc_id]
        result.append(
            {
                "source_id": source_id,
                "root_doc_id": roots[0].doc_id if roots else docs[0].root_doc_id,
                "origin_station_id": docs[0].station_id,
                "original_signer_id": docs[0].root_signer_id or docs[0].signer_id,
                "page_count": len(docs),
                "doc_ids": [d.doc_id for d in docs],
                "roles": sorted({d.role for d in docs}),
                "counts_as_one_source": True,
            }
        )
    return result


def evaluate_coverage(case: CaseSpec) -> Dict[str, Any]:
    normal = _evaluate_outage(case, None)
    outages = {
        g.group_id: _evaluate_outage(case, g.group_id)
        for g in case.groups
        if g.active
    }
    failed_groups = [gid for gid, res in outages.items() if not res["covered"]]
    ever_uncovered: List[str] = []
    for scope in [normal, *outages.values()]:
        for item_id, item in scope["items"].items():
            if not item["covered"] and item_id not in ever_uncovered:
                ever_uncovered.append(item_id)

    accepted_authorized = [
        d
        for d in case.docs
        if d.status == "accepted" and d.role in AUTHORIZED_ROLES and d.authority == "authorized"
    ]
    return {
        "case_id": case.case_id,
        "config_revision": case.config_revision,
        "normal": normal,
        "single_group_outages": outages,
        "can_issue": normal["covered"] and not failed_groups,
        "failed_outage_groups": failed_groups,
        "ever_uncovered_items": ever_uncovered,
        "source_lineage": source_lineage(case),
        "independent_source_count": len({d.source_id for d in accepted_authorized}),
        "document_count": len(case.docs),
        "arrival_receipt_count": len(case.arrival_receipts),
        "rule": "任意一个当班共用钥匙安排组中断后，每种指定物件仍至少有一份可追溯、授权且可用的见证。",
    }


def evaluate_policy(case: CaseSpec, policy: Optional[Policy] = None) -> Dict[str, Any]:
    p = policy or case.policy
    blocked = []
    for item_id in case.item_ids:
        item = case.items[item_id]
        if not p.allows(item):
            blocked.append(
                {
                    "item_id": item_id,
                    "item_name": item.name,
                    "category": item.category,
                    "reason": f"POLICY {p.policy_id} v{p.version} 限制类别 {item.category}",
                }
            )
    return {"policy": p.snapshot(), "allowed": not blocked, "blocked_items": blocked}


def evaluate_case_decision(case: CaseSpec, policy: Optional[Policy] = None) -> Dict[str, Any]:
    coverage = evaluate_coverage(case)
    policy_check = evaluate_policy(case, policy)
    return {
        "case_id": case.case_id,
        "coverage_can_issue": coverage["can_issue"],
        "policy_allowed": policy_check["allowed"],
        "can_issue": coverage["can_issue"] and policy_check["allowed"],
        "coverage": coverage,
        "policy_check": policy_check,
    }


# ---------------- 路线 A：提前编制的轻量副页 ----------------


def compile_subpage_set(case: CaseSpec, version: str = "v1") -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    fingerprints: Dict[str, str] = {}
    for doc in case.docs:
        if doc.role != "witness_original" or doc.status != "accepted":
            continue
        group = next((g for g in case.groups if doc.box_id and doc.box_id in g.box_ids), None)
        entry = {
            "subpage_id": f"LIGHT-{doc.doc_id}",
            "item_ids": list(doc.item_ids),
            "source_id": doc.source_id,
            "root_doc_id": doc.doc_id,
            "root_fingerprint": fingerprint_doc(doc),
            "origin_station_id": doc.station_id,
            "origin_signer_id": doc.signer_id,
            "box_id": doc.box_id,
            "required_group_ids": [group.group_id] if group else [],
            "required_person_ids": list(group.person_ids) if group else [],
            "shared_key_id": group.shared_key_id if group else None,
            "allowed_fields": list(doc.allowed_fields),
            "basis_credential_id": doc.verifications[-1]["credential_id"] if doc.verifications else None,
            "custodian_checked_item_ids": list(doc.custodian_checked_item_ids or doc.item_ids),
        }
        entries.append(entry)
        fingerprints[doc.source_id] = entry["root_fingerprint"]

    payload = {
        "set_id": f"SUBSET-{case.case_id}",
        "version": version,
        "revision": case.config_revision,
        "compiled_at": FIXED_NOW,
        "compiled_by": "OFFLINE-SUBPAGE-DESK-LU",
        "source_fingerprints": fingerprints,
        "entries": entries,
        "purpose": "把可采原件出处与取用时必须在岗的人员编成轻量副页，支持反复局部核查。",
    }
    payload["signature"] = sign_object({k: v for k, v in payload.items() if k != "signature"}, "OFFLINE-SUBPAGE-DESK-LU")
    return payload


def validate_subpage_set(case: CaseSpec, sub_set: Dict[str, Any]) -> Dict[str, Any]:
    payload_for_sig = {k: v for k, v in sub_set.items() if k != "signature"}
    signature_ok = verify_object_signature(
        payload_for_sig, "OFFLINE-SUBPAGE-DESK-LU", sub_set.get("signature")
    )
    revision_ok = sub_set.get("revision") == case.config_revision
    fingerprint_ok = True
    mismatches = []
    by_source = {d.source_id: d for d in case.docs if d.role == "witness_original"}
    for source_id, fp in sub_set.get("source_fingerprints", {}).items():
        root = by_source.get(source_id)
        if root is None or fingerprint_doc(root) != fp:
            fingerprint_ok = False
            mismatches.append(source_id)
    return {
        "signature_valid": signature_ok,
        "revision_current": revision_ok,
        "fingerprints_current": fingerprint_ok,
        "mismatched_sources": mismatches,
        "usable": signature_ok and revision_ok and fingerprint_ok,
        "stale_reason": None
        if signature_ok and revision_ok and fingerprint_ok
        else "SUBPAGE_REVISION_OR_SOURCE_FINGERPRINT_STALE",
    }


def check_subpage_outage(case: CaseSpec, sub_set: Dict[str, Any], outage_group_id: Optional[str]) -> Dict[str, Any]:
    validation = validate_subpage_set(case, sub_set)
    if not validation["usable"]:
        return {"status": "stale", "validation": validation, "covered": False, "items": {}}

    group = next((g for g in case.groups if g.group_id == outage_group_id), None)
    items: Dict[str, Any] = {}
    all_covered = True
    for item_id in case.item_ids:
        available_sources = []
        entry_views = []
        for entry in sub_set["entries"]:
            if item_id not in entry["item_ids"]:
                continue
            blocked = []
            root = next((d for d in case.docs if d.doc_id == entry["root_doc_id"]), None)
            if root is None or root.status != "accepted":
                blocked.append("root_not_accepted")
            if outage_group_id is not None and outage_group_id in entry["required_group_ids"]:
                blocked.append(f"required_group_{outage_group_id}_interrupted")
            if outage_group_id is not None and group and outage_group_id in group.group_id:
                pass
            view = {
                "subpage_id": entry["subpage_id"],
                "source_id": entry["source_id"],
                "root_doc_id": entry["root_doc_id"],
                "required_group_ids": entry["required_group_ids"],
                "required_person_ids": entry["required_person_ids"],
                "available": not blocked,
                "blocking_reasons": blocked,
            }
            entry_views.append(view)
            if not blocked:
                available_sources.append(entry["source_id"])
        covered = bool(available_sources)
        all_covered = all_covered and covered
        items[item_id] = {
            "covered": covered,
            "available_source_ids": sorted(set(available_sources)),
            "entries": entry_views,
        }
    return {
        "status": "ok",
        "validation": validation,
        "outage_group_id": outage_group_id,
        "outage_group_name": group.name if group else "无中断（正常态）",
        "covered": all_covered,
        "items": items,
    }


def run_route_a(case: CaseSpec, sub_set: Optional[Dict[str, Any]] = None, version: str = "v1") -> Dict[str, Any]:
    own_set = sub_set is None
    if sub_set is None:
        sub_set = compile_subpage_set(case, version=version)
    normal = check_subpage_outage(case, sub_set, None)
    outages = {g.group_id: check_subpage_outage(case, sub_set, g.group_id) for g in case.groups if g.active}
    stale = normal.get("status") == "stale" or any(r.get("status") == "stale" for r in outages.values())
    can_issue = (not stale) and normal["covered"] and all(r["covered"] for r in outages.values())
    certificate_payload = {
        "result_id": f"ROUTEA-{case.case_id}-{sub_set['version']}",
        "route": "precompiled_lightweight_subpages",
        "case_id": case.case_id,
        "batch_id": case.batch_id,
        "subpage_set_id": sub_set["set_id"],
        "subpage_version": sub_set["version"],
        "dependency_revision": sub_set["revision"],
        "can_issue": can_issue,
        "stale": stale,
        "normal_covered": normal.get("covered"),
        "outage_results": {
            gid: {"covered": r.get("covered"), "status": r.get("status")} for gid, r in outages.items()
        },
        "signer_id": "OFFLINE-SUBPAGE-DESK-LU",
        "issued_at": FIXED_NOW,
    }
    certificate_payload["signature"] = sign_object(
        {k: v for k, v in certificate_payload.items() if k != "signature"},
        certificate_payload["signer_id"],
    )
    return {
        "route": "A_precompiled_subpages",
        "subpage_set": sub_set,
        "normal_check": normal,
        "outage_checks": outages,
        "can_issue": can_issue,
        "stale": stale,
        "certificate": certificate_payload,
        "compiled_here": own_set,
    }


# ---------------- 路线 B：向专门核件席实时询证 ----------------


class LiveInquiryDesk:
    def __init__(self, network_up: bool = True, signer_id: str = INQUIRY_SIGNER):
        self.network_up = network_up
        self.signer_id = signer_id
        self.requests: Dict[str, Dict[str, Any]] = {}
        self.certificates: Dict[str, Dict[str, Any]] = {}

    def set_network(self, network_up: bool) -> None:
        self.network_up = network_up

    def submit_inquiry(self, case: CaseSpec, request_id: str) -> Dict[str, Any]:
        request = {
            "request_id": request_id,
            "case_id": case.case_id,
            "batch_id": case.batch_id,
            "item_ids": list(case.item_ids),
            "crew_config_revision": case.config_revision,
            "submitted_at": FIXED_NOW,
            "status": "queued",
            "channel": "offline_teaching_link",
        }
        self.requests[request_id] = request
        if not self.network_up:
            request["status"] = "waiting_network"
            request["error"] = "VERIFICATION_DESK_UNREACHABLE"
            request["wait_action"] = "未提前备好的询单在核件席断联时只能等待；本地旧单仍可复查。"
            return {"status": "waiting_network", "request": request}

        coverage = evaluate_coverage(case)
        group_clearance = []
        for gid, res in coverage["single_group_outages"].items():
            group_clearance.append(
                {
                    "group_id": gid,
                    "group_name": res["outage_group_name"],
                    "safe": res["covered"],
                    "item_coverage": {iid: item["covered"] for iid, item in res["items"].items()},
                }
            )
        cert_payload = {
            "certificate_id": f"CLEAR-{request_id}",
            "request_id": request_id,
            "route": "B_live_verification_inquiry",
            "case_id": case.case_id,
            "batch_id": case.batch_id,
            "item_ids": list(case.item_ids),
            "crew_config_revision": case.config_revision,
            "shift_sheet_id": case.shift_sheet["sheet_id"] if case.shift_sheet else None,
            "all_single_group_outage_clearance": group_clearance,
            "normal_covered": coverage["normal"]["covered"],
            "evidence_can_issue": coverage["can_issue"],
            "failed_outage_groups": coverage["failed_outage_groups"],
            "used_evidence_ids": [
                d.doc_id
                for d in case.docs
                if d.status == "accepted" and d.role in AUTHORIZED_ROLES
            ],
            "signer_id": self.signer_id,
            "issued_at": FIXED_NOW,
            "trust_note": "核件席核验原凭联与当班验全凭单后，只签本次物件和现场班组的所有单组失效结果。",
        }
        cert_payload["signature"] = sign_object(
            {k: v for k, v in cert_payload.items() if k != "signature"}, self.signer_id
        )
        self.certificates[cert_payload["certificate_id"]] = cert_payload
        request["status"] = "certified"
        request["certificate_id"] = cert_payload["certificate_id"]
        return {"status": "certified", "certificate": cert_payload, "coverage": coverage}

    def verify_certificate(self, cert: Dict[str, Any]) -> bool:
        return verify_object_signature(
            {k: v for k, v in cert.items() if k != "signature"}, cert.get("signer_id"), cert.get("signature")
        )


# ---------------- 保管处交接台账：实际移交与证据使用 ----------------


class CustodyLedger:
    def __init__(self, items: Dict[str, Any], custody_signer: str = CUSTODY_SIGNER,
                 borrower_signer: str = BORROWER_SIGNER):
        self.items = {
            item_id: {"item": item, "state": "in_custody"} for item_id, item in items.items()
        }
        self.orders: Dict[str, Dict[str, Any]] = {}
        self.evidence_usage: List[Dict[str, Any]] = []
        self.transfers: List[Dict[str, Any]] = []
        self.custody_signer = custody_signer
        self.borrower_signer = borrower_signer

    def _evidence_selection(self, case: CaseSpec) -> List[Dict[str, Any]]:
        selected = []
        for item_id in case.item_ids:
            candidates = [
                d
                for d in case.docs
                if item_id in d.item_ids and d.status == "accepted" and d.role in AUTHORIZED_ROLES
                and d.authority == "authorized" and d.signature_valid()
            ]
            candidates.sort(key=lambda d: (d.station_id != "E-HALL", d.doc_id))
            primary = candidates[0] if candidates else None
            for doc in candidates:
                selected.append(
                    {
                        "item_id": item_id,
                        "doc_id": doc.doc_id,
                        "source_id": doc.source_id,
                        "role": doc.role,
                        "origin_station_id": doc.station_id,
                        "signer_id": doc.signer_id,
                        "verification_credential_id": doc.verifications[-1]["credential_id"] if doc.verifications else None,
                        "usage_role": "primary_transfer_witness" if primary is doc else "redundancy_coverage_check",
                    }
                )
        return selected

    def issue_order(
        self,
        case: CaseSpec,
        route_name: str,
        evidence_result: Dict[str, Any],
        policy: Optional[Policy] = None,
        order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if route_name == "A":
            evidence_ok = bool(evidence_result.get("can_issue"))
            evidence_ref = evidence_result.get("certificate", {}).get("result_id")
            route_artifact = evidence_result.get("certificate")
        else:
            cert = evidence_result.get("certificate") if "certificate" in evidence_result else evidence_result
            evidence_ok = bool(cert and cert.get("evidence_can_issue"))
            evidence_ref = cert.get("certificate_id") if cert else None
            route_artifact = cert

        if not evidence_ok:
            raise CustodyRejected("核证结果未满足任意单组中断后的授权见证覆盖，不得签交接单。")
        policy_check = evaluate_policy(case, policy)
        if not policy_check["allowed"]:
            raise CustodyRejected("；".join(b["reason"] for b in policy_check["blocked_items"]))

        for item_id in case.item_ids:
            if self.items[item_id]["state"] not in {"in_custody", "returned"}:
                raise CustodyRejected(f"物件 {item_id} 当前状态为 {self.items[item_id]['state']}，不能重复签发。")

        order_id = order_id or f"HO-{case.case_id}-{len(self.orders) + 1:03d}"
        if order_id in self.orders:
            raise CustodyRejected(f"交接单 {order_id} 已存在")
        selected = self._evidence_selection(case)
        order = {
            "order_id": order_id,
            "batch_id": case.batch_id,
            "case_id": case.case_id,
            "item_ids": list(case.item_ids),
            "route": route_name,
            "evidence_result_id": evidence_ref,
            "route_certificate_signature_valid": True,
            "policy_snapshot": policy_check["policy"],
            "issued_by": self.custody_signer,
            "issued_at": FIXED_NOW,
            "status": "issued",
            "evidence_used": selected,
            "transfer": None,
            "order_rule": "本单只按签发时快照的政策与证据图兑现；后续新政策不得回溯修改本单。",
        }
        self.orders[order_id] = order
        for item_id in case.item_ids:
            self.items[item_id]["state"] = "reserved"
        for row in selected:
            self.evidence_usage.append({"order_id": order_id, "used_at": FIXED_NOW, **row})
        return order

    def execute_transfer(self, order_id: str) -> Dict[str, Any]:
        order = self.orders.get(order_id)
        if not order:
            raise CustodyRejected(f"交接单不存在：{order_id}")
        if order["status"] != "issued":
            raise CustodyRejected(f"交接单 {order_id} 状态为 {order['status']}，不能再次移交。")

        transfer_id = f"TR-{order_id}"
        custody_confirm = {
            "transfer_id": transfer_id,
            "order_id": order_id,
            "party": "CUSTODY-OFFICE",
            "signer_id": self.custody_signer,
            "item_ids": list(order["item_ids"]),
            "confirmed_at": FIXED_NOW,
            "action": "保管处已点交物件并核对凭据编号",
        }
        custody_confirm["signature"] = sign_object(
            {k: v for k, v in custody_confirm.items() if k != "signature"}, self.custody_signer
        )
        branch_accept = {
            "transfer_id": transfer_id,
            "order_id": order_id,
            "party": "BRANCH-BORROWER",
            "signer_id": self.borrower_signer,
            "item_ids": list(order["item_ids"]),
            "accepted_at": FIXED_NOW,
            "action": "分馆已实际接收一套珍品并确认物件标记",
        }
        branch_accept["signature"] = sign_object(
            {k: v for k, v in branch_accept.items() if k != "signature"}, self.borrower_signer
        )
        transfer = {
            "transfer_id": transfer_id,
            "order_id": order_id,
            "actual_handover": True,
            "items": [
                {
                    "item_id": item_id,
                    "item_name": self.items[item_id]["item"].name,
                    "exact_mark": self.items[item_id]["item"].exact_mark,
                    "from_state": "reserved",
                    "to_state": "handed_over",
                }
                for item_id in order["item_ids"]
            ],
            "custody_confirmation": custody_confirm,
            "branch_acceptance": branch_accept,
            "custody_signature_valid": verify_object_signature(
                {k: v for k, v in custody_confirm.items() if k != "signature"},
                self.custody_signer,
                custody_confirm["signature"],
            ),
            "branch_signature_valid": verify_object_signature(
                {k: v for k, v in branch_accept.items() if k != "signature"},
                self.borrower_signer,
                branch_accept["signature"],
            ),
        }
        order["status"] = "fulfilled"
        order["transfer"] = transfer
        for item_id in order["item_ids"]:
            self.items[item_id]["state"] = "handed_over"
        self.transfers.append(transfer)
        return transfer

    def query_order(self, order_id: str) -> Dict[str, Any]:
        order = self.orders.get(order_id)
        if not order:
            raise CustodyRejected(f"交接单不存在：{order_id}")
        return {
            "order": order,
            "item_states": {iid: self.items[iid]["state"] for iid in order["item_ids"]},
            "usage_rows": [u for u in self.evidence_usage if u["order_id"] == order_id],
        }


def query_case(case: CaseSpec, item_id: Optional[str] = None) -> Dict[str, Any]:
    item_ids = [item_id] if item_id else list(case.item_ids)
    queries = []
    missing_summary = []
    for iid in item_ids:
        item = case.items[iid]
        docs = [d for d in case.docs if iid in d.item_ids and d.role in QUERYABLE_ROLES]
        joint = [j for j in case.joint_receipts if iid in j.item_ids]
        source_ids = sorted(
            {
                d.source_id
                for d in docs
                if d.status == "accepted" and d.role in AUTHORIZED_ROLES and d.authority == "authorized"
            }
        )
        missing_docs = [
            {
                "doc_id": d.doc_id,
                "role": d.role,
                "reason": "传输未完整收验或签名/摘要未过",
                "delivery": d.delivery,
            }
            for d in docs
            if d.status != "accepted"
        ]
        if not source_ids:
            missing_summary.append(f"{iid}: 没有可查询的授权原本/副页来源")
        if missing_docs:
            missing_summary.extend(f"{iid}: 缺件/未齐 {m['doc_id']}" for m in missing_docs)
        queries.append(
            {
                "item_id": iid,
                "item_name": item.name,
                "exact_mark": item.exact_mark,
                "origin_and_verification": [paper_view(d) for d in docs],
                "station_joint_receipts": [paper_view(j) for j in joint],
                "recognized_independent_sources": source_ids,
                "missing_or_incomplete": missing_docs,
                "query_answer": {
                    "from_where": sorted({d.station_id for d in docs}),
                    "who_verified_complete": sorted(
                        {v["verifier_id"] for d in docs for v in d.verifications}
                    ),
                    "corresponds_to_item": iid,
                    "recognized_originals_and_subpages": [
                        d.doc_id for d in docs if d.role in AUTHORIZED_ROLES
                    ],
                },
            }
        )
    return {"case_id": case.case_id, "queries": queries, "missing_summary": missing_summary}


OFFLINE_POSSESSION_STATION = "CHECK-DESK"


def admit_possession_receipt(
    receipt: PaperDoc,
    case: Optional[CaseSpec] = None,
    allowed_station_ids: Optional[set[str]] = None,
) -> Dict[str, Any]:
    """离线验件席信任边界：只收本站获准递出、且能回溯验成凭据的持件联单。"""
    allowed = allowed_station_ids or {OFFLINE_POSSESSION_STATION}
    reasons: List[str] = []
    if receipt.role != "station_joint_receipt":
        reasons.append("not_station_possession_joint_receipt")
    if receipt.station_id not in allowed:
        reasons.append(f"station_{receipt.station_id}_not_authorized_to_dispatch")
    if not receipt.signature_valid():
        reasons.append("joint_receipt_signature_invalid_or_wrong_signer")
    credential_id = receipt.fields.get("verified_credential_id")
    based_on = receipt.fields.get("based_on_doc_id")
    if not credential_id:
        reasons.append("missing_verified_credential_id")
    if not based_on:
        reasons.append("missing_based_on_doc_id")
    if case is not None and based_on:
        base = next((d for d in case.docs if d.doc_id == based_on), None)
        if base is None:
            reasons.append("based_on_doc_not_found")
        elif not any(v.get("credential_id") == credential_id for v in base.verifications):
            reasons.append("verified_credential_does_not_match_base_doc")
    return {
        "receipt_id": receipt.doc_id,
        "station_id": receipt.station_id,
        "admitted": not reasons,
        "reasons": reasons,
        "verified_credential_id": credential_id,
        "based_on_doc_id": based_on,
    }


def audit_offline_possession_receipts(case: CaseSpec) -> List[Dict[str, Any]]:
    return [admit_possession_receipt(receipt, case) for receipt in case.joint_receipts]
