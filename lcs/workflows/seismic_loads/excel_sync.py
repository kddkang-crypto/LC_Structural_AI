"""MIDAS 결과를 기존 엑셀 양식(Mode_Shape·Story·Input 시트)에 쓰고 엑셀 매크로 판정과 Python 판정을 맞춰 본다.

기존 프로그램의 '표 복사 → 엑셀 붙여넣기 → 고차모드_판정 매크로' 를 클립보드 없이 대신한다.
엑셀 쪽 결과(Mode_Shape!B2:L4, 고차모드 시트)와 Python 판정(judge.py)이 다르면 경고한다 → L4 동등성 확인.
"""
from __future__ import annotations

from lcs.core.runlog import RunLog
from lcs.excel import layouts
from lcs.excel.workbook import MACRO_HIGHER_MODE, SeismicWorkbook
from lcs.midas.client import MidasClient
from lcs.midas.services import connection, results
from lcs.workflows.seismic_loads import judge

TOL = 1e-6


def _close(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= TOL * max(1.0, abs(a), abs(b))
    return (a in (None, "") and b in (None, "")) or a == b


def stories_top_down(stor: dict) -> list[dict]:
    return sorted(({"name": r["STORY_NAME"], "level": r["STORY_LEVEL"]} for r in stor.values()),
                  key=lambda s: -s["level"])


def write_modal(wb: SeismicWorkbook, raw_eig: dict) -> dict:
    """Mode_Shape 시트를 채우고 엑셀 수식(질량 합계·모드 번호)과 Python 판정을 비교."""
    rows = layouts.mode_shape_rows(raw_eig)
    wb.write_rows("Mode_Shape", "A6", rows, clear="A6:O1000")
    wb.calculate()
    modal = results.parse_modal(raw_eig)
    xl = wb.read_rows("Mode_Shape", "A2:L4")
    diffs = []
    for row, d in zip(xl, ("X", "Y", "RZ")):
        py = modal["summary"][d]
        for name, xv, pv in (("first_mode", row[1], py["first_mode"]), ("mass_pct", row[3], py["mass_pct"]),
                             ("period", row[5], py["period"]), ("total_sum", row[9], py["total_sum"]),
                             ("mode_90", row[11], py["mode_90"])):
            if not _close(xv, pv):
                diffs.append({"where": f"Mode_Shape {d} {name}", "excel": xv, "python": pv})
    inputs = wb.read_inputs()
    return {"rows": len(rows), "modal": modal, "diffs": diffs,
            "excel_modes": {k: inputs[k] for k in ("mode_rx", "mode_ry", "mode_rx_po", "mode_ry_po")}}


def write_shear(wb: SeismicWorkbook, stor: dict, raw_shear: dict) -> dict:
    """Story·Input 시트를 채우고 고차모드_판정 매크로 실행, Python 판정과 비교."""
    st, inp = layouts.story_rows(stor), layouts.input_rows(raw_shear)
    wb.write_rows("Story", "A1", st, clear="A1:Z1000")
    wb.write_rows("Input", "A1", inp, clear="A1:Z1000")
    wb.calculate()
    wb.run_macro(MACRO_HIGHER_MODE)
    wb.calculate()
    stories = stories_top_down(stor)
    c = sum(1 for s in stories if s["level"] > 0)
    xl_hm = wb.read_rows("고차모드", f"A4:I{3 + c}")
    higher = judge.judge_higher_mode(results.parse_story_shear(raw_shear), stories)
    diffs = []
    for xr, ph in zip(xl_hm, higher):
        for name, xv, pv in (("story", xr[0], ph["story"]), ("x_ratio", xr[4], ph["x_ratio"]),
                             ("x_judge", xr[5], ph["x_judge"]), ("y_ratio", xr[7], ph["y_ratio"]),
                             ("y_judge", xr[8], ph["y_judge"])):
            if not _close(xv, pv):
                diffs.append({"where": f"고차모드 {ph['story']} {name}", "excel": xv, "python": pv})
    if len(xl_hm) != len(higher):
        diffs.append({"where": "고차모드 층 수", "excel": len(xl_hm), "python": len(higher)})
    return {"rows": {"Story": len(st), "Input": len(inp)}, "higher_mode": higher, "diffs": diffs}


def fill_results(client: MidasClient, log: RunLog, workbook: str) -> dict:
    stor = connection._records(client.get("/db/STOR"), "STOR")
    raw_eig = results.get_modal_raw(client)
    raw_shear = results.get_story_shear_raw(client)
    log.write_json("eigen_table.json", raw_eig)
    log.write_json("shear_table.json", raw_shear)
    wb = SeismicWorkbook(workbook)
    m = write_modal(wb, raw_eig)
    s = write_shear(wb, stor, raw_shear)
    wb.save()
    diffs = m["diffs"] + s["diffs"]
    out = {"workbook": str(wb.path),
           "written": {"Mode_Shape": m["rows"], **s["rows"]},
           "excel_modes": m["excel_modes"],
           "mass_summary": m["modal"]["summary"],
           "higher_mode": [{k: h[k] for k in ("story", "x_ratio", "x_judge", "y_ratio", "y_judge")} for h in s["higher_mode"]],
           "excel_equals_python": not diffs, "diffs": diffs}
    if diffs:
        out["warnings"] = [{"code": "EXCEL_PYTHON_MISMATCH", "message": f"엑셀 판정과 Python 판정이 {len(diffs)}곳 다릅니다"}]
    log.write_json("excel_sync.json", out)
    return out
