"""해석 결과 표 조회 (POST /post/TABLE). 모델을 바꾸지 않는다.

P2 1단계: 요청 형식 탐색(table_probe)
  매뉴얼과 외부 자료로 확인한 내용 (2026-12-02):
  - 층전단력(응답스펙트럼): TABLE_TYPE = "STORY_SHEAR_FOR_RS"  [MIDAS 공식 JSON 매뉴얼]
      하중케이스 이름은 "Rx(RS)" 처럼 (RS) 접미사를 붙인다
  - 고유치/질량참여: TABLE_TYPE = "EIGENVALUEMODE"  [외부 SDK 기록, 공식 매뉴얼 미확인]
      GEN NX 는 COMPONENTS 가 없으면 Unknown Error 를 돌려준다는 기록이 있음
  - 응답은 {"<TABLE_NAME>": {"FORCE", "DIST", "HEAD": [...], "DATA": [[...], ...]}} 형식
  정확한 형식이 확정되지 않아 여러 요청 형태를 차례로 보내고 원문을 모두 기록한다.
"""
from __future__ import annotations

from pathlib import Path

from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError

UNIT = {"FORCE": "KN", "DIST": "MM"}
RS_CASES = ["Rx(RS)", "Ry(RS)", "Rx_PO(RS)", "Ry_PO(RS)"]
# 엑셀 Mode_Shape 시트 7행(기존 GUI 표 복사본)의 고유벡터 표 머리글
EIGEN_COMPONENTS = ["Node", "Mode", "UX", "UY", "UZ", "RX", "RY", "RZ"]


def _variants_round2(export_dir: Path | None) -> list[tuple[str, dict]]:
    """2차 탐색 (2026-12-02 17:26 결과 반영).

    1차 결과: 해석 후 모든 요청이 HTTP 200 + {"message": ""}, EXPORT_PATH 파일 내용은 {} (빈 표).
    의심 원인: UNIT 표기("KN" 대문자, 매뉴얼 예시는 "kN"/"N"), STYLES, LOAD_CASE_NAMES 표기.
    한 번에 한 요소만 바꿔서 어떤 조합이 데이터를 돌려주는지 확인한다.
    """
    ex = Path(export_dir) if export_dir is not None else None
    v = [
        # 대조군: 매뉴얼 예시가 가장 단순한 표 (해석 없이도 나오는 층 중량)
        ("weight_minimal", {"TABLE_NAME": "W", "TABLE_TYPE": "STORYWEIGHT"}),
        ("shear_minimal", {"TABLE_NAME": "S1", "TABLE_TYPE": "STORY_SHEAR_FOR_RS"}),
        ("shear_unit_kN", {"TABLE_NAME": "S2", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
                           "UNIT": {"FORCE": "kN", "DIST": "mm"}}),
        ("shear_unit_kN_cases", {"TABLE_NAME": "S3", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
                                 "UNIT": {"FORCE": "kN", "DIST": "mm"}, "LOAD_CASE_NAMES": RS_CASES}),
        ("eigen_minimal", {"TABLE_NAME": "E1", "TABLE_TYPE": "EIGENVALUEMODE"}),
        ("eigen_components_kN", {"TABLE_NAME": "E2", "TABLE_TYPE": "EIGENVALUEMODE",
                                 "UNIT": {"FORCE": "kN", "DIST": "mm"}, "COMPONENTS": EIGEN_COMPONENTS}),
    ]
    if ex is not None:
        v.append(("shear_minimal_export", {"TABLE_NAME": "S4", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
                                           "EXPORT_PATH": str(ex / "export_shear.json")}))
        v.append(("weight_minimal_export", {"TABLE_NAME": "W2", "TABLE_TYPE": "STORYWEIGHT",
                                            "EXPORT_PATH": str(ex / "export_weight.json")}))
    return v


def _variants(export_dir: Path | None) -> list[tuple[str, dict]]:
    v = [
        ("shear_rs_cases", {"TABLE_NAME": "StoryShearRS", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
                            "UNIT": UNIT, "STYLES": {"FORMAT": "Fixed", "PLACE": 12},
                            "LOAD_CASE_NAMES": RS_CASES}),
        ("shear_all", {"TABLE_NAME": "StoryShearRSAll", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
                       "UNIT": UNIT, "STYLES": {"FORMAT": "Fixed", "PLACE": 12}}),
        ("eigen_minimal", {"TABLE_NAME": "Eigen", "TABLE_TYPE": "EIGENVALUEMODE", "UNIT": UNIT}),
        ("eigen_components", {"TABLE_NAME": "EigenC", "TABLE_TYPE": "EIGENVALUEMODE", "UNIT": UNIT,
                              "STYLES": {"FORMAT": "Fixed", "PLACE": 12},
                              "COMPONENTS": EIGEN_COMPONENTS}),
        ("story_mode_shape", {"TABLE_NAME": "StoryModeShape", "TABLE_TYPE": "STORY_MODE_SHAPE",
                              "UNIT": UNIT, "STYLES": {"FORMAT": "Fixed", "PLACE": 12}}),
    ]
    if export_dir is not None:
        v.append(("eigen_components_export",
                  {"TABLE_NAME": "EigenX", "TABLE_TYPE": "EIGENVALUEMODE", "UNIT": UNIT,
                   "STYLES": {"FORMAT": "Fixed", "PLACE": 12}, "COMPONENTS": EIGEN_COMPONENTS,
                   "EXPORT_PATH": str(Path(export_dir) / "export_eigen.json")}))
    return v


