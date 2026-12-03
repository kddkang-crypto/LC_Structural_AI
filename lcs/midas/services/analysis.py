"""해석 실행 (POST /doc/ANAL) — 계획 → 승인 → 실행 → 완료 확인.

- 해석은 모델 입력(절점, 요소, 하중, 해석조건)을 바꾸지 않는다. 기존 해석 결과는 새 결과로 바뀐다.
- 승인 방법은 두 가지
  1) AI 에이전트: `midas analyze` 로 계획(plan.json) 작성 → 사용자가 채팅에서 승인 →
     `midas analyze --approve <plan_id>`
  2) 사람이 직접: `midas analyze --interactive` (콘솔에서 Y 입력 = 승인)
- 승인 시점에 모델 지문이 계획 때와 다르면 실행하지 않는다 (다른 모델이 열려 있을 수 있음).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError, MidasNoAnalysisResult
from lcs.midas.services import connection

PLAN_VALID_MINUTES = 60
POLL_SEC = 3.0


class PlanError(LcsError):
    code = "PLAN_INVALID"


def _analysis_inputs(client: MidasClient) -> tuple[dict, str, list]:
    """해석 결과에 영향을 주는 입력(고유치 조건, 스펙트럼 함수·하중케이스)을 읽어 요약·지문·경고를 만든다.

    2026-12-02: 고유치 조건과 하중케이스가 지워진 모델로 해석해 결과 표가 빈 채로 나온 사례가 있어 추가.
    """
    import hashlib
    raw, info, warns = {}, {}, []
    for path, key in (("/db/EIGV", "EIGV"), ("/db/SPFC", "SPFC"), ("/db/SPLC", "SPLC")):
        try:
            data = client.get(path)
            recs = connection._records(data, key)
        except LcsError as e:
            data, recs = {"error": e.code}, {}
        raw[key] = data
        info[key] = recs
    eig = next(iter(info["EIGV"].values()), None)
    summary = {"eigen": {"type": eig.get("TYPE"), "modes": eig.get("iFREQ")} if eig else None,
               "spectrum_functions": [r.get("NAME") for r in info["SPFC"].values()],
               "spectrum_load_cases": [r.get("NAME") for r in info["SPLC"].values()]}
    if not eig:
        warns.append({"code": "NO_EIGEN_CONTROL", "message": "고유치 해석조건이 없습니다. 해석 후 질량참여율 결과가 나오지 않습니다."})
    if not summary["spectrum_load_cases"]:
        warns.append({"code": "NO_SPECTRUM_LOAD_CASE", "message": "스펙트럼 하중케이스가 없습니다. 해석 후 층전단력(RS) 결과가 나오지 않습니다."})
    fp = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return summary, fp, warns


def make_plan(client: MidasClient, log: RunLog) -> dict:
    st = connection.status(client)
    inputs, inputs_fp, warns = _analysis_inputs(client)
    plan = {
        "plan_id": log.run_id,
        "action": "analysis",
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "analysis_inputs": inputs,
        "warnings": warns,
        "model": {"fingerprint": st["fingerprint"], "inputs_fingerprint": inputs_fp,
                  "story_count": st.get("story_count"),
                  "stories": [s.get("story_name") for s in st.get("stories", [])], "unit": st.get("unit")},
        "changes": [
            {"what": "구조해석 실행 (Perform Analysis)", "endpoint": "POST /doc/ANAL",
             "effect": "모델 입력은 변경 없음. 기존 해석 결과는 새 결과로 교체됨"},
        ],
    }
    log.write_json("plan.json", plan)
    return plan


def load_plan(runs_dir: Path, plan_id: str) -> dict:
    p = Path(runs_dir) / plan_id / "plan.json"
    if not p.exists():
        raise PlanError(f"계획을 찾을 수 없습니다: {plan_id}", {"path": str(p)})
    plan = json.loads(p.read_text(encoding="utf-8"))
    if datetime.now() > datetime.fromisoformat(plan["valid_until"]):
        raise PlanError(f"계획 유효시간({PLAN_VALID_MINUTES}분)이 지났습니다. 계획을 다시 만드세요.",
                        {"plan_id": plan_id, "valid_until": plan["valid_until"]})
    return plan


def execute(client: MidasClient, plan: dict, timeout_sec: float = 1800.0,
            check_table: str = "STORY_SHEAR_FOR_RS") -> dict:
    """승인된 계획대로 해석을 실행하고 결과가 생겼는지 확인한다."""
    st = connection.status(client)
    _, inputs_fp, _ = _analysis_inputs(client)
    if st["fingerprint"] != plan["model"]["fingerprint"] or inputs_fp != plan["model"].get("inputs_fingerprint", inputs_fp):
        raise PlanError("계획을 만든 뒤 열린 모델 또는 해석 조건이 바뀌었습니다. 계획을 다시 만드세요.",
                        {"plan_fingerprint": plan["model"]["fingerprint"], "current": st["fingerprint"]})

    t0 = time.perf_counter()
    resp = client.request("POST", "/doc/ANAL", {"Argument": {}}, timeout=timeout_sec, approved=True)
    anal_sec = round(time.perf_counter() - t0, 1)

    # 완료 확인: GEN NX 의 /doc/ANAL 은 해석이 끝난 뒤 응답한다 (실측: "MIDAS GEN NX command complete").
    # 추가로 결과 표를 조회해 "해석 결과 없음"이 사라졌는지 확인한다
    warnings = []
    deadline = time.perf_counter() + timeout_sec
    checks = 0
    while True:
        checks += 1
        try:
            arg = {"TABLE_NAME": "AnalysisDoneCheck", "TABLE_TYPE": check_table, "UNIT": {"FORCE": "KN", "DIST": "MM"}}
            if check_table == "EIGENVALUEMODE":
                arg["NODE_ELEMS"] = {"KEYS": [1]}  # 고유벡터 행은 확인에 필요 없음 (results.get_modal_raw 와 같은 방식)
            client.request("POST", "/post/TABLE", {"Argument": arg})
            done = True
            break
        except MidasNoAnalysisResult:
            if time.perf_counter() > deadline:
                raise
            time.sleep(POLL_SEC)
        except LcsError as e:
            # 확인용 표가 이 모델에 맞지 않는 경우 등: 해석 요청 자체는 성공했으므로 경고로 남긴다
            warnings.append({"step": f"완료 확인({check_table})", **e.to_dict()})
            done = None
            break

    completed_msg = isinstance(resp, dict) and "complete" in str(resp.get("message", "")).lower()
    return {"plan_id": plan["plan_id"], "analysis_response": resp, "analysis_reported_complete": completed_msg, "analysis_request_sec": anal_sec,
            "total_sec": round(time.perf_counter() - t0, 1), "result_available": done,
            "completion_checks": checks, "warnings": warnings}
