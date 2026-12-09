"""MGT 파일 내보내기/가져오기 (/doc/EXPORTMXT, /doc/IMPORTMXT).

공식 매뉴얼: 두 엔드포인트 모두 POST, 본문 {"Argument": "<파일 전체 경로>"}.
- 내보내기는 모델을 바꾸지 않는다 → JSON API 가 없는 설정(유효강성 검토용 하중케이스 등)을 읽는 데 쓴다.
- 가져오기는 기존 MGT Command Shell 과 같은 효과(현재 모델에 병합)인지, 새 모델을 만드는지 아직 모른다
  → 검증 전까지 'write' 후보로 두고, 시험은 저장된 복사본 모델에서만 한다.
"""
from __future__ import annotations

import time
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas import mgt

WATCH_BLOCKS = ["SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS", "LOADTOMASS", "PANEL-ZONE", "DGN-CONC",
                "EIGEN-CTRL", "SPLDCASE"]


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def export_model(client: MidasClient, log: RunLog, wait_sec: float = 60.0) -> dict:
    path = (log.dir / "model_export.mgt").resolve()
    resp = client.request("POST", "/doc/EXPORTMXT", {"Argument": str(path)})
    t0 = time.monotonic()
    last = -1
    while time.monotonic() - t0 < wait_sec:          # 파일 쓰기가 끝날 때까지 (크기가 멈출 때까지) 대기
        if path.exists():
            size = path.stat().st_size
            if size > 0 and size == last:
                break
            last = size
        time.sleep(0.5)
    if not path.exists():
        return {"ok": False, "path": str(path), "response": resp, "message": "내보낸 파일이 생기지 않았습니다"}
    blocks = mgt.split_blocks(decode(path.read_bytes()))
    return {"ok": True, "path": str(path), "bytes": path.stat().st_size, "response": resp,
            "block_names": list(blocks.keys()),
            "watch": {b: blocks.get(b) for b in WATCH_BLOCKS}}


# ----------------------------------------------------------------------
# JSON API 가 없는 블록을 MGT 가져오기로 쓰기 (협의 #8 정정, #21)
#   계획: 내보내기로 현재 블록을 읽고 원하는 줄과 비교
#   적용: 내보내기(백업) → 블록 하나만 담은 MGT 가져오기 → 다시 내보내기
#   확인: 대상 블록 = 원하는 값, 나머지 블록은 모두 그대로 (새 모델로 바뀌었는지도 여기서 잡힌다)
# ----------------------------------------------------------------------
import hashlib
import json
from datetime import datetime, timedelta

from lcs.midas.errors import LcsError
from lcs.midas.services import connection
from lcs.midas.services.analysis import PLAN_VALID_MINUTES, PlanError

EFF_BLOCK = "SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"
MGT_ENCODING = "cp949"  # 실측: GEN NX 내보내기 파일이 cp949 (2026-12-03)


def _rows(lines: list[str] | None) -> list[tuple]:
    out = []
    for ln in lines or []:
        f = [x.strip() for x in ln.split(",")]
        if not f or not f[0]:
            continue
        try:
            out.append((f[0], round(float(f[1]), 9)))
        except (IndexError, ValueError):
            out.append(tuple(f))
    return out


def _export_blocks(client: MidasClient, log: RunLog, name: str) -> tuple[dict, Path]:
    path = (log.dir / name).resolve()
    client.request("POST", "/doc/EXPORTMXT", {"Argument": str(path)})
    for _ in range(120):
        if path.exists() and path.stat().st_size > 0:
            s1 = path.stat().st_size
            time.sleep(0.3)
            if path.stat().st_size == s1:
                break
        time.sleep(0.25)
    if not path.exists():
        raise PlanError("MGT 내보내기 파일이 생기지 않았습니다.", {"path": str(path)})
    return mgt.split_blocks(decode(path.read_bytes())), path


