"""通用数据模型、教学签名与既有分片重组/摘要核对桥接。

这里的签名是离线教学用 HMAC-SHA256，只用于表达“每份纸件必须由登记的
原签发人签署”这一角色约束；它不是真实博物馆密码系统。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from framing import ReassemblyBuffer, crc32_hex, fragment, sha256_hex, verify_manifest  # noqa: E402

TEACHING_KEY_PREFIX = "museum-custody-offline-teaching-v1"
FIXED_NOW = "2026-12-01T10:00:00+08:00"


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_object(obj: Any, signer_id: str) -> str:
    """用签发人登记的教学密钥对规范 JSON 做 HMAC-SHA256。"""
    key = f"{TEACHING_KEY_PREFIX}:{signer_id}".encode("utf-8")
    return hmac.new(key, canonical_bytes(obj), hashlib.sha256).hexdigest()


def verify_object_signature(obj: Any, signer_id: str, signature: Optional[str]) -> bool:
    if not signature:
        return False
    expected = sign_object(obj, signer_id)
    return hmac.compare_digest(expected, signature)


def write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)


@dataclass(frozen=True)
class Item:
    item_id: str
    name: str
    category: str
    exact_mark: str
    description: str


@dataclass
class Policy:
    policy_id: str
    version: int
    effective_at: str
    allowed_categories: List[str]
    restricted_categories: List[str] = field(default_factory=list)
    departed_person_id: Optional[str] = None
    note: str = ""

    def allows(self, item: Item) -> bool:
        return item.category not in self.restricted_categories and item.category in self.allowed_categories

    def snapshot(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ArrangementGroup:
    """当班共用钥匙的安排组：一组席位/人共享钥匙并控制若干凭据箱。"""

    group_id: str
    name: str
    shared_key_id: str
    seat_ids: List[str]
    person_ids: List[str]
    box_ids: List[str]
    config_revision: str
    active: bool = True


@dataclass
class PaperDoc:
    """一份纸件的教学数字投影。

    role 决定证据地位：
    - witness_original：原签发人签署的见证原本；
    - approved_field_subpage：稿约认可、只含获准字段的副页；
    - same_original_transcription：同一原件的转抄页，不另算来源；
    - low_privilege_voucher：低权限凭件，可查询但不能支撑珍品交接；
    - station_joint_receipt：站点完整收验后签出的“确有此件”联单；
    - arrival_receipt：到件/运输回执，不是独立授权见证。
    """

    doc_id: str
    role: str
    title: str
    item_ids: List[str]
    signer_id: str
    station_id: str
    issued_at: str
    source_id: str
    fields: Dict[str, Any] = field(default_factory=dict)
    required_signer_id: Optional[str] = None
    root_doc_id: Optional[str] = None
    root_signer_id: Optional[str] = None
    allowed_fields: List[str] = field(default_factory=list)
    basis_credential_id: Optional[str] = None
    custodian_checked_item_ids: List[str] = field(default_factory=list)
    box_id: Optional[str] = None
    authority: str = "authorized"  # authorized | low | receipt | transport
    protocol_recognized: bool = True
    depends_on_root: bool = True
    signature: Optional[str] = None
    status: str = "declared"  # declared | accepted | incomplete | rejected
    delivery: Optional[Dict[str, Any]] = None
    verifications: List[Dict[str, Any]] = field(default_factory=list)

    SIGNED_KEYS = (
        "doc_id",
        "role",
        "title",
        "item_ids",
        "signer_id",
        "station_id",
        "issued_at",
        "source_id",
        "fields",
        "required_signer_id",
        "root_doc_id",
        "root_signer_id",
        "allowed_fields",
        "basis_credential_id",
        "custodian_checked_item_ids",
        "box_id",
        "authority",
        "protocol_recognized",
        "depends_on_root",
    )

    def signed_payload(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in self.SIGNED_KEYS}

    def sign(self) -> "PaperDoc":
        self.signature = sign_object(self.signed_payload(), self.signer_id)
        return self

    def signature_valid(self) -> bool:
        required = self.required_signer_id or self.signer_id
        return (
            self.signer_id == required
            and verify_object_signature(self.signed_payload(), self.signer_id, self.signature)
        )


@dataclass
class CaseSpec:
    case_id: str
    title: str
    batch_id: str
    item_ids: List[str]
    items: Dict[str, Item]
    docs: List[PaperDoc]
    groups: List[ArrangementGroup]
    box_group: Dict[str, str]
    policy: Policy
    config_revision: str
    expected_decision: str  # ISSUE | BLOCK
    expected_failed_groups: List[str] = field(default_factory=list)
    expected_uncovered_items: List[str] = field(default_factory=list)
    delivery_plans: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    arrival_receipts: List[Dict[str, Any]] = field(default_factory=list)
    joint_receipts: List[PaperDoc] = field(default_factory=list)
    shift_sheet: Optional[Dict[str, Any]] = None
    note: str = ""


def make_paper(**kwargs: Any) -> PaperDoc:
    return PaperDoc(**kwargs).sign()


def transport_document(
    doc: PaperDoc,
    chunk_size: int = 48,
    drop_seqs: Optional[List[int]] = None,
    drop_last: bool = False,
    corrupt_seqs: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """把纸件签名信封分片，经既有 ReassemblyBuffer 乱序/丢片模拟收验。"""
    envelope = {
        "kind": "museum-paper-envelope-v1",
        "payload": doc.signed_payload(),
        "signature": doc.signature,
    }
    blob = canonical_bytes(envelope)
    expected_sha = sha256_hex(blob)
    frames = fragment(f"MUS-{doc.doc_id}", blob, chunk_size, doc.station_id, "MUSEUM-CHECK-DESK")
    for frame in frames:
        frame.crc = crc32_hex(frame.payload)

    drops = set(drop_seqs or [])
    corrupt = set(corrupt_seqs or [])
    if drop_last and frames:
        drops.add(frames[-1].seq)

    buf = ReassemblyBuffer(stream=f"MUS-{doc.doc_id}")
    delivered_frames = 0
    for frame in frames:
        if frame.seq in drops:
            continue
        if frame.seq in corrupt:
            frame.payload = frame.payload + b"X"
        buf.push(frame)
        delivered_frames += 1

    reassembled = buf.reassemble()
    complete = buf.is_complete() and reassembled is not None
    decoded_ok = False
    signature_ok = False
    manifest_ok = False
    decoded_payload: Optional[Dict[str, Any]] = None
    if complete and reassembled is not None:
        manifest_ok = verify_manifest(reassembled, expected_sha)
        try:
            decoded = json.loads(reassembled.decode("utf-8"))
            decoded_payload = decoded["payload"]
            signature_ok = verify_object_signature(
                decoded_payload, decoded_payload["signer_id"], decoded.get("signature")
            )
            decoded_ok = decoded["kind"] == "museum-paper-envelope-v1"
        except Exception:
            decoded_ok = False

    result = {
        "doc_id": doc.doc_id,
        "frame_count": len(frames),
        "delivered_frame_count": delivered_frames,
        "dropped_seqs": sorted(drops),
        "corrupt_seqs": sorted(corrupt),
        "crc_failures": buf.crc_failures,
        "complete": complete,
        "sha256": expected_sha,
        "manifest_verified": manifest_ok,
        "decoded": decoded_ok,
        "signature_valid": signature_ok,
        "usable": complete and manifest_ok and decoded_ok and signature_ok,
    }
    doc.delivery = result
    if result["usable"]:
        doc.status = "accepted"
    else:
        doc.status = "incomplete"
    return result


def inspect_document(case_id: str, doc: PaperDoc, verifier_id: str = "CHECK-VERIFIER-LU") -> str:
    """完整收验后登记本台验成的凭据编号。"""
    if not doc.delivery or not doc.delivery.get("usable"):
        raise ValueError(f"{doc.doc_id} 未完整收验，不能登记验成凭据")
    credential_id = f"VC-{case_id}-{doc.doc_id}-{len(doc.verifications) + 1:02d}"
    record = {
        "credential_id": credential_id,
        "station_id": "CHECK-DESK",
        "verifier_id": verifier_id,
        "verified_at": FIXED_NOW,
        "complete_receipt": True,
        "sha256": doc.delivery["sha256"],
        "signature_valid": True,
        "corresponds_item_ids": list(doc.item_ids),
    }
    doc.verifications.append(record)
    return credential_id


def fingerprint_doc(doc: PaperDoc) -> str:
    return sha256_hex(canonical_bytes(doc.signed_payload()))
