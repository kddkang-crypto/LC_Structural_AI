"""푸시오버 해석 흐름 (기존 C:\\midas_auto\\Pushover.py 를 API 중심으로 다시 만든 것).

기존 프로그램의 순서와 이번 구현의 방식
| # | 단계                                              | 기존       | 이번                                    |
| 1 | 구조해석 (F5)                                      | 화면       | API  POST /doc/ANAL (verified)          |
| 2 | 평가 단계 2nd Eval.(Pushover) + 힌지 초기화         | 화면(좌표) | 화면(이미지) GUI PUSHOVER_HINGE          |
| 3 | 푸시오버 해석 (Perform Pushover Analysis - All)     | 화면       | API  POST /doc/ANAL {TYPE: Pushover}    |
| 4 | 성능곡선: 이력모델·추가 Step 삭제·Ie=1.0·Draw·닫기  | 화면       | 화면 GUI PUSHOVER_CURVE                  |
| 5 | Update Pushover Hinge Properties                   | 화면       | 화면 GUI PUSHOVER_HINGE                  |
| 6 | 푸시오버 해석 (2회차)                               | 화면       | API  POST /doc/ANAL {TYPE: Pushover}    |
| 7 | 성능곡선: Ie = 재현주기 계수 · Draw                  | 화면       | 화면 GUI PUSHOVER_CURVE                  |
추가 (API): 계획 때 푸시오버 해석조건(POGD)·하중케이스(POLC)·힌지 할당(PHGE)을 읽어 준비 여부를 확인하고,
푸시오버 해석 뒤 PO_DISP 결과(제어절점 단계별 변위)를 읽어 결과가 생겼는지 확인한다.

재현주기 → 중요도계수(Ie): 기존 Pushover.py 의 값 그대로 (1000년 1.0, 1400년 1.2, 2400년 1.5).

성능수준(IO/LS/CP, 선택): MIDAS Seismic Evaluation Method(*SEISMIC-EVALUATION-METHOD 첫 줄 2번째 값)에 넣는다.
JSON API 가 없어 MGT 내보내기로 읽고, 다르면 맨 앞 단계에서 MGT Command Shell(화면, GUI MGT_COMMAND_SHELL)로 그 블록만 입력한 뒤
다시 내보내 확인한다. 모델 입력을 바꾸면 해석 결과가 지워지므로 해석보다 먼저 한다.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError
from lcs.midas.services import connection
from lcs.workflows.pushover import screen as scr

PLAN_VALID_MINUTES = 60
ACTION = "pushover_run"
ANAL_PUSHOVER_KEY = ("POST", "/doc/ANAL:PUSHOVER")

# 기존 C:\midas_auto\Pushover.py get_recur_period_factor()
RECUR_FACTORS = {"1000": "1.0", "1400": "1.2", "2400": "1.5"}
FIRST_PASS_FACTOR = "1.0"   # 기존: Update 전 중요도계수 1.0

# 하중 방향: 기존 하중케이스 1개의 이름·방향·최대변위 부호·하중패턴을 바꾼다 (사용자 협의 2026-12-09:
# 음방향은 패턴 계수 +1 그대로, 최대변위만 음수). 패턴은 X → Ex_*, Y → Ey_* (모델의 정적 하중케이스에서 찾음)
DIRECTIONS = {"X+": ("X", 1), "X-": ("X", -1), "Y+": ("Y", 1), "Y-": ("Y", -1)}

EVAL_BLOCK = "SEISMIC-EVALUATION-METHOD"
PERF_LABELS = {"IO": "거주가능(IO)", "LS": "인명안전(LS)", "CP": "붕괴방지(CP)"}
_PERF_ALIASES = {"IO": "IO", "거주가능": "IO", "LS": "LS", "인명안전": "LS", "인명보호": "LS", "CP": "CP", "붕괴방지": "CP"}


class PushoverNotReady(LcsError):
    code = "PUSHOVER_NOT_READY"


class PlanError(LcsError):
    code = "PLAN_INVALID"


def normalize_period(period) -> str:
    p = str(period).strip().replace("년", "")
    if p not in RECUR_FACTORS:
        raise PlanError(f"지원하지 않는 재현주기입니다: {period} (1000·1400·2400)", {"period": period})
    return p


def normalize_performance(level) -> str | None:
    """'LS', '인명안전(LS)', '인명보호' 등 → 'LS'. 비었으면 None (성능수준 건드리지 않음)."""
    if level is None or not str(level).strip():
        return None
    s = str(level).strip().upper()
    if "(" in s and s.endswith(")"):
        s = s[s.index("(") + 1:-1]
    code = _PERF_ALIASES.get(s) or _PERF_ALIASES.get(str(level).strip().split("(")[0])
    if not code:
        raise PlanError(f"지원하지 않는 성능수준입니다: {level} (IO·LS·CP)", {"performance": level})
    return code


def normalize_direction(d) -> str | None:
    """'X(-)', 'x-', 'PO_Y(+)' → 'X-' 등. 비었으면 None (하중케이스 그대로)."""
    if d is None or not str(d).strip():
        return None
    s = str(d).strip().upper().replace("PO_", "").replace("(", "").replace(")", "").replace(" ", "")
    if s not in DIRECTIONS:
        raise PlanError(f"지원하지 않는 하중 방향입니다: {d} (X(+)·X(-)·Y(+)·Y(-))", {"direction": d})
    return s


def direction_label(code: str) -> str:
    return f"{code[0]}({code[1]})"


def _swap_axis(name: str, axis: str) -> str:
    """'Ex_PO' → 'Ey_PO' 처럼 하중패턴 이름의 축 글자만 바꾼다."""
    other = "Y" if axis == "X" else "X"
    for i, ch in enumerate(name):
        if ch.upper() == other and (i == 0 or not name[i - 1].isalpha() or name[i - 1].upper() == "E"):
            return name[:i] + (axis if ch.isupper() else axis.lower()) + name[i + 1:]
    return name


def load_case_for_direction(rec: dict, code: str, static_names: list[str]) -> dict:
    """현재 푸시오버 하중케이스 레코드 → 고른 방향의 레코드 (나머지 값은 그대로)."""
    axis, sign = DIRECTIONS[code]
    after = json.loads(json.dumps(rec))
    after["LCNAME"] = f"PO_{direction_label(code)}"
    after["MASTERDIRECTION"] = "D" + axis
    after["MASTERMAXDISP"] = abs(float(rec.get("MASTERMAXDISP") or 0)) * sign
    if after["MASTERMAXDISP"] == int(after["MASTERMAXDISP"]):
        after["MASTERMAXDISP"] = int(after["MASTERMAXDISP"])
    pats = []
    for pt in rec.get("LOADPATTERN") or []:
        pt = dict(pt)
        if pt.get("LCNAME"):
            name = _swap_axis(pt["LCNAME"], axis)
            if name not in static_names:
                raise PushoverNotReady(f"{direction_label(code)} 방향 하중패턴 '{name}' 이 정적 하중케이스에 없습니다.",
                                       {"pattern": pt["LCNAME"], "wanted": name, "static_load_cases": static_names})
            pt["LCNAME"] = name
        pats.append(pt)
    after["LOADPATTERN"] = pats
    return after


def _lc_text(rec: dict) -> str:
    pats = ", ".join(f"{x.get('LCNAME')}×{x.get('SF')}" for x in rec.get("LOADPATTERN") or [])
    return f"{rec.get('LCNAME')} (절점 {rec.get('MASTERNODE')} {rec.get('MASTERDIRECTION')} {rec.get('MASTERMAXDISP')}, 패턴 {pats})"


def _fields(line: str) -> list[str]:
    return [x.strip() for x in line.split(",")]


def _norm_lines(lines) -> list[tuple]:
    return [tuple(f.upper() for f in _fields(ln)) for ln in (lines or []) if ln.strip()]


def performance_lines(lines: list[str], code: str) -> list[str]:
    """평가방법 블록에서 첫 줄 2번째 값(성능수준)만 바꾼 줄. 나머지 값·줄은 그대로."""
    f = _fields(lines[0])
    f[1] = code
    return [", ".join(f)] + list(lines[1:])


def _export(client: MidasClient, log: RunLog, name: str) -> dict:
    from lcs.midas.services import mgt_io
    blocks, _ = mgt_io._export_blocks(client, log, name)
    return blocks


def _shell(text: str, shot_dir: Path) -> dict:
    from lcs.midas import gui_shell
    return gui_shell.run_command_shell(text, shot_dir)


def read_performance(client: MidasClient, log: RunLog, name: str = "before_plan.mgt") -> tuple[list[str], dict]:
    blocks = _export(client, log, name)
    cur = blocks.get(EVAL_BLOCK)
    if not cur or len(_fields(cur[0])) < 2:
        raise PushoverNotReady("모델에 성능평가 방법(Seismic Evaluation Method)이 없습니다. MIDAS 에서 먼저 정의하세요.",
                               {"block": EVAL_BLOCK, "lines": cur})
    return cur, blocks


# ---------------------------------------------------------------------- 조회
def read_setup(client: MidasClient) -> dict:
    """POGD·POLC·PHGE 를 읽어 푸시오버 준비 상태를 요약한다 (조회 전용)."""
    out = {"warnings": [], "raw_fingerprint": None}
    raw = {}
    pogd = connection._records(client.get("/db/POGD"), "POGD")
    polc = connection._records(client.get("/db/POLC"), "POLC")
    phge = connection._records(client.get("/db/PHGE"), "PHGE")
    raw.update(POGD=pogd, POLC=polc, PHGE=phge)

    g = next(iter(pogd.values()), None)
    out["control"] = None if not g else {
        "geometric_nonlinear": g.get("GEOMNONLINEAR_TYPE"),
        "initial_load_method": g.get("INITLOADMETHOD"),
        "initial_load": [f"{x.get('LC_NAME')}×{x.get('SF')}" for x in g.get("INITLOAD") or []],
        "show_graph_after": g.get("bSHOWGRAPHAFTER"),
    }
    out["load_cases"] = [{
        "name": c.get("LCNAME"),
        "steps": c.get("INCRE_STEP"),
        "method": c.get("INCRE_METHOD"),
        "control_node": c.get("MASTERNODE"),
        "direction": c.get("MASTERDIRECTION"),
        "target_disp": c.get("MASTERMAXDISP"),
        "pattern": [p.get("LCNAME") or p.get("MODE") or p.get("DIR") for p in c.get("LOADPATTERN") or []],
        "use_initial_load": c.get("bUSEINITIAL"),
    } for c in polc.values()]
    types: dict[str, int] = {}
    for h in phge.values():
        t = h.get("TYPE", "?")
        types[t] = types.get(t, 0) + 1
    out["hinges"] = {"count": len(phge), "by_element_type": types}

    if not g:
        out["warnings"].append({"code": "NO_PUSHOVER_CONTROL", "message": "푸시오버 해석조건(Pushover Global Control)이 없습니다."})
    if not polc:
        out["warnings"].append({"code": "NO_PUSHOVER_LOAD_CASE", "message": "푸시오버 하중케이스가 없습니다."})
    if not phge:
        out["warnings"].append({"code": "NO_PUSHOVER_HINGE", "message": "푸시오버 힌지가 할당되어 있지 않습니다."})
    out["polc_records"] = polc
    out["raw_fingerprint"] = hashlib.sha256(
        json.dumps(raw, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return out


def read_results(client: MidasClient, out_dir: Path, load_cases: list[dict]) -> dict:
    """하중케이스별 제어절점 PO_DISP(단계별 변위)를 읽어 결과가 있는지, 마지막 단계 변위가 얼마인지 요약.

    /post/TEXT 는 candidate(조회). 실패해도 흐름을 멈추지 않도록 호출한 쪽에서 경고로 다룬다.
    """
    rows_out, warns = [], []
    for lc in load_cases:
        node = lc.get("control_node")
        name = lc.get("name")
        if not node:
            warns.append({"code": "NO_CONTROL_NODE", "message": f"{name}: 제어절점이 없어 결과 확인을 건너뜁니다."})
            continue
        arg = {"TEXT_TYPE": "PO_DISP",
               "EXPORT_PATH": str(Path(out_dir) / f"PO_DISP_{_safe(name)}.json"),
               "UNIT": {"FORCE": "KN", "DIST": "MM"},
               "STYLES": {"FORMAT": "Fixed", "PLACE": 6},
               "COMPONENTS": ["Node", "Load", "Step", "Dx", "Dy", "Dz", "Rx", "Ry", "Rz"],
               "NODE_ELEMS": {"KEYS": [int(node)]},
               "PO_CASE_NAME": [name],
               # STEP 이 없으면 MIDAS 메시지 창에 "DTO_TEXT_REQUEST.STEP 데이터가 존재하지 않습니다" (2026-12-09 실측)
               "STEP": {"FROM": 1, "TO": int(lc.get("steps") or 100), "STEPS": 1},
               "REF_PT": "Ground"}
        try:
            resp = client.request("POST", "/post/TEXT", {"Argument": arg})
        except LcsError as e:
            warns.append({"step": f"PO_DISP {name}", **e.to_dict()})
            continue
        rows_out.append(summarize_po_disp(resp, name, lc.get("direction")))
    return {"cases": rows_out, "warnings": warns}


def summarize_po_disp(resp, case: str, direction: str | None) -> dict:
    tbl = (resp or {}).get("PO_DISP") if isinstance(resp, dict) else None
    if not isinstance(tbl, dict):
        return {"case": case, "rows": 0, "note": "응답에 PO_DISP 표가 없습니다."}
    head = tbl.get("HEAD") or []
    data = tbl.get("DATA") or []
    comp = (direction or "DX").capitalize()   # DX → Dx
    out = {"case": case, "rows": len(data), "unit": tbl.get("DIST")}
    if data and comp in head and "Step" in head:
        i, s = head.index(comp), head.index("Step")
        last = data[-1]
        try:
            out["last_step"] = int(float(last[s]))
            out[f"last_{comp}"] = float(last[i])
            out[f"max_abs_{comp}"] = max(abs(float(r[i])) for r in data)
        except (ValueError, IndexError):
            pass
    return out


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in str(name))


# ---------------------------------------------------------------------- 계획
def make_plan(client: MidasClient, log: RunLog, period, skip_analysis: bool = False, performance=None,
              direction=None) -> dict:
    period = normalize_period(period)
    perf_code = normalize_performance(performance)
    dir_code = normalize_direction(direction)
    st = connection.status(client)
    setup = read_setup(client)
    blocking = [w for w in setup["warnings"] if w["code"] in ("NO_PUSHOVER_LOAD_CASE", "NO_PUSHOVER_HINGE")]
    factor = RECUR_FACTORS[period]
    steps = []
    perf, differs, lc_change = None, [], None
    if dir_code and not blocking:
        polc = setup["polc_records"]
        if len(polc) != 1:
            raise PlanError(f"푸시오버 하중케이스가 {len(polc)}개입니다. 방향 바꾸기는 하중케이스 1개인 모델만 됩니다.",
                            {"load_cases": [r.get("LCNAME") for r in polc.values()]})
        lc_id, before = next(iter(polc.items()))
        static = [r.get("NAME") for r in connection._records(client.get("/db/STLD"), "STLD").values()]
        after = load_case_for_direction(before, dir_code, static)
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        lc_change = {"direction": dir_code, "label": direction_label(dir_code), "id": str(lc_id),
                     "change": bool(changed), "changed_fields": changed, "before": before, "after": after}
        if changed:
            steps.append({"step": f"푸시오버 하중케이스 {_lc_text(before)} → {_lc_text(after)}",
                          "via": "API PUT /db/POLC + 다시 읽어 확인", "effect": "모델 입력 변경 (해석 전에 입력)"})
            differs.append({"target": "푸시오버 하중케이스", "action": "수정",
                            "diffs": {"하중 방향": {"현재": _lc_text(before), "변경": _lc_text(after)}}})
    if perf_code:
        cur, _ = read_performance(client, log)
        cur_code = _fields(cur[0])[1].upper()
        desired = performance_lines(cur, perf_code)
        perf = {"level": perf_code, "label": PERF_LABELS[perf_code], "current": cur_code,
                "current_label": PERF_LABELS.get(cur_code, cur_code), "change": cur_code != perf_code,
                "current_lines": cur, "desired_lines": desired}
        if perf["change"]:
            steps.append({"step": f"성능수준 {perf['current_label']} → {perf['label']} (Seismic Evaluation Method)",
                          "via": "화면 GUI MGT_COMMAND_SHELL (*SEISMIC-EVALUATION-METHOD 블록만) + MGT 내보내기로 확인",
                          "effect": "모델 입력 변경 (해석 전에 입력)"})
            differs.append({"target": "성능평가 방법(Seismic Evaluation Method)", "action": "수정",
                            "diffs": {"성능수준": {"현재": perf["current_label"], "변경": perf["label"]}}})
    if not skip_analysis:
        steps.append({"step": "구조해석", "via": "API POST /doc/ANAL", "effect": "해석 결과 새로 만듦 (모델 입력 변경 없음)"})
    steps += [
        {"step": "평가 단계(Evaluation Type) Pushover 선택 + Initialize Pushover Hinge Properties",
         "via": "화면 GUI PUSHOVER_HINGE", "effect": "푸시오버 힌지 특성 초기화 (모델 변경)"},
        {"step": "푸시오버 해석 1회차", "via": "API POST /doc/ANAL {TYPE: Pushover}", "effect": "푸시오버 결과 새로 만듦"},
        {"step": f"성능곡선(자동으로 뜬 일반 창 닫고 Seismic Perform. > Pushover Curve): 이력모델 Strength Degrading · 층간변위 추가 Step 전부 삭제 · Ie = {FIRST_PASS_FACTOR} · Draw · 닫기",
         "via": "화면 GUI PUSHOVER_CURVE", "effect": "성능곡선 설정 변경"},
        {"step": "Update Pushover Hinge Properties (목록 마지막 항목)", "via": "화면 GUI PUSHOVER_HINGE",
         "effect": "1회차 결과로 힌지 특성 갱신 (모델 변경)"},
        {"step": "푸시오버 해석 2회차", "via": "API POST /doc/ANAL {TYPE: Pushover}", "effect": "푸시오버 결과 새로 만듦"},
        {"step": f"성능곡선(Seismic Perform. > Pushover Curve): Ie = {factor} (재현주기 {period}년) · Draw", "via": "화면 GUI PUSHOVER_CURVE",
         "effect": "성능점 표시 (창은 열어 둠)"},
    ]
    warnings = list(setup["warnings"])
    warnings.append({"code": "GUI_AUTOMATION",
                     "message": "실행 중 MIDAS 화면을 자동으로 조작합니다. 끝날 때까지 마우스·키보드를 건드리지 마세요. "
                                "중단: 마우스를 화면 왼쪽 위 모서리로 옮기거나 ESC"})
    plan = {
        "plan_id": log.run_id,
        "action": ACTION,
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "recur_period": period,
        "importance_factor": factor,
        "performance": perf,
        "load_case_change": lc_change,
        "direction": lc_change["label"] if lc_change else None,
        "existing_differs": differs,
        "skip_analysis": bool(skip_analysis),
        "setup": {k: v for k, v in setup.items() if k not in ("warnings", "raw_fingerprint", "polc_records")},
        "model": {"fingerprint": st["fingerprint"], "pushover_fingerprint": setup["raw_fingerprint"],
                  "stories": [s.get("story_name") for s in st.get("stories", [])]},
        "steps": steps,
        "ready": not blocking,
        "warnings": warnings,
    }
    log.write_json("plan.json", plan)
    if blocking:
        raise PushoverNotReady("푸시오버 해석 준비가 되어 있지 않습니다: " + "; ".join(w["message"] for w in blocking),
                               {"plan_id": log.run_id, "missing": blocking})
    return plan


def load_plan(runs_dir: Path, plan_id: str) -> dict:
    p = Path(runs_dir) / plan_id / "plan.json"
    if not p.exists():
        raise PlanError(f"계획을 찾을 수 없습니다: {plan_id}", {"path": str(p)})
    plan = json.loads(p.read_text(encoding="utf-8"))
    if plan.get("action") != ACTION:
        raise PlanError(f"이 명령으로 실행할 계획이 아닙니다 (필요: {ACTION}).", {"plan_id": plan_id, "action": plan.get("action")})
    if datetime.now() > datetime.fromisoformat(plan["valid_until"]):
        raise PlanError(f"계획 유효시간({PLAN_VALID_MINUTES}분)이 지났습니다. 계획을 다시 만드세요.", {"plan_id": plan_id})
    if not plan.get("ready", False):
        raise PlanError("준비되지 않은 모델로 만든 계획입니다. 계획을 다시 만드세요.", {"plan_id": plan_id})
    return plan


# ---------------------------------------------------------------------- 실행
def execute(client: MidasClient, log: RunLog, plan: dict, verifying: bool = False,
            screen: "scr.PushoverScreen | None" = None, timeout_sec: float = 3600.0) -> dict:
    """승인된 계획대로 실행. 화면 단계는 registry(GUI PUSHOVER_*) 규칙을 따른다."""
    reg = client.registry
    # 시작 전에 모든 관문을 먼저 확인한다 (중간에 막혀 반쯤 실행되는 일을 막음)
    if not plan.get("skip_analysis"):
        reg.check("POST", "/doc/ANAL", approved=True)
    reg.check(*ANAL_PUSHOVER_KEY, approved=True, verifying=verifying)
    reg.check(*scr.KEY_HINGE, approved=True, verifying=verifying)
    reg.check(*scr.KEY_CURVE, approved=True, verifying=verifying)
    lcc = plan.get("load_case_change") or {}
    if lcc.get("change"):
        reg.check("PUT", "/db/POLC", approved=True, verifying=verifying)
    perf = plan.get("performance") or {}
    if perf.get("change"):
        from lcs.midas import gui_shell
        reg.check(*gui_shell.REGISTRY_KEY, approved=True, verifying=verifying)

    st = connection.status(client)
    setup = read_setup(client)
    if st["fingerprint"] != plan["model"]["fingerprint"] or setup["raw_fingerprint"] != plan["model"]["pushover_fingerprint"]:
        raise PlanError("계획을 만든 뒤 열린 모델 또는 푸시오버 설정이 바뀌었습니다. 계획을 다시 만드세요.",
                        {"plan": plan["model"], "current": {"fingerprint": st["fingerprint"],
                                                            "pushover_fingerprint": setup["raw_fingerprint"]}})

    done: list[dict] = []
    warnings: list = []
    t_all = time.perf_counter()
    if screen is None:
        screen = scr.PushoverScreen(log.dir)
    screen.start_abort_key()

    def record(name, **kw):
        done.append({"step": name, "elapsed_sec": round(time.perf_counter() - t_all, 1), **kw})
        log.write_json("progress.json", {"plan_id": plan["plan_id"], "done": done, "screen_steps": screen.steps})

    def pushover_analysis(label):
        t0 = time.perf_counter()
        resp = client.request("POST", "/doc/ANAL", {"Argument": {"TYPE": "Pushover"}}, timeout=timeout_sec, approved=True)
        res = read_results(client, log.dir, setup["load_cases"])
        warnings.extend(res["warnings"])
        record(label, via="API", seconds=round(time.perf_counter() - t0, 1), response=resp, results=res["cases"])
        if res["cases"] and all(c.get("rows", 0) == 0 for c in res["cases"]):
            warnings.append({"code": "NO_PUSHOVER_RESULT_ROWS",
                             "message": f"{label} 뒤 PO_DISP 결과 행이 없습니다. MIDAS 화면에서 해석 메시지를 확인하세요."})

    try:
        if lcc.get("change"):
            write_load_case(client, log, lcc, record, verifying)
            setup = read_setup(client)          # 결과 읽기는 바뀐 하중케이스 이름으로
        if perf.get("change"):
            write_performance(client, log, perf, record, warnings)

        if not plan.get("skip_analysis"):
            t0 = time.perf_counter()
            resp = client.request("POST", "/doc/ANAL", {"Argument": {}}, timeout=timeout_sec, approved=True)
            record("구조해석", via="API", seconds=round(time.perf_counter() - t0, 1), response=resp)

        screen.activate_midas()
        screen.initialize_hinges()
        record("평가 단계·힌지 초기화", via="GUI")

        pushover_analysis("푸시오버 해석 1회차")

        screen.activate_midas()
        screen.open_curve()
        screen.set_strength_degrading()
        deleted = screen.clear_additional_steps()
        screen.set_importance_factor(FIRST_PASS_FACTOR)
        screen.draw()
        screen.close_curve()
        record("성능곡선 1회차", via="GUI", importance_factor=FIRST_PASS_FACTOR, additional_steps_deleted=deleted)

        screen.update_hinges()
        record("힌지 갱신", via="GUI")

        pushover_analysis("푸시오버 해석 2회차")

        screen.activate_midas()
        screen.open_curve()
        screen.set_importance_factor(plan["importance_factor"])
        screen.draw()
        record("성능곡선 2회차", via="GUI", importance_factor=plan["importance_factor"])
    except LcsError as e:
        e.detail = {**(e.detail or {}), "completed_steps": [d["step"] for d in done], "screen_steps": screen.steps}
        raise
    finally:
        screen.stop_abort_key()

    return {"plan_id": plan["plan_id"], "recur_period": plan["recur_period"],
            "importance_factor": plan["importance_factor"],
            "performance": (perf or {}).get("label"), "direction": plan.get("direction"),
            "load_cases": [lc.get("name") for lc in setup["load_cases"]], "steps": done,
            "screen_steps": screen.steps, "total_sec": round(time.perf_counter() - t_all, 1),
            "warnings": warnings,
            "next": "MIDAS 의 Pushover Curve 창에서 성능점을 확인하세요 (창은 열어 둠)."}


def write_load_case(client: MidasClient, log: RunLog, lcc: dict, record, verifying: bool) -> None:
    """푸시오버 하중케이스 1개를 PUT 으로 바꾸고 다시 읽어 확인한다. 다르면 해석하지 않고 멈춘다."""
    from lcs.midas.services.model_write import same
    cur = connection._records(client.get("/db/POLC"), "POLC")
    if not same(cur.get(lcc["id"]), lcc["before"]):
        raise PlanError("계획을 만든 뒤 푸시오버 하중케이스가 바뀌었습니다. 계획을 다시 만드세요.",
                        {"plan": lcc["before"], "current": cur.get(lcc["id"])})
    log.write_json("backup_polc.json", {"id": lcc["id"], "record": lcc["before"]})
    resp = client.request("PUT", "/db/POLC", {"Assign": {lcc["id"]: lcc["after"]}}, approved=True, verifying=verifying)
    got = connection._records(client.get("/db/POLC"), "POLC").get(lcc["id"])
    diff = sorted(k for k in lcc["after"] if not same((got or {}).get(k), lcc["after"][k]))
    if diff:
        raise PlanError("푸시오버 하중케이스를 바꿨지만 다시 읽은 값이 계획과 다릅니다. 해석은 하지 않았습니다.",
                        {"differs": diff, "got": got, "wanted": lcc["after"], "backup": "backup_polc.json"})
    record("하중 방향 변경", via="API PUT /db/POLC", before=_lc_text(lcc["before"]), after=_lc_text(lcc["after"]),
           verified=True, response=resp)


def write_performance(client: MidasClient, log: RunLog, perf: dict, record, warnings: list) -> None:
    """평가방법 블록만 MGT Command Shell 로 입력하고, 다시 내보내 확인한다 (mgt_io.execute_block 과 같은 방식)."""
    from lcs.midas import gui_shell
    from lcs.midas.services import mgt_io
    before = _export(client, log, "backup.mgt")
    if _norm_lines(before.get(EVAL_BLOCK)) != _norm_lines(perf["current_lines"]):
        raise PlanError("계획을 만든 뒤 성능평가 방법이 바뀌었습니다. 계획을 다시 만드세요.",
                        {"plan": perf["current_lines"], "current": before.get(EVAL_BLOCK)})
    log.write_json("backup.json", {"block": EVAL_BLOCK, "lines": before.get(EVAL_BLOCK)})
    blocks = ([("UNIT", before["UNIT"])] if before.get("UNIT") else []) + [(EVAL_BLOCK, perf["desired_lines"])]
    text = gui_shell.build_text(blocks)
    (log.dir / "shell_input.mgt").write_bytes(text.encode(mgt_io.MGT_ENCODING))
    gui = _shell(text, log.dir)
    after = _export(client, log, "after_performance.mgt")
    got = after.get(EVAL_BLOCK)
    hb, ha = mgt_io._hash_others(before, EVAL_BLOCK), mgt_io._hash_others(after, EVAL_BLOCK)
    side = sorted(k for k in set(hb) | set(ha) if hb.get(k) != ha.get(k))
    if _norm_lines(got) != _norm_lines(perf["desired_lines"]):
        raise PlanError("성능수준을 입력했지만 다시 읽은 값이 계획과 다릅니다. 해석은 하지 않았습니다.",
                        {"desired": perf["desired_lines"], "got": got, "side_effects": side,
                         "restore": "backup.json 의 lines 를 MIDAS 에서 다시 입력"})
    if side:
        warnings.append({"code": "UNPLANNED_CHANGES",
                         "message": f"성능수준 입력 후 다른 블록 {len(side)}개가 달라졌습니다: {', '.join(side[:10])}"})
    record("성능수준 입력", via="GUI MGT_COMMAND_SHELL", before=perf["current_label"], after=perf["label"],
           verified=True, gui=gui)


def check(client: MidasClient, log: RunLog) -> dict:
    """조회 전용: 푸시오버 준비 상태와 현재 결과(있으면) 요약."""
    setup = read_setup(client)
    res = read_results(client, log.dir, setup["load_cases"])
    warnings = setup.pop("warnings") + res["warnings"]
    setup.pop("raw_fingerprint", None)
    ready = not any(w.get("code") in ("NO_PUSHOVER_LOAD_CASE", "NO_PUSHOVER_HINGE") for w in warnings)
    out = {"ready": ready, **setup, "results": res["cases"], "warnings": warnings}
    log.write_json("pushover_check.json", out)
    return out
