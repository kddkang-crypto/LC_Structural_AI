"""명령어 진입점.

사용법 (프로젝트 폴더에서):
    python -m lcs config check
    python -m lcs midas status
    python -m lcs midas probe [--include-large]
    python -m lcs midas endpoints
    python -m lcs midas table-probe
    python -m lcs seismic check

모든 명령은 같은 형식의 JSON 을 출력하고, run 폴더의 result.json 에도 저장한다.
종료 코드: 0 성공 / 1 실패 / 2 승인 필요(쓰기 기능에서 사용 예정)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from dataclasses import asdict

from lcs import __version__
from lcs.core.config import load_settings
from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError
from lcs.midas.registry import Registry
from lcs.midas.services import analysis, connection, model_write, results

EXIT_OK, EXIT_FAIL, EXIT_NEEDS_APPROVAL = 0, 1, 2


def _envelope(status, step, data=None, warnings=None, error=None, run_id=None, run_dir=None):
    return {"status": status, "step": step, "run_id": run_id, "run_dir": run_dir,
            "version": __version__, "data": data or {}, "warnings": warnings or [], "error": error}


def _emit(env: dict) -> None:
    text = json.dumps(env, ensure_ascii=False, indent=2)
    try:
        sys.stdout.write(text + "\n")
    except UnicodeEncodeError:
        sys.stdout.buffer.write((text + "\n").encode("utf-8"))


def _console_confirm(question: str, env: dict) -> bool:
    """사람이 콘솔에서 계획을 보고 Y/N 으로 승인 (--interactive). GUI 는 CONFIRM 을 바꿔 끼운다."""
    _emit(env)
    return input(f"\n{question} (Y/N): ").strip().upper() == "Y"


def _console_ask(question: str, detail: dict) -> bool:
    """실행 중간 질문 (seismic run --interactive)."""
    print("\n[질문] " + question)
    print(json.dumps(detail, ensure_ascii=False, indent=2, default=str)[:3000])
    return input("계속할까요? (Y/N): ").strip().upper() == "Y"


# 사람 승인 창구. 기본은 콘솔, GUI(lcs.gui)는 대화상자로 바꾼다. 에이전트는 --interactive 를 쓰지 않으므로 거치지 않는다.
CONFIRM = _console_confirm
ASK = _console_ask


def _cmd_config_check(args) -> dict:
    s = load_settings(require_key=False)
    return {
        "base_url": s.midas.base_url,
        "mapi_key_set": bool(s.midas.mapi_key),
        "timeout_sec": s.midas.timeout_sec,
        "retries": s.midas.retries,
        "runs_dir": str(s.runs_dir),
        "endpoints_file": str(s.endpoints_file),
        "endpoint_count": len(Registry.load(s.endpoints_file).all()),
    }


def _cmd_endpoints(args) -> dict:
    s = load_settings(require_key=False)
    reg = Registry.load(s.endpoints_file)
    return {"endpoints": [asdict(e) for e in sorted(reg.all(), key=lambda e: (e.path, e.method))]}


def _run_with_client(step: str, fn, pass_log: bool = False):
    s = load_settings()
    log = RunLog(s.runs_dir, step.replace(" ", "_").replace("-", "_"))
    reg = Registry.load(s.endpoints_file)
    client = MidasClient(s.midas.base_url, s.midas.mapi_key, reg, log,
                         timeout_sec=s.midas.timeout_sec, retries=s.midas.retries)
    try:
        data = fn(client, log) if pass_log else fn(client)
        warnings = data.pop("warnings", []) if isinstance(data, dict) else []
        if isinstance(data, dict) and data.get("ok_count") == 0 and data.get("fail_count", 0) > 0:
            env = _envelope("failed", step, data, warnings,
                            error={"code": "ALL_ENDPOINTS_FAILED", "message": "조회한 엔드포인트가 모두 실패했습니다.", "detail": {}},
                            run_id=log.run_id, run_dir=str(log.dir))
            log.write_json("result.json", env)
            return env, EXIT_FAIL
        env = _envelope("ok", step, data, warnings, run_id=log.run_id, run_dir=str(log.dir))
        code = EXIT_OK
    except LcsError as e:
        env = _envelope("failed", step, error=e.to_dict(), run_id=log.run_id, run_dir=str(log.dir))
        code = EXIT_FAIL
    log.write_json("result.json", env)
    return env, code


def _cmd_analyze(args, step):
    s = load_settings()
    timeout = float(getattr(s.midas, "analysis_timeout_sec", 1800))
    if args.approve:
        plan = analysis.load_plan(s.runs_dir, args.approve)
        return _run_with_client(step, lambda c: analysis.execute(c, plan, timeout))

    env, code = _run_with_client(step + " plan", lambda c, log: {"plan": analysis.make_plan(c, log)}, pass_log=True)
    if code != EXIT_OK:
        return env, code
    plan = env["data"]["plan"]
    if not args.interactive:
        env["status"] = "needs_approval"
        env["data"]["next"] = f"python -m lcs midas analyze --approve {plan['plan_id']}"
        return env, EXIT_NEEDS_APPROVAL

    if not CONFIRM("위 내용으로 해석을 실행할까요?", env):
        env["status"] = "cancelled"
        return env, EXIT_FAIL
    return _run_with_client(step, lambda c: analysis.execute(c, plan, timeout))


def _cmd_save(args, step):
    from lcs.midas.services import doc_save
    s = load_settings()
    verifying = bool(args.verify_endpoints)
    if args.approve:
        plan = model_write.load_plan(s.runs_dir, args.approve, action="doc_save")
        return _run_with_client(step, lambda c, log: doc_save.execute(c, log, plan, verifying), pass_log=True)
    env, code = _run_with_client(step + " plan", lambda c, log: {"plan": doc_save.make_plan(c, log, args.save_as, args.expect_file)},
                                 pass_log=True)
    if code != EXIT_OK:
        return env, code
    env["status"] = "needs_approval"
    env["data"]["next"] = f"python -m lcs midas save --approve {env['data']['plan']['plan_id']}" + (
        " --verify-endpoints" if verifying else "")
    return env, EXIT_NEEDS_APPROVAL


def _read_text(path: str) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _cmd_model_write(args, step):
    """apply-mgt / restore 공통: 계획 → (승인) → 백업·적용·재확인."""
    from lcs.midas import mgt
    from lcs.midas.errors import ConfigError
    s = load_settings()
    verifying = bool(getattr(args, "verify_endpoints", False))

    if args.approve:
        plan = model_write.load_plan(s.runs_dir, args.approve)
        return _run_with_client(step, lambda c, log: model_write.execute(c, log, plan, verifying), pass_log=True)

    if args.cmd == "apply-g3":
        from lcs.workflows.seismic_loads import g3

        def _g3_plan(c, log):
            stld = connection._records(c.get("/db/STLD"), "STLD")
            dist = (connection._first_record(c.get("/db/UNIT"), "UNIT") or {}).get("DIST", "MM")
            crit = {"design": "설계기준", "diagnosis": "진단기준", "seismic": "내진기준"}.get(args.criteria, args.criteria)
            want, not_applied, warns, info = g3.desired(stld, dist, crit, args.snow_pf)
            plan = model_write.make_plan(c, log, want, {"type": "g3", **info}, [], warns)
            plan["not_applied"] = not_applied
            log.write_json("plan.json", plan)
            return {"plan": plan}
        env, code = _run_with_client(step + " plan", _g3_plan, pass_log=True)
        return _finish_write_plan(args, env, code, verifying, step)

    if args.cmd == "apply-mgt":
        if not Path(args.txt).exists():
            raise ConfigError(f"MGT 파일이 없습니다: {args.txt}", {"path": args.txt})
        conv = mgt.convert(_read_text(args.txt))
        desired = {k: conv[k] for k in ("EIGV", "SPFC", "SPLC")}
        source = {"type": "mgt", "path": str(Path(args.txt).resolve()),
                  "blocks": {"EIGV": bool(conv["EIGV"]), "SPFC": len(conv["SPFC"]), "SPLC": len(conv["SPLC"])}}
        unsupported, warns = conv["unsupported"], conv["warnings"]
    else:
        if not args.from_run:
            raise ConfigError("복원할 적용 run 을 --from 으로 지정하세요.", {})
        desired, notes = model_write.desired_from_backup(s.runs_dir, args.from_run)
        source = {"type": "backup", "run_id": args.from_run}
        unsupported, warns = [], notes

    env, code = _run_with_client(step + " plan",
                                 lambda c, log: {"plan": model_write.make_plan(c, log, desired, source, unsupported, warns)},
                                 pass_log=True)
    return _finish_write_plan(args, env, code, verifying, step)


def _finish_write_plan(args, env, code, verifying, step):
    if code != EXIT_OK:
        return env, code
    plan = env["data"]["plan"]
    view = {k: v for k, v in plan.items() if k != "ops"}
    env["data"]["plan"] = view
    if plan["no_change"]:
        env["data"]["message"] = ("기본값이 이미 입력되어 있습니다. 바꿀 항목이 없습니다." if args.cmd == "apply-g3"
                                  else "모델이 이미 원하는 상태입니다. 바꿀 항목이 없습니다.")
        return env, EXIT_OK
    if not args.interactive:
        env["status"] = "needs_approval"
        flag = " --verify-endpoints" if verifying else ""
        env["data"]["next"] = f"python -m lcs midas {args.cmd} --approve {plan['plan_id']}{flag}"
        return env, EXIT_NEEDS_APPROVAL

    if not CONFIRM("위 변경 내용을 모델에 적용할까요? 적용 전 현재 값은 백업됩니다.", env):
        env["status"] = "cancelled"
        return env, EXIT_FAIL
    return _run_with_client(step, lambda c, log: model_write.execute(c, log, plan, verifying), pass_log=True)


def _cmd_effstiff(args, step):
    from lcs.midas.services import mgt_io
    from lcs.workflows.seismic_loads import mass_source
    s = load_settings()
    verifying = bool(args.verify_endpoints)
    if args.approve:
        plan = model_write.load_plan(s.runs_dir, args.approve, action="mgt_block")
        return _run_with_client(step, lambda c, log: mgt_io.execute_block(c, log, plan, verifying), pass_log=True)

    def _plan(c, log):
        if args.restore_from:
            lines = mgt_io.lines_from_backup(s.runs_dir, args.restore_from)
            src = {"type": "backup", "run_id": args.restore_from}
        else:
            stld = connection._records(c.get("/db/STLD"), "STLD")
            lines = mass_source.effective_stiffness_lines(stld)
            src = {"type": "rule", "rule": "협의 #21: 고정하중 전부 × 1.0, 활하중 전부 × 0.25"}
        notes = []
        if args.via == "shell":
            notes.append({"code": "GUI_AUTOMATION",
                          "message": "적용 중 MIDAS 화면을 자동으로 조작합니다 (Ctrl+F12 MGT Command Shell). "
                                     "끝날 때까지 마우스·키보드를 건드리지 마세요. 중단하려면 마우스를 화면 왼쪽 위 모서리로"})
        return {"plan": mgt_io.make_block_plan(c, log, lines, src, notes, method=args.via)}
    env, code = _run_with_client(step + " plan", _plan, pass_log=True)
    if code != EXIT_OK:
        return env, code
    plan = env["data"]["plan"]
    if plan["no_change"]:
        # 입력하지 않으므로 화면 자동조작 안내(GUI_AUTOMATION)는 빼고, 이미 입력되어 있다는 것만 알린다
        plan["warnings"] = [w for w in plan.get("warnings", []) if w.get("code") != "GUI_AUTOMATION"]
        cur = " / ".join(plan.get("current_lines") or [])
        env["data"]["message"] = f"유효강성 하중케이스가 이미 입력되어 있습니다 ({cur}). 바꿀 항목이 없습니다."
        return env, EXIT_OK
    if not args.interactive:
        env["status"] = "needs_approval"
        env["data"]["next"] = f"python -m lcs midas apply-effstiff --approve {plan['plan_id']}" + (
            " --verify-endpoints" if verifying else "")
        return env, EXIT_NEEDS_APPROVAL
    how = "MGT Command Shell 화면 자동조작으로" if plan.get("method") == "shell" else "MGT 가져오기로"
    if not CONFIRM(f"위 변경 내용을 {how} 적용할까요? 적용 전 모델을 MGT 로 백업합니다.", env):
        env["status"] = "cancelled"
        return env, EXIT_FAIL
    return _run_with_client(step, lambda c, log: mgt_io.execute_block(c, log, plan, verifying), pass_log=True)


def _cmd_pushover_run(args, step):
    from lcs.workflows.pushover import run as prun
    s = load_settings()
    timeout = float(getattr(s.midas, "analysis_timeout_sec", 3600))
    verifying = bool(args.verify_endpoints)
    if args.approve:
        plan = prun.load_plan(s.runs_dir, args.approve)
        return _run_with_client(step, lambda c, log: prun.execute(c, log, plan, verifying, timeout_sec=timeout),
                                pass_log=True)
    env, code = _run_with_client(step + " plan",
                                 lambda c, log: {"plan": prun.make_plan(c, log, args.period, args.skip_analysis,
                                                                         args.performance, args.direction)},
                                 pass_log=True)
    if code != EXIT_OK:
        return env, code
    plan = env["data"]["plan"]
    if not args.interactive:
        env["status"] = "needs_approval"
        env["data"]["next"] = f"python -m lcs pushover run --approve {plan['plan_id']}" + (
            " --verify-endpoints" if verifying else "")
        return env, EXIT_NEEDS_APPROVAL
    perf = (plan.get("performance") or {}).get("label")
    if not CONFIRM(f"위 순서로 푸시오버 해석을 실행할까요? (재현주기 {plan['recur_period']}년, Ie {plan['importance_factor']}"
                   + (f", 성능수준 {perf}" if perf else "") + (f", 방향 {plan['direction']}" if plan.get("direction") else "")
                   + ") "
                   "실행 중 마우스·키보드를 건드리지 마세요.", env):
        env["status"] = "cancelled"
        return env, EXIT_FAIL
    return _run_with_client(step, lambda c, log: prun.execute(c, log, plan, verifying, timeout_sec=timeout), pass_log=True)


def _cmd_seismic_run(args, step):
    from lcs.core.config import PROJECT_ROOT
    from lcs.workflows.seismic_loads import run as srun
    s = load_settings()
    timeout = float(getattr(s.midas, "analysis_timeout_sec", 1800))
    wbp = Path(args.workbook)
    wbp = wbp if wbp.is_absolute() else PROJECT_ROOT / wbp

    if args.approve:
        plan = srun.load_plan(s.runs_dir, args.approve)
        return _run_with_client(step, lambda c, log: srun.execute(c, log, plan, lambda q, d: False, timeout), pass_log=True)

    env, code = _run_with_client(step + " plan", lambda c, log: {"plan": srun.make_plan(c, log, str(wbp), args.eigen)}, pass_log=True)
    if code != EXIT_OK:
        return env, code
    plan = env["data"]["plan"]
    if not args.interactive:
        env["status"] = "needs_approval"
        env["data"]["next"] = f"python -m lcs seismic run --approve {plan['plan_id']}"
        return env, EXIT_NEEDS_APPROVAL
    if not CONFIRM("위 계획으로 지진하중 전체 흐름을 실행할까요? 단계마다 백업·재확인하고, 판단이 필요하면 멈추고 묻습니다.", env):
        env["status"] = "cancelled"
        return env, EXIT_FAIL
    return _run_with_client(step, lambda c, log: srun.execute(c, log, plan, lambda q, d: ASK(q, d), timeout), pass_log=True)


def _run_local(step: str, fn):
    """MIDAS 접속 없이 실행하는 명령(엑셀 등)의 기록·출력 형식을 맞춘다."""
    from lcs.core.config import PROJECT_ROOT
    log = RunLog(PROJECT_ROOT / "runs", step.replace(" ", "_").replace("-", "_"))
    try:
        data = fn(log)
        warnings = data.pop("warnings", []) if isinstance(data, dict) else []
        env, code = _envelope("ok", step, data, warnings, run_id=log.run_id, run_dir=str(log.dir)), EXIT_OK
    except LcsError as e:
        env, code = _envelope("failed", step, error=e.to_dict(), run_id=log.run_id, run_dir=str(log.dir)), EXIT_FAIL
    log.write_json("result.json", env)
    return env, code


def _cmd_excel(args, step):
    from lcs.core.config import PROJECT_ROOT
    from lcs.excel.workbook import SeismicWorkbook, ExcelError, SPECTRUM_TXT
    from lcs.midas import mgt as mgt_mod

    def _abs(p):
        p = Path(p)
        return p if p.is_absolute() else PROJECT_ROOT / p

    if args.cmd == "prepare":
        def _prep(log):
            import shutil
            folder = _abs(args.folder)
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / "00 Pushover_Seismic_Loads.xlsm"
            if target.exists():
                return {"workbook": str(target), "copied": False, "message": "기존 파일 사용"}
            if not Path(args.source).exists():
                raise ExcelError(f"원본 엑셀이 없습니다: {args.source}", {"path": args.source})
            shutil.copy2(args.source, target)
            return {"workbook": str(target), "copied": True, "source": args.source}
        return _run_local(step, _prep)

    wbpath = _abs(args.workbook)
    if args.cmd == "set-input":
        from lcs.excel.workbook import normalize_inputs
        vals = normalize_inputs({k: getattr(args, k) for k in ("design_spectrum", "zone", "ie", "r", "s", "site",
                                                              "fv80", "eigen", "phi_criteria")})
        if not vals:
            raise ExcelError("바꿀 입력값이 없습니다. --r 3 처럼 옵션을 주세요.", {})

        def _set(log):
            wb = SeismicWorkbook(wbpath)
            before = wb.read_inputs()
            changed = wb.set_inputs(vals)
            return {"workbook": str(wbpath), "changed": changed,
                    "inputs": {k: before.get(k) if k not in vals else vals[k] for k in vals},
                    "calc": {k: v for k, v in wb.read_inputs().items() if k in ("sds", "fa", "sd1", "fv")}}
        return _run_local(step, _set)
    if args.cmd == "check":
        return _run_local(step, lambda log: {"workbook": str(wbpath), "inputs": SeismicWorkbook(wbpath).read_inputs()})

    if args.cmd == "spectrum":
        def _spec(log):
            wb = SeismicWorkbook(wbpath)
            txt = wb.run_spectrum(args.stage)
            (log.dir / "Spectrum.txt").write_text(txt, encoding="utf-8")
            conv = mgt_mod.convert(txt)
            return {"workbook": str(wbpath), "stage": args.stage, "spectrum_txt": str(SPECTRUM_TXT),
                    "inputs": wb.read_inputs(),
                    "blocks": {"EIGV": conv["EIGV"], "SPFC": [{"NAME": f.get("NAME"), "points": len(f.get("aFUNC", []))}
                                                             for f in conv["SPFC"]],
                               "SPLC": [{"NAME": c.get("NAME"),
                                         "modes": [i + 1 for i, u in enumerate(c.get("aUSEMODE") or []) if u.get("bUSE")]}
                                        for c in conv["SPLC"]]},
                    "unsupported": conv["unsupported"], "warnings": conv["warnings"]}
        return _run_local(step, _spec)

    if args.cmd == "fill-results":
        from lcs.workflows.seismic_loads import excel_sync
        return _run_with_client(step, lambda c, log: excel_sync.fill_results(c, log, str(wbpath)), pass_log=True)
    raise ExcelError(f"알 수 없는 명령: {args.cmd}", {})


def snow_inputs(args) -> dict:
    """snow calc 인자 → calc.calculate 입력."""
    inp = {"sg": args.sg, "mountain": args.mountain, "exposure": args.exposure, "deciduous": args.deciduous,
           "heated": not args.unheated, "importance": args.importance, "roof": args.roof, "slope": args.slope,
           "eave_slope": args.eave_slope, "eave_adjacent": args.eave_adjacent, "slippery": args.slippery, "eave_to_ridge": args.eave_to_ridge,
           "roof_live": args.roof_live, "valley_rise": args.valley_rise}
    if args.drift_lu is not None or args.drift_height is not None:
        inp["drift"] = {"upper_length": args.drift_lu, "height_diff": args.drift_height,
                        "low_length": args.drift_low_length, "separation": args.drift_separation}
    if args.parapet_height is not None or args.parapet_lu is not None:
        inp["parapet"] = {"height": args.parapet_height, "lu": args.parapet_lu}
    if args.sliding_slope is not None or args.sliding_width is not None:
        inp["sliding"] = {"upper_slope": args.sliding_slope, "upper_width": args.sliding_width,
                          "separation": args.sliding_separation, "upper_heated": not args.unheated}
    return inp


def _cmd_snow(args, step):
    from lcs.workflows.snow_load import calc as snow

    def _calc(log):
        r = snow.calculate(snow_inputs(args))
        md = snow.to_markdown(r)
        log.write_json("snow.json", r)
        (log.dir / "snow.md").write_text(md, encoding="utf-8")
        summary = {k: r[k] for k in ("roof_text", "sg", "ce", "ct", "is", "cs", "sf", "ss", "rain", "min", "balanced",
                                     "roof_live", "snow_governs",
                                     "unbalanced", "partial", "overhang", "gamma", "drift", "parapet", "sliding")}
        return {"summary": summary, "notes": r["notes"], "report": md, "report_file": str(log.dir / "snow.md")}
    return _run_local(step, _calc)


def _save_early_failure(step: str, env: dict) -> None:
    """run 폴더를 만들기 전에 실패한 경우(설정 오류 등)에도 기록을 남긴다."""
    if env.get("run_dir"):
        return
    try:
        from lcs.core.config import PROJECT_ROOT
        log = RunLog(PROJECT_ROOT / "runs", step.replace(" ", "_").replace("-", "_") + "_failed")
        env["run_id"], env["run_dir"] = log.run_id, str(log.dir)
        log.write_json("result.json", env)
    except Exception:
        pass


def main(argv=None) -> int:
    env, code = run(argv)
    _emit(env)
    return code


def run(argv=None) -> tuple[dict, int]:
    """명령을 실행하고 (결과 JSON, 종료 코드) 를 돌려준다. 출력은 하지 않는다 (GUI 가 직접 부를 때 사용)."""
    p = argparse.ArgumentParser(prog="lcs", description="LC_Structural_AI 명령어")
    sub = p.add_subparsers(dest="group", required=True)

    pc = sub.add_parser("config", help="설정 확인")
    pc_sub = pc.add_subparsers(dest="cmd", required=True)
    pc_sub.add_parser("check", help="설정 파일과 MAPI-Key 등록 여부 확인 (MIDAS 접속 안 함)")

    pm = sub.add_parser("midas", help="MIDAS API 조회")
    pm_sub = pm.add_subparsers(dest="cmd", required=True)
    pm_sub.add_parser("status", help="연결, 단위, 층 정보, 모델 지문 확인 (조회 전용)")
    pp = pm_sub.add_parser("probe", help="조회 엔드포인트를 모두 호출해 응답 구조 기록 (조회 전용)")
    pp.add_argument("--include-large", action="store_true", help="절점/요소처럼 큰 응답도 포함")
    pm_sub.add_parser("endpoints", help="엔드포인트 목록과 검증 상태 출력")
    pt = pm_sub.add_parser("table-probe", help="결과 표(/post/TABLE) 요청 형식 탐색 (조회 전용, P2)")
    pt.add_argument("--round", type=int, default=2, choices=[1, 2], help="탐색 회차 (기본 2)")
    pa = pm_sub.add_parser("analyze", help="해석 실행. 옵션 없이 실행하면 계획만 작성 (승인 필요)")
    g = pa.add_mutually_exclusive_group()
    g.add_argument("--approve", metavar="PLAN_ID", help="승인된 계획으로 해석 실행")
    g.add_argument("--interactive", action="store_true", help="콘솔에서 Y 입력으로 승인 후 바로 실행")

    pw = pm_sub.add_parser("apply-mgt", help="MGT 텍스트(Spectrum.txt)의 고유치·스펙트럼 함수·하중케이스를 API 로 입력 (승인 필요)")
    pw.add_argument("--txt", default=r"C:\TXT\Spectrum.txt", help=r"MGT 텍스트 파일 (기본 C:\TXT\Spectrum.txt)")
    gw = pw.add_mutually_exclusive_group()
    gw.add_argument("--approve", metavar="PLAN_ID", help="승인된 계획으로 적용")
    gw.add_argument("--interactive", action="store_true", help="콘솔에서 Y 입력으로 승인 후 바로 적용")
    pw.add_argument("--verify-endpoints", action="store_true",
                    help="검증 전(candidate) 쓰기 API 사용을 허용하는 검증 실행. 재확인 통과 시 검증 근거가 됨")
    pe = pm_sub.add_parser("apply-effstiff",
                           help="유효강성 검토용 하중케이스(1.0D+0.25L+0.2S)를 MGT Command Shell 화면 자동조작으로 입력 (승인 필요)")
    pe.add_argument("--restore-from", metavar="RUN_ID", help="이 적용 run 의 백업 값으로 되돌리는 계획 작성")
    pe.add_argument("--via", choices=["shell", "import"], default="shell",
                    help="입력 방식. shell = MGT Command Shell 화면 자동조작(기본), import = /doc/IMPORTMXT (rejected)")
    ge = pe.add_mutually_exclusive_group()
    ge.add_argument("--approve", metavar="PLAN_ID")
    ge.add_argument("--interactive", action="store_true")
    pe.add_argument("--verify-endpoints", action="store_true")
    psv = pm_sub.add_parser("save", help="모델 파일 저장 (/doc/SAVE) 또는 새 파일로 저장 (--as, /doc/SAVEAS). 계획만 작성 (승인 필요)")
    psv.add_argument("--as", dest="save_as", metavar="PATH", help="새 파일 경로 (이미 있으면 거부). 이후 MIDAS 는 이 파일을 연 상태")
    psv.add_argument("--expect-file", metavar="PATH", help="SAVE 확인용: 열린 모델 파일 경로 (수정 시각 변경으로 확인)")
    psv.add_argument("--approve", metavar="PLAN_ID")
    psv.add_argument("--verify-endpoints", action="store_true")
    pm_sub.add_parser("check-effstiff", help="유효강성 검토용 하중케이스가 규칙(1.0D+0.25L+0.2S)대로인지 MGT 내보내기로 확인 (모델 변경 없음)")
    pm_sub.add_parser("export-mgt", help="모델을 MGT 파일로 내보내 run 폴더에 저장하고 주요 블록 요약 (모델 변경 없음)")
    pg = pm_sub.add_parser("apply-g3", help="G3 기본값(패널존·하중→질량·RC 설계기준·φ)을 API 로 입력 (승인 필요)")
    pg.add_argument("--criteria", choices=["설계기준", "진단기준", "내진기준", "design", "diagnosis", "seismic"],
                    default="내진기준", help="강도감소계수 φ 기준 (기존 엑셀 C7). 기본 내진기준. 영문 별칭 design/diagnosis/seismic")
    pg.add_argument("--snow-pf", type=float, metavar="kN/m2",
                    help="평지붕 적설하중 Pf. 적설하중 케이스가 있을 때 필요 (1.5 초과면 질량에 20%% 반영)")
    gg = pg.add_mutually_exclusive_group()
    gg.add_argument("--approve", metavar="PLAN_ID", help="승인된 계획으로 적용")
    gg.add_argument("--interactive", action="store_true", help="콘솔에서 Y 입력으로 승인 후 바로 적용")
    pg.add_argument("--verify-endpoints", action="store_true", help="후보 쓰기 엔드포인트 검증 실행")
    pr = pm_sub.add_parser("restore", help="apply-mgt 실행 전 백업으로 되돌리기 (승인 필요)")
    pr.add_argument("--from", dest="from_run", metavar="RUN_ID", help="백업이 있는 적용 run 폴더 이름 (계획 작성 시 필요)")
    gr = pr.add_mutually_exclusive_group()
    gr.add_argument("--approve", metavar="PLAN_ID")
    gr.add_argument("--interactive", action="store_true")
    pr.add_argument("--verify-endpoints", action="store_true")

    px = sub.add_parser("excel", help="지진하중 엑셀(Pushover_Seismic_Loads.xlsm) 연결")
    px_sub = px.add_subparsers(dest="cmd", required=True)
    xp = px_sub.add_parser("prepare", help="원본 엑셀을 작업 폴더로 복사 (이미 있으면 그대로 사용)")
    xp.add_argument("--folder", default=str(Path("work")), help="작업 폴더 (기본: 프로젝트의 work)")
    xp.add_argument("--source", default=r"C:\midas_auto\xlsx\Pushover_Seismic_Loads.xlsm")
    xs = px_sub.add_parser("set-input", help="지진하중 시트 입력값 쓰기 (work 사본만, MIDAS 변경 없음). 쓴 뒤 다시 읽어 확인하고 저장")
    xs.add_argument("--workbook", default=str(Path("work") / "00 Pushover_Seismic_Loads.xlsm"))
    xs.add_argument("--design-spectrum", metavar="TEXT", help="C1 설계스펙트럼 (예: KDS(41-17-00:2019))")
    xs.add_argument("--zone", type=int, choices=[1, 2], help="C2 지진구역")
    xs.add_argument("--ie", type=float, help="B3 중요도계수 IE")
    xs.add_argument("--r", type=float, help="D3 반응수정계수 R (협의 #17: 모델마다 사용자가 입력)")
    xs.add_argument("--s", type=float, help="B4 유효지반가속도 S")
    xs.add_argument("--site", choices=["S1", "S2", "S3", "S4", "S5"], help="D4 지반분류")
    xs.add_argument("--fv80", choices=["on", "off"], help="E6 Fv 80%% 적용 (S4 지반만 의미 있음, 협의 #3)")
    xs.add_argument("--eigen", type=int, metavar="N", help="F1 고유치 개수")
    xs.add_argument("--criteria", dest="phi_criteria", choices=["설계기준", "진단기준", "내진기준", "design", "diagnosis", "seismic"],
                    help="C7 강도감소계수 기준")
    for name, hlp in (("check", "엑셀을 열어 입력값·계산값(Sds, Fa, 모드 번호 등) 읽기 (엑셀 변경 없음)"),
                      ("spectrum", "Spectrum_Function 매크로 실행 → Spectrum.txt 내용 요약 (MIDAS 변경 없음)"),
                      ("fill-results", "MIDAS 해석 결과를 Mode_Shape·Story·Input 시트에 쓰고 고차모드_판정 실행, Python 판정과 비교")):
        xx = px_sub.add_parser(name, help=hlp)
        xx.add_argument("--workbook", default=str(Path("work") / "00 Pushover_Seismic_Loads.xlsm"))
        if name == "spectrum":
            xx.add_argument("--stage", type=int, choices=[1, 2], default=1, help="1: 스펙트럼 함수+Eigen, 2: 하중케이스+PO")

    ps = sub.add_parser("seismic", help="지진하중 업무")
    ps_sub = ps.add_subparsers(dest="cmd", required=True)
    ps_sub.add_parser("check", help="해석 결과 점검: 질량참여율·층전단력·고차모드 판정, results.json 생성 (조회 전용)")
    pr2 = ps_sub.add_parser("run", help="지진하중 전체 흐름 (엑셀 → 1차 적용·해석 → 질량 확인 → 2차 적용·해석 → 고차모드). 승인 1회 + 필요 시 질문")
    pr2.add_argument("--workbook", default=str(Path("work") / "00 Pushover_Seismic_Loads.xlsm"))
    pr2.add_argument("--eigen", type=int, metavar="N", help="계획 전에 엑셀 Eigen(F1)을 N 으로 바꿔 저장 (기본: 엑셀 값 그대로)")
    gr2 = pr2.add_mutually_exclusive_group()
    gr2.add_argument("--approve", metavar="PLAN_ID", help="승인된 계획으로 실행 (질문이 생기면 멈춤)")
    gr2.add_argument("--interactive", action="store_true", help="콘솔에서 계획 승인과 중간 질문에 Y/N 으로 답하며 실행")

    po = sub.add_parser("pushover", help="푸시오버 해석 (기존 C:\\midas_auto\\Pushover.py 의 API 판)")
    po_sub = po.add_subparsers(dest="cmd", required=True)
    po_sub.add_parser("check", help="푸시오버 준비 상태(해석조건·하중케이스·힌지)와 현재 결과(PO_DISP) 확인 (조회 전용)")
    por = po_sub.add_parser("run", help="구조해석 → 힌지 초기화 → 푸시오버 해석 → 성능곡선(Ie 1.0) → 힌지 갱신 → 재해석 → 성능곡선(Ie 재현주기). "
                                        "해석은 API, 힌지·성능곡선은 화면 자동조작 (승인 필요)")
    por.add_argument("--period", choices=["1000", "1400", "2400"], default="1000",
                     help="재현주기(년) → 중요도계수 Ie 1.0 / 1.2 / 1.5 (기존 Pushover.py 와 같음). 기본 1000")
    por.add_argument("--performance", choices=["IO", "LS", "CP"],
                     help="성능수준 거주가능(IO)/인명안전(LS)/붕괴방지(CP). MIDAS Seismic Evaluation Method 와 다르면 "
                          "해석 전에 MGT Command Shell(화면)로 입력. 생략하면 모델 값 그대로")
    por.add_argument("--direction", choices=["X+", "X-", "Y+", "Y-"],
                     help="하중 방향. 푸시오버 하중케이스(1개)의 이름·방향(DX/DY)·최대변위 부호·하중패턴(Ex_*/Ey_*)을 "
                          "해석 전에 API(PUT /db/POLC)로 바꿈. 음방향 = 패턴 +1, 최대변위 음수. 생략하면 모델 그대로")
    por.add_argument("--skip-analysis", action="store_true", help="처음의 구조해석(/doc/ANAL)을 건너뜀 (해석 결과가 이미 최신일 때)")
    gpo = por.add_mutually_exclusive_group()
    gpo.add_argument("--approve", metavar="PLAN_ID", help="승인된 계획으로 실행")
    gpo.add_argument("--interactive", action="store_true", help="콘솔에서 Y 입력으로 승인 후 바로 실행")
    por.add_argument("--verify-endpoints", action="store_true",
                     help="검증 전(candidate) 화면 자동조작·푸시오버 해석 API 를 허용하는 검증 실행")

    pn = sub.add_parser("snow", help="설하중 업무 (KDS 41 12 00 4장, MIDAS 변경 없음)")
    pn_sub = pn.add_subparsers(dest="cmd", required=True)
    pc2 = pn_sub.add_parser("calc", help="기본지상설하중 Sg 로 평지붕·경사·불균형·몰림적설 설하중 계산 (계산만)")
    pc2.add_argument("--sg", type=float, required=True, metavar="kN/m2", help="기본지상설하중 (MIDAS Ground Snow Load Map)")
    pc2.add_argument("--mountain", action="store_true", help="고지대·산간 (Sg ≤ 3.0 이면 1.5배, 4.2.1)")
    pc2.add_argument("--exposure", choices=list("ABCDE"), default="C", help="노출계수 구분 (표 4.3-1, 기본 C)")
    pc2.add_argument("--deciduous", action="store_true", help="낙엽수 장애물: Ce − 0.1")
    pc2.add_argument("--unheated", action="store_true", help="비난방구조물 (Ct 1.2). 기본 난방 1.0")
    pc2.add_argument("--importance", choices=["특", "1", "2", "3"], default="2", help="중요도 (기본 2)")
    pc2.add_argument("--roof", choices=["flat", "gable", "curved", "sawtooth"], default="flat",
                     help="평지붕/경사(박공)/곡면/톱날(연속 절판·원통)")
    pc2.add_argument("--slope", type=float, default=0.0, metavar="도", help="지붕 경사 (곡면은 처마~꼭대기 등가경사)")
    pc2.add_argument("--eave-slope", type=float, metavar="도", help="곡면지붕 처마 접선경사")
    pc2.add_argument("--slippery", action="store_true", help="미끄러지기 쉬운 지붕 표면")
    pc2.add_argument("--eave-adjacent", action="store_true", help="곡면지붕: 처마 0.9m 이내에 지면·다른 지붕 인접 (4.5.2(3))")
    pc2.add_argument("--eave-to-ridge", type=float, metavar="m", help="처마~용마루 수평거리 W (비 추가하중 판정)")
    pc2.add_argument("--roof-live", type=float, default=1.0, metavar="kN/m2", help="점유·사용하지 않는 지붕 활하중 (기본 1.0)")
    pc2.add_argument("--valley-rise", type=float, metavar="m", help="톱날 지붕 지붕골~지붕마루 높이차")
    pc2.add_argument("--drift-lu", type=float, metavar="m", help="몰림적설: 높은쪽(바람 위쪽) 지붕 길이 lu")
    pc2.add_argument("--drift-height", type=float, metavar="m", help="몰림적설: 낮은 지붕면~높은 지붕면 높이차")
    pc2.add_argument("--drift-low-length", type=float, metavar="m", help="몰림적설: 낮은쪽 지붕 길이 (폭 w 상한)")
    pc2.add_argument("--drift-separation", type=float, default=0.0, metavar="m", help="인접 구조물 수평거리 s (같은 건물이면 0)")
    pc2.add_argument("--parapet-height", type=float, metavar="m", help="파라펫·수직돌출부 높이")
    pc2.add_argument("--parapet-lu", type=float, metavar="m", help="파라펫: 돌출부~지붕모서리 최대 거리 (15m 상한)")
    pc2.add_argument("--sliding-slope", type=float, metavar="도", help="흘러내림: 높은쪽 지붕 경사")
    pc2.add_argument("--sliding-width", type=float, metavar="m", help="흘러내림: 높은쪽 지붕 수평 폭")
    pc2.add_argument("--sliding-separation", type=float, default=0.0, metavar="m", help="흘러내림: 수평 이격거리")

    args = p.parse_args(argv)
    step = f"{args.group} {args.cmd}"

    try:
        if args.group == "excel":
            env, code = _cmd_excel(args, step)
        elif args.group == "snow":
            env, code = _cmd_snow(args, step)
        elif args.group == "pushover" and args.cmd == "run":
            env, code = _cmd_pushover_run(args, step)
        elif args.group == "pushover" and args.cmd == "check":
            from lcs.workflows.pushover.run import check as po_check
            env, code = _run_with_client(step, po_check, pass_log=True)
        elif args.group == "seismic" and args.cmd == "run":
            env, code = _cmd_seismic_run(args, step)
        elif args.group == "seismic" and args.cmd == "check":
            from lcs.workflows.seismic_loads.check import run_check
            env, code = _run_with_client(step, run_check, pass_log=True)
        elif args.group == "config":
            env, code = _envelope("ok", step, _cmd_config_check(args)), EXIT_OK
        elif args.cmd == "endpoints":
            env, code = _envelope("ok", step, _cmd_endpoints(args)), EXIT_OK
        elif args.cmd == "status":
            env, code = _run_with_client(step, connection.status)
        elif args.cmd in ("apply-mgt", "restore", "apply-g3"):
            env, code = _cmd_model_write(args, step)
        elif args.cmd == "analyze":
            env, code = _cmd_analyze(args, step)
        elif args.cmd == "table-probe":
            env, code = _run_with_client(step, lambda c, log: results.table_probe(c, log.dir, args.round), pass_log=True)
        elif args.cmd == "probe":
            env, code = _run_with_client(step, lambda c: connection.probe(c, args.include_large))
        elif args.cmd == "check-effstiff":
            from lcs.midas.services import mgt_io
            from lcs.workflows.seismic_loads import mass_source

            def _chk(c, log):
                stld = connection._records(c.get("/db/STLD"), "STLD")
                return mgt_io.check_block(c, log, mass_source.effective_stiffness_lines(stld))
            env, code = _run_with_client(step, _chk, pass_log=True)
        elif args.cmd == "apply-effstiff":
            env, code = _cmd_effstiff(args, step)
        elif args.cmd == "save":
            env, code = _cmd_save(args, step)
        elif args.cmd == "export-mgt":
            from lcs.midas.services import mgt_io
            env, code = _run_with_client(step, lambda c, log: mgt_io.export_model(c, log), pass_log=True)
        else:
            p.error(f"알 수 없는 명령: {step}")
    except LcsError as e:
        env, code = _envelope("failed", step, error=e.to_dict()), EXIT_FAIL
        _save_early_failure(step, env)
    except Exception as e:  # 예상하지 못한 오류도 기록을 남긴다
        import traceback
        env = _envelope("failed", step, error={"code": "UNEXPECTED_ERROR", "message": str(e),
                                               "detail": {"traceback": traceback.format_exc()}})
        code = EXIT_FAIL
        _save_early_failure(step, env)
    return env, code


if __name__ == "__main__":
    raise SystemExit(main())
