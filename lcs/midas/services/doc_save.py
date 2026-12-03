"""모델 파일 저장 (/doc/SAVE, /doc/SAVEAS). 둘 다 모델 파일을 쓰므로 계획 → 승인 후에만 실행한다.

공식 매뉴얼: POST, 본문 {"Argument": "<파일 전체 경로>"} (SAVE 는 {}).
- SAVEAS: 열린 모델을 새 파일로 저장하고, 이후 MIDAS 는 새 파일을 연 상태가 된다 → 시험용 복사본을 만들 때 쓴다.
  이미 있는 파일은 덮어쓰지 않는다.
- SAVE: 열린 모델 파일을 덮어쓴다. expect_file 을 주면 그 파일의 수정 시각이 바뀌었는지로 확인한다.

배경(2026-12-03 seismic run 20261203-153747): API 로 바꾼 EIGV(12→15)가 /doc/ANAL 뒤 12 로 돌아감.
해석이 저장된 파일을 다시 읽는지 확인하려고 만든 명령.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.services import connection
from lcs.midas.services.analysis import PLAN_VALID_MINUTES, PlanError


def _file_state(p: Path | None) -> dict | None:
    if p is None:
        return None
    return {"path": str(p), "exists": p.exists(),
            "size": p.stat().st_size if p.exists() else None,
            "mtime": p.stat().st_mtime if p.exists() else None}


def make_plan(client: MidasClient, log: RunLog, save_as: str | None, expect_file: str | None) -> dict:
    st = connection.status(client)
    target = Path(save_as).resolve() if save_as else None
    expect = Path(expect_file).resolve() if expect_file else None
    warnings = []
    if target is not None:
        if target.exists():
            raise PlanError(f"이미 있는 파일은 덮어쓰지 않습니다: {target}", {"path": str(target)})
        if not target.parent.exists():
            raise PlanError(f"저장할 폴더가 없습니다: {target.parent}", {"path": str(target)})
        action = f"열린 모델을 새 파일로 저장 → 이후 MIDAS 는 이 파일을 연 상태: {target}"
    else:
        action = "열린 모델 파일을 덮어써서 저장"
        if expect is None:
            warnings.append({"code": "SAVE_UNVERIFIABLE",
                             "message": "저장 대상 파일을 모르면 저장 여부를 확인할 수 없습니다 (--expect-file 권장)"})
    plan = {
        "plan_id": log.run_id, "action": "doc_save",
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "model": {"fingerprint": st["fingerprint"]},
        "endpoint": "/doc/SAVEAS" if target else "/doc/SAVE",
        "save_as": str(target) if target else None,
        "expect_file": _file_state(expect),
        "changes": [{"target": "모델 파일", "action": action}],
        "warnings": warnings,
    }
    log.write_json("plan.json", plan)
    return plan


def execute(client: MidasClient, log: RunLog, plan: dict, verifying: bool = False, wait_sec: float = 60.0) -> dict:
    st = connection.status(client)
    if st["fingerprint"] != plan["model"]["fingerprint"]:
        raise PlanError("계획을 만든 뒤 열린 모델이 바뀌었습니다. 계획을 다시 만드세요.", {"plan_id": plan["plan_id"]})
    if plan["save_as"]:
        target = Path(plan["save_as"])
        if target.exists():
            raise PlanError(f"이미 있는 파일은 덮어쓰지 않습니다: {target}", {"path": str(target)})
        body, watch, before = {"Argument": str(target)}, target, None
    else:
        body = {}
        watch = Path(plan["expect_file"]["path"]) if plan.get("expect_file") else None
        before = _file_state(watch)
    t0 = time.monotonic()
    resp = client.request("POST", plan["endpoint"], body, approved=True, verifying=verifying)
    after = None
    while watch is not None and time.monotonic() - t0 < wait_sec:
        after = _file_state(watch)
        if after["exists"] and after["size"] and (before is None or after["mtime"] != before["mtime"]):
            time.sleep(0.5)
            after = _file_state(watch)
            break
        time.sleep(0.5)
    if watch is None:
        ok, reason = None, "확인할 파일이 없어 저장 여부를 확인하지 못함"
    elif plan["save_as"]:
        ok = bool(after and after["exists"] and after["size"])
        reason = "새 파일 생성 확인" if ok else "새 파일이 생기지 않음"
    else:
        ok = bool(after and after["exists"] and before and after["mtime"] != before["mtime"])
        reason = "파일 수정 시각 변경 확인" if ok else "파일 수정 시각이 바뀌지 않음"
    st_after = connection.status(client)
    result = {"plan_id": plan["plan_id"], "endpoint": plan["endpoint"], "response": resp,
              "file_before": before, "file_after": after, "ok": ok, "reason": reason,
              "sec": round(time.monotonic() - t0, 2),
              "model_fingerprint_same": st_after["fingerprint"] == st["fingerprint"]}
    result["all_verified"] = bool(ok) and result["model_fingerprint_same"]
    result["verified_endpoints"] = [f"POST {plan['endpoint']}"] if result["all_verified"] else []
    return result