def table_probe(client: MidasClient, export_dir: Path | None = None, round_no: int = 2) -> dict:
    """결과 표 요청 형태를 차례로 시험하고 결과를 요약한다. 실패해도 계속 진행한다."""
    client.get("/db/UNIT")  # 연결 먼저 확인
    rows = []
    variants = _variants_round2(export_dir) if round_no == 2 else _variants(export_dir)
    for name, arg in variants:
        row = {"variant": name, "table_type": arg["TABLE_TYPE"]}
        try:
            data = client.request("POST", "/post/TABLE", {"Argument": arg}, timeout=120)
            row["ok"] = True
            row.update(summarize_table_response(data))
            row["has_rows"] = any(t.get("rows") for t in row.get("tables", []))
        except LcsError as e:
            row["ok"] = False
            row["error"] = e.to_dict()
        rows.append(row)
    return {"round": round_no, "variants": rows,
            "with_rows": [r["variant"] for r in rows if r.get("has_rows")],
            "ok_count": sum(1 for r in rows if r.get("ok")),
            "fail_count": sum(1 for r in rows if not r.get("ok"))}


def summarize_table_response(data) -> dict:
    """응답 구조 요약: 하위 표 이름, 머리글, 행 수, 첫 행."""
    out = {"top_keys": list(data.keys())[:10] if isinstance(data, dict) else type(data).__name__,
           "tables": []}
    if isinstance(data, dict):
        for k, v in data.items():
            _collect_tables(k, v, out["tables"], depth=0)
    return out


def _collect_tables(name, node, acc, depth):
    if depth > 3 or not isinstance(node, dict):
        return
    if "HEAD" in node and "DATA" in node:
        data = node.get("DATA") or []
        acc.append({"name": name, "head": node.get("HEAD"), "rows": len(data),
                    "first_row": data[0] if data else None,
                    "units": {k: node[k] for k in ("FORCE", "DIST") if k in node}})
        return
    for k, v in node.items():
        _collect_tables(f"{name}/{k}", v, acc, depth + 1)


# ======================================================================
# P2 2단계: 결과 표 해석 (2026-12-02 실측 응답 형식 기준)
#   - 층전단력: STORY_SHEAR_FOR_RS 응답의 HEAD/DATA
#   - 고유치: EIGENVALUEMODE 응답의 SUB_TABLES
#       "EIGENVALUE ANALYSIS", "MODAL PARTICIPATION MASSES PRINTOUT (1)" (%),
#       "MODAL PARTICIPATION MASSES PRINTOUT (2)" (질량), "MODAL PARTICIPATION FACTOR PRINTOUT (...)",
#       "MODAL DIRECTION FACTOR PRINTOUT"
#   - 값은 모두 문자열로 오므로 float 로 바꾼다. 하위 표 이름의 공백 유무가 매뉴얼 예시와 다르므로
#     공백을 무시하고 앞부분으로 찾는다.
# ======================================================================

def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return s


def _table_body(resp: dict) -> dict:
    if not isinstance(resp, dict) or not resp:
        raise ValueError("빈 응답")
    return next(iter(resp.values()))


def _sub_table(body: dict, prefix: str) -> dict | None:
    key = prefix.replace(" ", "").upper()
    for st in body.get("SUB_TABLES", []) or []:
        for k, v in st.items():
            if k.replace(" ", "").upper().startswith(key):
                return v
    return None


