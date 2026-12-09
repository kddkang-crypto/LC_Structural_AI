"""지진하중 전체 흐름 (기존 Pushover_Seismic_Loads.py 의 run_process 대체, 화면 조작·클립보드 없음).

  0. 계획: 엑셀 입력 읽기 → 1차 Spectrum_Function → 1차 변경(고유치·스펙트럼 함수) 계산, G3·유효강성 점검
  ── 승인 1회 (협의 #23: 혼합 방식) ──
  1. 1차 적용 → 해석 → Mode_Shape 기록 → 질량참여율 판정
       90% 미달이면 Eigen 50·100·…·500 재시도   ← 멈추고 묻는다
  2. 2차 Spectrum_Function → 하중케이스 4개 적용 → 해석
  3. Mode_Shape·Story·Input 기록 → 고차모드_판정 → results.json
  멈추고 묻는 경우: Eigen 재시도, 계획에 없던 변경(알려진 것 제외), 엑셀 판정 ≠ Python 판정, 계획 후 모델 변경
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from lcs.core.runlog import RunLog, StepLog
from lcs.excel.workbook import SeismicWorkbook
from lcs.midas import mgt
from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError
from lcs.midas.services import analysis, connection, model_write, results
from lcs.workflows.seismic_loads import excel_sync, g3, judge

PLAN_VALID_MINUTES = 60
Ask = Callable[[str, dict], bool]


class RunStopped(LcsError):
    """사용자 판단이 필요해 멈춤 (비대화형 실행에서 질문이 생긴 경우 또는 사용자가 N 을 고른 경우)."""
    code = "RUN_STOPPED"


def _known_side_effect(se: dict, ops: list[dict]) -> bool:
    """알려진 MIDAS 자동 변경: 고유치 개수를 바꾸면 SPLC aUSEMODE 에 모드가 붙는다 (2026-12-03 실측). 2차에서 다시 쓴다."""
    eig_changed = any(o["key"] == "EIGV" for o in ops)
    return eig_changed and se.get("target") == "SPLC" and se.get("changed_fields") == ["aUSEMODE"]


def _g3_check(client: MidasClient, criteria: str) -> list[dict]:
    """G3 기본값 점검 (바꾸지 않고 경고만). 적설 질량은 Pf 판단이 필요해 비교에서 뺀다."""
    stld = connection._records(client.get("/db/STLD"), "STLD")
    dist = (connection._first_record(client.get("/db/UNIT"), "UNIT") or {}).get("DIST", "MM")
    want, _, _, _ = g3.desired(stld, dist, criteria if criteria in g3.PHI else "내진기준")
    cur = model_write._read_current(client)
    snow = {r.get("NAME") for r in stld.values() if g3.mass_source.is_snow(r)}
    out = []
    for key in ("PZEF", "LTOM", "DCON", "SRDF"):
        have = next(iter(model_write._records(cur, key).values()), None)
        w = want[key]
        if key == "LTOM" and have:
            have = {**have, "vLC": [x for x in have.get("vLC", []) if x.get("LCNAME") not in snow]}
        if have is None or not model_write.same({k: have.get(k) for k in w}, w):
            out.append({"code": "G3_DIFFERS", "target": key,
                        "message": f"G3 {model_write.LABELS.get(key, key)} 이(가) 기본값과 다릅니다. 필요하면 p3_apply_g3.bat 로 맞추세요",
                        "current": have, "default": w})
    return out


def stage1_ask_differs(stage1: list[dict]) -> list[dict]:
    """실행 전 묻는 기존 값 차이: 고유치 개수(EIGV)는 제외 (협의 #28)."""
    return [d for d in model_write.existing_differs(stage1) if d.get("target") != "EIGV"]


def make_plan(client: MidasClient, log: RunLog, workbook: str, eigen: int | None = None) -> dict:
    st = connection.status(client)
    wb = SeismicWorkbook(workbook)
    eigen_note = None
    if eigen is not None:
        before = wb.read_inputs().get("eigen")
        if before != eigen:
            wb.write_inputs({"eigen": eigen})
            wb.save()
            eigen_note = {"code": "EIGEN_SET", "message": f"엑셀 Eigen(F1) {before} → {eigen} (--eigen)"}
    inputs = wb.read_inputs()
    txt = wb.run_spectrum(1)
    (log.dir / "Spectrum_stage1.txt").write_text(txt, encoding="utf-8")
    conv = mgt.convert(txt)
    desired = {"EIGV": conv["EIGV"], "SPFC": conv["SPFC"]}
    current = model_write._read_current(client)
    ops = model_write.build_ops(current, desired)
    warnings = list(conv["warnings"]) + _g3_check(client, str(inputs.get("phi_criteria") or ""))
    if eigen_note:
        warnings.insert(0, eigen_note)
    try:
        from lcs.midas.services import mgt_io
        from lcs.workflows.seismic_loads import mass_source
        stld = connection._records(client.get("/db/STLD"), "STLD")
        chk = mgt_io.check_block(client, log, mass_source.effective_stiffness_lines(stld))
        if not chk["ok"]:
            warnings.append({"code": "EFFSTIFF_MISMATCH", "message": "유효강성 검토용 하중케이스가 규칙과 다릅니다 (p3_apply_effstiff.bat 로 입력)",
                             "missing": chk.get("missing"), "extra": chk.get("extra")})
    except LcsError as e:
        warnings.append({"code": "EFFSTIFF_CHECK_FAILED", "message": str(e)})
    stage1 = [model_write._op_summary(o) for o in ops]
    # 고유치 개수(EIGV)는 질량참여율로 프로그램이 정하는 값이라 묻지 않는다 (협의 #28). 스펙트럼 함수 등만 묻는다
    differs = stage1_ask_differs(stage1)
    if differs:
        warnings.insert(0, {"code": "EXISTING_DIFFERS",
                            "message": "모델에 이미 입력된 값과 다른 항목이 있습니다 (" + ", ".join(f"{d['target']} {d['name']}" for d in differs)
                                       + "). 현재 → 변경을 확인하세요. 협의 #26"})
    if inputs.get("fv80") and str(inputs.get("site")).upper() != "S4":
        warnings.append({"code": "FV80_NOT_S4", "message": "Fv 80% 는 S4 지반에만 적용합니다 (협의 #3). 엑셀 E6 확인"})

    plan = {
        "plan_id": log.run_id, "action": "seismic_run",
        "created": datetime.now().isoformat(timespec="seconds"),
        "valid_until": (datetime.now() + timedelta(minutes=PLAN_VALID_MINUTES)).isoformat(timespec="seconds"),
        "workbook": str(wb.path),
        "inputs": inputs,
        "model": {"fingerprint": st["fingerprint"], "targets_fingerprint": model_write._fp(current),
                  "stories": [s.get("story_name") for s in st.get("stories", [])]},
        "stage1_changes": stage1,
        "existing_differs": differs,
        "stage2": "1차 해석 결과로 모드를 정한 뒤 하중케이스 4개(Rx, Ry, Rx_PO, Ry_PO)를 입력",
        "eigen_policy": f"질량참여율 90% 미달 시 Eigen {judge.EIGEN_RETRY[0]}→…→{judge.EIGEN_RETRY[-1]} 재시도 (매번 묻고 진행)",
        "analyses": "1차 1회(+재시도마다 1회) + 2차 1회",
        "warnings": warnings,
    }
    log.write_json("plan.json", plan)
    return plan


def load_plan(runs_dir: Path, plan_id: str) -> dict:
    p = Path(runs_dir) / plan_id / "plan.json"
    if not p.exists():
        raise analysis.PlanError(f"계획을 찾을 수 없습니다: {plan_id}", {"path": str(p)})
    plan = json.loads(p.read_text(encoding="utf-8"))
    if plan.get("action") != "seismic_run":
        raise analysis.PlanError("지진하중 실행 계획이 아닙니다.", {"plan_id": plan_id})
    if datetime.now() > datetime.fromisoformat(plan["valid_until"]):
        raise analysis.PlanError(f"계획 유효시간({PLAN_VALID_MINUTES}분)이 지났습니다. 계획을 다시 만드세요.", {"plan_id": plan_id})
    return plan


class _Runner:
    def __init__(self, client: MidasClient, log: RunLog, plan: dict, ask: Ask, timeout: float):
        self.c, self.log, self.plan, self.ask, self.timeout = client, log, plan, ask, timeout
        self.seq, self.steps = 0, []
        self.pre_splc: dict = {}
        self.wb = SeismicWorkbook(plan["workbook"])

    def step(self, name: str) -> StepLog:
        self.seq += 1
        sl = StepLog(self.log, self.seq, name)
        self.c.runlog = sl
        return sl

    def confirm(self, question: str, detail: dict) -> None:
        self.steps.append({"step": "질문", "question": question, "detail": detail})
        if not self.ask(question, detail):
            raise RunStopped(question, {"detail": detail, "steps": self.steps})

    def _ask_if_existing_differs(self, desired: dict) -> None:
        """2차 하중케이스: 실행 전 모델에 같은 이름이 있고 값이 다르면 묻는다 (협의 #26).
        1차 변경(고유치·스펙트럼 함수)은 계획에 existing_differs 로 보여 주고 계획 승인 때 확인한다."""
        pre = {r.get("NAME"): r for r in (self.pre_splc or {}).values()}
        diffs = []
        for after in desired.get("SPLC") or []:
            before = pre.get(after.get("NAME"))
            if before is None:
                continue
            fields = model_write._changed_fields(before, after)
            if fields:
                diffs.append(model_write._op_summary({"key": "SPLC", "method": "PUT", "id": "", "name": after.get("NAME"),
                                                      "before": before, "after": after, "changed_fields": fields}))
        if diffs:
            self.confirm("하중케이스가 모델에 이미 입력된 값과 다릅니다. 입력값으로 바꿀까요?", {"existing_differs": diffs})

    def apply(self, desired: dict, label: str) -> dict:
        if desired.get("SPLC"):
            self._ask_if_existing_differs(desired)
        sl = self.step(f"{label}_apply")
        p = model_write.make_plan(self.c, sl, desired, {"type": "seismic_run", "stage": label}, [], [])
        if p["no_change"]:
            self.steps.append({"step": f"{label} 적용", "result": "바꿀 항목 없음", "dir": str(sl.dir)})
            return {"applied": []}
        r = model_write.execute(self.c, sl, p)
        if not r["all_verified"]:
            raise RunStopped(f"{label} 적용 후 재확인 실패", {"result": r})
        unknown = [s for s in r.get("side_effects", []) if not _known_side_effect(s, p["ops"])]
        self.steps.append({"step": f"{label} 적용", "changes": p["changes"], "side_effects": r.get("side_effects"),
                           "dir": str(sl.dir)})
        if unknown:
            self.confirm("계획에 없던 모델 변경이 생겼습니다. 계속할까요?", {"side_effects": unknown})
        return r

    def analyze(self, label: str, check_table: str = "EIGENVALUEMODE") -> dict:
        """해석 완료 확인 표: 1차·Eigen 재시도는 고유치 표 (스펙트럼 하중케이스가 아직 없을 수 있어
        층전단력 표를 기다리면 시간 초과까지 멈춘다), 2차는 층전단력(RS) 표."""
        sl = self.step(f"{label}_analyze")
        p = analysis.make_plan(self.c, sl)
        r = analysis.execute(self.c, p, self.timeout, check_table=check_table)
        self.steps.append({"step": f"{label} 해석", "sec": r.get("total_sec"), "dir": str(sl.dir)})
        return r

    def modal(self, label: str) -> dict:
        sl = self.step(f"{label}_modal")
        raw = results.get_modal_raw(self.c)
        sl.write_json("eigen_table.json", raw)
        m = excel_sync.write_modal(self.wb, raw)
        self.wb.save()
        eig = connection._first_record(self.c.get("/db/EIGV"), "EIGV") or {}
        mass = judge.judge_mass_participation(m["modal"], int(eig.get("iFREQ") or m["modal"]["mode_count"]))
        self.steps.append({"step": f"{label} 질량참여율", "eigen": mass["eigen_modes"], "ok": mass["ok"],
                           "totals": {d: v["total_sum"] for d, v in m["modal"]["summary"].items()},
                           "excel_modes": m["excel_modes"], "dir": str(sl.dir)})
        if m["diffs"]:
            self.confirm("Mode_Shape 엑셀 판정과 Python 판정이 다릅니다. 계속할까요?", {"diffs": m["diffs"]})
        return {"mass": mass, "modal": m}

    def run(self) -> dict:
        # 계획 이후 모델이 바뀌었으면 멈춘다
        st = connection.status(self.c)
        if st["fingerprint"] != self.plan["model"]["fingerprint"] or \
                model_write._fp(model_write._read_current(self.c)) != self.plan["model"]["targets_fingerprint"]:
            raise analysis.PlanError("계획을 만든 뒤 모델이 바뀌었습니다. 계획을 다시 만드세요.", {"plan_id": self.plan["plan_id"]})
        self.pre_splc = model_write._records(model_write._read_current(self.c), "SPLC")  # 실행 전 하중케이스 (협의 #26)

        # 1차: 계획 때 만든 Spectrum_stage1.txt 그대로 적용
        stage1 = mgt.convert((self.log.dir.parent / self.plan["plan_id"] / "Spectrum_stage1.txt").read_text(encoding="utf-8"))
        self.apply({"EIGV": stage1["EIGV"], "SPFC": stage1["SPFC"]}, "1차")
        self.analyze("1차")
        m = self.modal("1차")
        while not m["mass"]["ok"]:
            nxt = m["mass"]["next_eigen_modes"]
            if nxt is None:
                raise RunStopped(f"Eigen {m['mass']['eigen_modes']}개로도 질량참여율 90% 미달 — 상한 500개 도달, 중단",
                                 {"short": m["mass"]["short_directions"], "steps": self.steps})
            self.confirm(f"질량참여율 90% 미달 {m['mass']['short_directions']}. Eigen {nxt}개로 다시 해석할까요?",
                         {"current_eigen": m["mass"]["eigen_modes"], "next_eigen": nxt})
            self.wb.write_inputs({"eigen": nxt})
            t = self.wb.run_spectrum(1)
            sl = self.step(f"eigen{nxt}_spectrum")
            (sl.dir / "Spectrum.txt").write_text(t, encoding="utf-8")
            conv = mgt.convert(t)
            self.apply({"EIGV": conv["EIGV"], "SPFC": conv["SPFC"]}, f"eigen{nxt}")
            self.analyze(f"eigen{nxt}")
            m = self.modal(f"eigen{nxt}")

        # 2차: 엑셀이 Mode_Shape 로 정한 모드로 하중케이스 생성
        t2 = self.wb.run_spectrum(2)
        sl = self.step("2차_spectrum")
        (sl.dir / "Spectrum.txt").write_text(t2, encoding="utf-8")
        conv2 = mgt.convert(t2)
        self.apply({"SPLC": conv2["SPLC"]}, "2차")
        self.analyze("2차", check_table="STORY_SHEAR_FOR_RS")
        m2 = self.modal("2차")

        sl = self.step("2차_story_shear")
        stor = connection._records(self.c.get("/db/STOR"), "STOR")
        raw_shear = results.get_story_shear_raw(self.c)
        sl.write_json("shear_table.json", raw_shear)
        s = excel_sync.write_shear(self.wb, stor, raw_shear)
        self.wb.save()
        self.steps.append({"step": "고차모드 판정", "dir": str(sl.dir)})
        if s["diffs"]:
            self.confirm("고차모드 엑셀 판정과 Python 판정이 다릅니다. 계속할까요?", {"diffs": s["diffs"]})

        # AI 용 결과 파일
        from lcs.workflows.seismic_loads.check import run_check
        self.c.runlog = self.log
        summary = run_check(self.c, self.log)
        hm = s["higher_mode"]
        higher = any(h["x_judge"] == "고차모드" or h["y_judge"] == "고차모드" for h in hm)
        out = {"plan_id": self.plan["plan_id"], "workbook": self.plan["workbook"],
               "eigen_modes": m2["mass"]["eigen_modes"],
               "mass_participation": {d: v["total_sum"] for d, v in m2["modal"]["modal"]["summary"].items()},
               "excel_modes": m2["modal"]["excel_modes"],
               "higher_mode": [{k: (round(h[k], 4) if isinstance(h[k], float) else h[k])
                                for k in ("story", "x_ratio", "x_judge", "y_ratio", "y_judge")} for h in hm],
               "procedure": "선형동적절차 적용조건 점검 필요 (협의 #19)" if higher else "비선형정적절차",
               "results_file": summary["results_file"], "steps": self.steps,
               "excel_equals_python": not (m2["modal"]["diffs"] or s["diffs"])}
        self.log.write_json("run_summary.json", out)
        return out


def execute(client: MidasClient, log: RunLog, plan: dict, ask: Ask, timeout: float = 1800.0) -> dict:
    return _Runner(client, log, plan, ask, timeout).run()
