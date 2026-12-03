"""모델 쓰기: 계획 → 승인 → 백업 → 적용 → 재확인. 복원도 같은 절차를 쓴다.

대상: /db/EIGV (고유치 조건), /db/SPFC (스펙트럼 함수), /db/SPLC (스펙트럼 하중케이스)

- 계획: 원하는 레코드와 현재 모델을 비교해 바뀌는 항목만 작업 목록으로 만든다. 같으면 건너뛴다.
- 백업: 적용 직전에 세 엔드포인트의 현재 응답 원문을 run 폴더 backup.json 에 저장한다.
- 적용: 같은 이름의 레코드가 있으면 그 ID 로 PUT, 없으면 새 ID 로 POST. 순서 EIGV → SPFC → SPLC
  (하중케이스가 스펙트럼 함수 이름을 참조하므로).
- 재확인: 다시 GET 해서 모든 필드가 계획과 같은지 비교한다.
- 복원: backup.json 의 레코드를 원하는 상태로 삼아 같은 절차로 되돌린다.
  적용 때 새로 만든 레코드는 삭제 API 가 아직 검증되지 않아 목록만 보고한다.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError
from lcs.midas.services import connection
from lcs.midas.services.analysis import PLAN_VALID_MINUTES, PlanError

TARGETS = [("/db/EIGV", "EIGV"), ("/db/SPFC", "SPFC"), ("/db/SPLC", "SPLC")]
FLOAT_TOL = 1e-9


def _read_current(client: MidasClient) -> dict:
    raw = {}
    for path, key in TARGETS:
        try:
            raw[key] = client.get(path)
        except LcsError as e:
            raw[key] = {"_error": e.code}
    return raw


def _records(raw: dict, key: str) -> dict:
    return connection._records(raw.get(key) or {}, key)


def _fp(raw: dict) -> str:
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def same(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) <= FLOAT_TOL * max(1.0, abs(a), abs(b))
    return a == b


def _changed_fields(before: dict | None, after: dict) -> list[str]:
    if before is None:
        return sorted(after.keys())
    keys = set(before) | set(after)
    return sorted(k for k in keys if not same(before.get(k), after.get(k)))


def build_ops(current: dict, desired: dict) -> list[dict]:
    """desired = {"EIGV": rec|None, "SPFC": [rec..], "SPLC": [rec..]}"""
    ops = []
    if desired.get("EIGV"):
        cur = _records(current, "EIGV")
        cid, crec = next(iter(cur.items()), ("1", None))
        after = desired["EIGV"]
        fields = _changed_fields(crec, after)
        if fields:
            ops.append({"key": "EIGV", "path": "/db/EIGV", "method": "PUT" if crec else "POST", "id": cid,
                        "name": f"{after.get('TYPE')} {after.get('iFREQ')}개", "before": crec, "after": after,
                        "changed_fields": fields})
    for key in ("SPFC", "SPLC"):
        cur = _records(current, key)
        by_name = {r.get("NAME"): (i, r) for i, r in cur.items()}
        next_id = max([int(i) for i in cur if str(i).isdigit()] + [0]) + 1
        for after in desired.get(key) or []:
            if after["NAME"] in by_name:
                rid, crec = by_name[after["NAME"]]
                fields = _changed_fields(crec, after)
                if fields:
                    ops.append({"key": key, "path": f"/db/{key}", "method": "PUT", "id": rid, "name": after["NAME"],
                                "before": crec, "after": after, "changed_fields": fields})
            else:
                ops.append({"key": key, "path": f"/db/{key}", "method": "POST", "id": str(next_id),
                            "name": after["NAME"], "before": None, "after": after, "changed_fields": ["(신규)"]})
                next_id += 1
    return ops


def _op_summary(op: dict) -> dict:
    s = {"target": op["key"], "action": "수정" if op["method"] == "PUT" else "생성", "id": op["id"],
         "name": op["name"], "changed_fields": op["changed_fields"]}
    if op["before"] is not None:
        diffs = {}
        for f in op["changed_fields"][:12]:
            b, a = op["before"].get(f), op["after"].get(f)
            if f == "aUSEMODE":
                b = [i + 1 for i, u in enumerate(b or []) if u.get("bUSE")]
                a = [i + 1 for i, u in enumerate(a or []) if u.get("bUSE")]
                f = "사용 모드"
            elif f == "aFUNC":
                b, a = f"{len(b or [])}점", f"{len(a or [])}점"
            diffs[f] = {"현재": b, "변경": a}
        s["diffs"] = diffs
    return s


def make_plan(client: MidasClient, log: RunLog, desired: dict, source: dict, unsupported: list, warnings: list) -> dict:
    st = connection.status(client)
    current = _read_current(client)
    ops = build_ops(current, desired)
    plan = {
        "plan_id": log.run_id, "action": "model_write",
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "source": source,
        "model": {"fingerprint": st["fingerprint"], "targets_fingerprint": _fp(current),
                  "stories": [s.get("story_name") for s in st.get("stories", [])]},
        "changes": [_op_summary(o) for o in ops],
        "no_change": not ops,
        "not_applied": [{"block": b, "reason": "API 미검증 (협의 #4: 조회·비교 후 승인 방식으로 추후 구현)"} for b in unsupported],
        "warnings": warnings,
        "ops": ops,
    }
    log.write_json("plan.json", plan)
    return plan


def load_plan(runs_dir: Path, plan_id: str) -> dict:
    p = Path(runs_dir) / plan_id / "plan.json"
    if not p.exists():
        raise PlanError(f"계획을 찾을 수 없습니다: {plan_id}", {"path": str(p)})
    plan = json.loads(p.read_text(encoding="utf-8"))
    if plan.get("action") != "model_write":
        raise PlanError("모델 쓰기 계획이 아닙니다.", {"plan_id": plan_id, "action": plan.get("action")})
    if datetime.now() > datetime.fromisoformat(plan["valid_until"]):
        raise PlanError(f"계획 유효시간({PLAN_VALID_MINUTES}분)이 지났습니다. 계획을 다시 만드세요.", {"plan_id": plan_id})
    return plan


def execute(client: MidasClient, log: RunLog, plan: dict, verifying: bool = False) -> dict:
    st = connection.status(client)
    current = _read_current(client)
    if st["fingerprint"] != plan["model"]["fingerprint"] or _fp(current) != plan["model"]["targets_fingerprint"]:
        raise PlanError("계획을 만든 뒤 모델 또는 대상 데이터가 바뀌었습니다. 계획을 다시 만드세요.",
                        {"plan_id": plan["plan_id"]})
    backup = {"plan_id": plan["plan_id"], "created": datetime.now().isoformat(timespec="seconds"),
              "model_fingerprint": st["fingerprint"], "raw": current,
              "created_by_apply": [{"key": o["key"], "id": o["id"], "name": o["name"]}
                                   for o in plan["ops"] if o["method"] == "POST"]}
    log.write_json("backup.json", backup)

    applied, failed = [], None
    for op in plan["ops"]:
        try:
            client.request(op["method"], op["path"], {"Assign": {op["id"]: op["after"]}},
                           approved=True, verifying=verifying)
            applied.append({"target": op["key"], "id": op["id"], "name": op["name"], "method": op["method"]})
        except LcsError as e:
            failed = {"target": op["key"], "id": op["id"], "name": op["name"], **e.to_dict()}
            break

    after_raw = _read_current(client)
    log.write_json("after.json", after_raw)
    checks = []
    for op in plan["ops"]:
        got = _records(after_raw, op["key"]).get(op["id"])
        ok = got is not None and same(got, op["after"])
        mismatch = [] if ok or got is None else _changed_fields(got, op["after"])
        checks.append({"target": op["key"], "id": op["id"], "name": op["name"], "ok": ok,
                       "missing": got is None, "mismatch_fields": mismatch})
    all_ok = failed is None and all(c["ok"] for c in checks)
    return {"plan_id": plan["plan_id"], "backup_file": str(log.dir / "backup.json"), "applied": applied,
            "failed": failed, "verification": checks, "all_verified": all_ok,
            "verified_endpoints": sorted({f"{o['method']} {o['path']}" for o, c in zip(plan["ops"], checks) if c["ok"]})
            if all_ok else [],
            "restore_hint": f"python -m lcs midas restore --from {log.run_id}"}


def desired_from_backup(runs_dir: Path, run_id: str) -> tuple[dict, list]:
    p = Path(runs_dir) / run_id / "backup.json"
    if not p.exists():
        raise PlanError(f"백업을 찾을 수 없습니다: {run_id}", {"path": str(p)})
    b = json.loads(p.read_text(encoding="utf-8"))
    raw = b["raw"]
    eig = next(iter(_records(raw, "EIGV").values()), None)
    desired = {"EIGV": eig, "SPFC": list(_records(raw, "SPFC").values()), "SPLC": list(_records(raw, "SPLC").values())}
    notes = [{"key": c["key"], "id": c["id"], "name": c["name"],
              "note": "적용 때 새로 만든 레코드. 삭제 API 미검증이라 자동 삭제하지 않음 — MIDAS 에서 직접 삭제"}
             for c in b.get("created_by_apply", [])]
    return desired, notes