def parse_modal(resp: dict) -> dict:
    """EIGENVALUEMODE 응답 → 모드별 주기와 질량참여율, 방향별 요약.

    요약 규칙은 엑셀 Mode_Shape 시트 수식과 같다.
      1차 모드 = 해당 방향 MASS(%) 가 가장 큰 모드 (B2:B4)
      총합     = 마지막 모드의 SUM(%)                (J2:J4)
      90% 모드 = SUM(%) 이 처음으로 90 이상이 되는 모드, 총합이 90 미만이면 None (L2:L4)
    """
    body = _table_body(resp)
    eig = _sub_table(body, "EIGENVALUE ANALYSIS")
    mass = _sub_table(body, "MODAL PARTICIPATION MASSES PRINTOUT (1)")
    if eig is None or mass is None:
        raise ValueError("SUB_TABLES 에 EIGENVALUE ANALYSIS 또는 MODAL PARTICIPATION MASSES (1) 이 없습니다.")

    modes = []
    periods = {int(float(r[0])): {"freq_rad": _num(r[1]), "freq_hz": _num(r[2]), "period": _num(r[3])}
               for r in eig["DATA"]}
    h = mass["HEAD"]
    for r in mass["DATA"]:
        rec = dict(zip(h, (_num(x) for x in r)))
        m = int(rec["ModeNo"])
        modes.append({"mode": m, **periods.get(m, {}),
                      "tx": rec["TRAN-XMASS(%)"], "tx_sum": rec["TRAN-XSUM(%)"],
                      "ty": rec["TRAN-YMASS(%)"], "ty_sum": rec["TRAN-YSUM(%)"],
                      "tz": rec["TRAN-ZMASS(%)"], "tz_sum": rec["TRAN-ZSUM(%)"],
                      "rx": rec["ROTN-XMASS(%)"], "rx_sum": rec["ROTN-XSUM(%)"],
                      "ry": rec["ROTN-YMASS(%)"], "ry_sum": rec["ROTN-YSUM(%)"],
                      "rz": rec["ROTN-ZMASS(%)"], "rz_sum": rec["ROTN-ZSUM(%)"]})
    modes.sort(key=lambda x: x["mode"])

    summary = {}
    for d, k in (("X", "tx"), ("Y", "ty"), ("RZ", "rz")):
        first = max(modes, key=lambda x: x[k])
        total = modes[-1][f"{k}_sum"] if modes else None
        m90 = next((x["mode"] for x in modes if x[f"{k}_sum"] >= 90), None) if total is not None and total >= 90 else None
        summary[d] = {"first_mode": first["mode"], "mass_pct": first[k], "period": first.get("period"),
                      "total_sum": total, "mode_90": m90}
    return {"mode_count": len(modes), "modes": modes, "summary": summary,
            "min_total_sum": min(v["total_sum"] for v in summary.values()) if modes else None}


SHEAR_COLS = {
    "Story": "story", "Level": "level", "Spectrum": "case",
    "Inertia Force/X": "x_if", "Inertia Force/Y": "y_if",
    "Shear Force/Spring Reactions/X": "x_r", "Shear Force/Spring Reactions/Y": "y_r",
    "Shear Force/Without Spring/X": "x_s", "Shear Force/Without Spring/Y": "y_s",
    "Shear Force/With Spring/X": "x_ws", "Shear Force/With Spring/Y": "y_ws",
    "Eccentricity": "eccentricity", "Story Force": "story_force", "Eccentric Moment": "eccentric_moment",
}


def parse_story_shear(resp: dict) -> dict:
    """STORY_SHEAR_FOR_RS 응답 → 하중케이스별 층 행 목록. 엑셀 Input 시트와 같은 열 구성."""
    body = _table_body(resp)
    h = body["HEAD"]
    rows = []
    for r in body["DATA"]:
        rec = {SHEAR_COLS.get(k, k): (_num(v) if SHEAR_COLS.get(k) not in ("story", "case") else v)
               for k, v in zip(h, r) if k != "Index"}
        rows.append(rec)
    cases = []
    for r in rows:
        if r["case"] not in cases:
            cases.append(r["case"])
    return {"units": {"force": body.get("FORCE"), "dist": body.get("DIST")}, "cases": cases, "rows": rows}


def get_modal_raw(client: MidasClient) -> dict:
    return client.request("POST", "/post/TABLE", {"Argument": {
        "TABLE_NAME": "EigenvalueMode", "TABLE_TYPE": "EIGENVALUEMODE",
        "UNIT": {"FORCE": "kN", "DIST": "mm"}, "COMPONENTS": EIGEN_COMPONENTS,
        "NODE_ELEMS": {"KEYS": [1]}}}, timeout=120)  # 고유벡터 행은 필요 없으므로 절점 1개로 줄인다


def get_modal(client: MidasClient) -> dict:
    return parse_modal(get_modal_raw(client))


def get_story_shear_raw(client: MidasClient, cases: list[str] | None = None) -> dict:
    arg = {"TABLE_NAME": "StoryShearRS", "TABLE_TYPE": "STORY_SHEAR_FOR_RS",
           "UNIT": {"FORCE": "kN", "DIST": "mm"}}
    if cases:
        arg["LOAD_CASE_NAMES"] = cases
    return client.request("POST", "/post/TABLE", {"Argument": arg}, timeout=120)


def get_story_shear(client: MidasClient, cases: list[str] | None = None) -> dict:
    return parse_story_shear(get_story_shear_raw(client, cases))