def _hash_others(blocks: dict, skip: str) -> dict:
    return {k: hashlib.sha256(json.dumps(v, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
            for k, v in blocks.items() if k != skip}


METHODS = {
    "shell": "MGT Command Shell 화면 자동조작 (lcs/midas/gui_shell.py). 실행 중 마우스·키보드를 건드리지 마세요",
    "import": "/doc/IMPORTMXT (rejected — 세션 끊김 실측, 사용 금지)",
}


def make_block_plan(client: MidasClient, log: RunLog, desired_lines: list[str], source: dict, notes: list,
                    method: str = "shell") -> dict:
    st = connection.status(client)
    blocks, _ = _export_blocks(client, log, "before_plan.mgt")
    cur = blocks.get(EFF_BLOCK)
    changed = _rows(cur) != _rows(desired_lines)
    plan = {
        "plan_id": log.run_id, "action": "mgt_block", "block": EFF_BLOCK,
        "method": method, "method_note": METHODS.get(method, method),
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "source": source,
        "model": {"fingerprint": st["fingerprint"]},
        "changes": ([{"target": "유효강성 검토용 하중케이스", "action": "수정" if cur else "생성",
                      "diffs": {"하중케이스": {"현재": cur or [], "변경": desired_lines}}}] if changed else []),
        "no_change": not changed,
        "existing_differs": ([{"target": "유효강성 검토용 하중케이스", "action": "수정",
                               "diffs": {"하중케이스": {"현재": cur, "변경": desired_lines}}}] if changed and cur else []),
        "current_lines": cur, "desired_lines": desired_lines,
        "warnings": notes,
    }
    log.write_json("plan.json", plan)
    return plan


def execute_block(client: MidasClient, log: RunLog, plan: dict, verifying: bool = False) -> dict:
    st = connection.status(client)
    if st["fingerprint"] != plan["model"]["fingerprint"]:
        raise PlanError("계획을 만든 뒤 모델이 바뀌었습니다. 계획을 다시 만드세요.", {"plan_id": plan["plan_id"]})
    before, before_path = _export_blocks(client, log, "backup.mgt")
    if _rows(before.get(plan["block"])) != _rows(plan["current_lines"]):
        raise PlanError("계획을 만든 뒤 대상 블록이 바뀌었습니다. 계획을 다시 만드세요.", {"plan_id": plan["plan_id"]})
    log.write_json("backup.json", {"plan_id": plan["plan_id"], "block": plan["block"],
                                   "lines": before.get(plan["block"]), "backup_mgt": str(before_path)})
    method = plan.get("method", "import")
    failed, gui = None, None
    if method == "shell":
        from lcs.midas import gui_shell
        # Spectrum.txt 와 같은 형식: 현재 단위(*UNIT, 바꾸지 않음) + 대상 블록, CRLF
        blocks = ([("UNIT", before["UNIT"])] if before.get("UNIT") else []) + [(plan["block"], plan["desired_lines"])]
        text = gui_shell.build_text(blocks)
        (log.dir / "shell_input.mgt").write_bytes(text.encode(MGT_ENCODING))
        try:
            client.registry.check(*gui_shell.REGISTRY_KEY, approved=True, verifying=verifying)
            gui = gui_shell.run_command_shell(text, log.dir)
        except LcsError as e:
            failed = e.to_dict()
        log.write_json("shell_result.json", {"result": gui, "failed": failed})
    else:
        imp = (log.dir / "import.mgt").resolve()
        imp.write_bytes(("*" + plan["block"] + "\n" + "\n".join(plan["desired_lines"]) + "\n").encode(MGT_ENCODING))
        try:
            client.request("POST", "/doc/IMPORTMXT", {"Argument": str(imp)}, approved=True, verifying=verifying)
        except LcsError as e:
            failed = e.to_dict()
    after, _ = _export_blocks(client, log, "after.mgt")
    ok = failed is None and _rows(after.get(plan["block"])) == _rows(plan["desired_lines"])
    hb, ha = _hash_others(before, plan["block"]), _hash_others(after, plan["block"])
    side = sorted(k for k in set(hb) | set(ha) if hb.get(k) != ha.get(k))
    st_after = connection.status(client)
    result = {"plan_id": plan["plan_id"], "method": method, "failed": failed, "gui": gui,
              "verification": [{"target": plan["block"], "ok": ok, "got": after.get(plan["block"])}],
              "all_verified": ok and not side and st_after["fingerprint"] == st["fingerprint"],
              "side_effects": [{"block": k, "change": "생김" if k not in hb else "사라짐" if k not in ha else "바뀜"}
                               for k in side],
              "model_fingerprint_same": st_after["fingerprint"] == st["fingerprint"],
              "block_count": {"before": len(before), "after": len(after)},
              "restore_hint": f"python -m lcs midas apply-effstiff --restore-from {log.run_id}"}
    used = "GUI MGT_COMMAND_SHELL" if method == "shell" else "POST /doc/IMPORTMXT"
    result["verified_endpoints"] = [used] if result["all_verified"] else []
    if side:
        result["warnings"] = [{"code": "UNPLANNED_CHANGES",
                               "message": f"가져오기 후 다른 블록 {len(side)}개가 달라졌습니다: {', '.join(side[:10])}"}]
    return result


def lines_from_backup(runs_dir: Path, run_id: str) -> list[str]:
    p = Path(runs_dir) / run_id / "backup.json"
    if not p.exists():
        raise PlanError(f"백업을 찾을 수 없습니다: {run_id}", {"path": str(p)})
    return json.loads(p.read_text(encoding="utf-8"))["lines"] or []


def check_block(client: MidasClient, log: RunLog, desired_lines: list[str]) -> dict:
    """모델을 내보내 유효강성 하중케이스 블록이 원하는 값인지 확인만 한다 (모델 변경 없음).

    입력은 apply-effstiff(MGT Command Shell 화면 자동조작) 또는 MIDAS 직접 입력. /doc/IMPORTMXT 는 쓰지 않는다
    (2026-12-03 실측 2회 세션 끊김).
    """
    blocks, path = _export_blocks(client, log, "check.mgt")
    cur = blocks.get(EFF_BLOCK)
    ok = _rows(cur) == _rows(desired_lines)
    out = {"block": EFF_BLOCK, "ok": ok, "current": cur or [], "desired": desired_lines, "export": str(path)}
    if not ok:
        out["how_to"] = ("MIDAS GEN NX 에서 [Pushover/Seismic Evaluation 메뉴의] 'Load Case for Check Effective Stiffness' 에 "
                         "desired 의 하중케이스와 계수를 입력한 뒤 다시 확인하세요")
        out["missing"] = [l for l in desired_lines if _rows([l])[0] not in _rows(cur)]
        out["extra"] = [l for l in (cur or []) if _rows([l]) and _rows([l])[0] not in _rows(desired_lines)]
        out["warnings"] = [{"code": "EFFSTIFF_MISMATCH",
                            "message": "유효강성 검토용 하중케이스가 규칙과 다릅니다. p3_apply_effstiff.bat 로 입력하거나 MIDAS 에서 직접 입력하세요"}]
    return out
