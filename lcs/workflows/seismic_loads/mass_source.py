"""질량 산정(G3 *LOADTOMASS)과 유효강성 검토용 중력하중(*SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS) 규칙.

질량 (협의 #20, #22 — 2026-12-03)
  - 고정하중(TYPE "D")                         : × 1.0
  - 창고 활하중 (설명에 '창고')                  : × 0.25
  - 영구설비 (설명에 '영구설비')                 : × 1.0
  - 적설하중 (TYPE "S" 또는 설명에 '적설')       : 평지붕 적설하중 Pf > 1.5 kN/m² 이면 × 0.2, 아니면 제외
                                                   Pf 를 입력하지 않으면 판정할 수 없어 제외하고 경고
  - 그 밖의 활하중·사용자 하중                   : 제외

유효강성 검토용 중력하중 (협의 #21, #22)
  - 고정하중 전부 × 1.0, 활하중 전부 × 0.25, 적설하중 전부 × 0.2 (건축구조기준 적설하중의 20%)

하중케이스 구분은 MIDAS Static Load Cases 의 TYPE 과 Description(DESC) 글자로 한다.
띄어쓰기는 무시한다 ('영구 설비' = '영구설비').
"""
from __future__ import annotations

RULES = [
    # (키워드, 계수, 근거 설명)
    ("영구설비", 1.0, "영구설비 하중: 전체 질량 반영"),
    ("창고", 0.25, "창고 활하중: 25% 질량 반영"),
]
DEAD_FACTOR = 1.0
SNOW_PF_LIMIT = 1.5       # kN/m², 이 값을 넘는 평지붕 적설하중만 질량에 반영
SNOW_MASS_FACTOR = 0.2
SNOW_GRAVITY_FACTOR = 0.2
LIVE_GRAVITY_FACTOR = 0.25
GRAV_BY_DIST = {"MM": 9806.0, "CM": 980.6, "M": 9.806}  # 기존 VBA: mm 단위에서 9806


def _norm(s) -> str:
    return "".join(str(s or "").split())


def _sorted_ids(stld: dict):
    return sorted(stld, key=lambda k: int(k) if str(k).isdigit() else 0)


def is_snow(rec: dict) -> bool:
    return str(rec.get("TYPE") or "").upper() == "S" or "적설" in _norm(rec.get("DESC"))


def select(stld: dict, dist_unit: str = "MM", snow_pf: float | None = None) -> dict:
    """STLD 레코드(id → {NAME, TYPE, DESC})로 질량 반영 하중케이스를 고른다.

    snow_pf: 평지붕 적설하중 Pf (kN/m²). 적설하중 케이스가 있을 때만 필요.
    반환: {"vLC": [{LCNAME, FACTOR}], "table": [...판정표...], "warnings": [...], "ltom": LTOM 레코드}
    """
    table, vlc, warnings = [], [], []
    for rid in _sorted_ids(stld):
        r = stld[rid]
        name, typ, desc = r.get("NAME"), str(r.get("TYPE") or "").upper(), r.get("DESC") or ""
        hits = [(kw, f, why) for kw, f, why in RULES if kw in _norm(desc)]
        if len(hits) > 1:
            warnings.append({"code": "MASS_DESC_AMBIGUOUS",
                             "message": f"{name}: 설명 '{desc}' 에 여러 키워드가 있습니다. 첫 규칙({hits[0][0]})을 적용"})
        if is_snow(r):
            if snow_pf is None:
                factor, why = 0.0, "적설하중: Pf 미입력 → 판정 불가, 질량 제외"
                warnings.append({"code": "MASS_SNOW_PF_REQUIRED",
                                 "message": f"{name}: 적설하중 케이스가 있습니다. 평지붕 적설하중 Pf(kN/m²)를 입력해야 "
                                            f"질량 반영 여부(Pf > {SNOW_PF_LIMIT} 이면 20%)를 정할 수 있습니다"})
            elif snow_pf > SNOW_PF_LIMIT:
                factor, why = SNOW_MASS_FACTOR, f"적설하중: Pf {snow_pf:g} > {SNOW_PF_LIMIT} kN/m² → 20% 반영"
            else:
                factor, why = 0.0, f"적설하중: Pf {snow_pf:g} ≤ {SNOW_PF_LIMIT} kN/m² → 질량 제외"
        elif hits:
            kw, factor, why = hits[0]
            if typ not in ("L", "LR", "D"):
                warnings.append({"code": "MASS_TYPE_UNUSUAL",
                                 "message": f"{name}: '{kw}' 하중인데 하중 종류가 {typ} 입니다. 확인 필요"})
        elif typ == "D":
            factor, why = DEAD_FACTOR, "고정하중: 전체 질량 반영"
        else:
            factor, why = 0.0, "질량 제외" + (" (일반 활하중)" if typ == "L" else "")
            if typ == "L" and _norm(name).upper() != "LL" and not desc:
                warnings.append({"code": "MASS_LL_NO_DESC",
                                 "message": f"{name}: 설명이 비어 있어 일반 활하중으로 보고 질량에서 뺐습니다. "
                                            "창고·영구설비라면 MIDAS 에서 Description 을 적어 주세요"})
        table.append({"name": name, "type": typ, "desc": desc, "factor": factor, "reason": why})
        if factor > 0:
            vlc.append({"LCNAME": name, "FACTOR": factor})
    if not any(t["type"] == "D" for t in table):
        warnings.append({"code": "MASS_NO_DEAD", "message": "고정하중(D) 케이스가 없습니다"})
    grav = GRAV_BY_DIST.get(str(dist_unit).upper())
    if grav is None:
        warnings.append({"code": "MASS_UNIT_UNKNOWN", "message": f"길이 단위 {dist_unit} 의 중력가속도를 몰라 9806(mm) 사용"})
        grav = 9806.0
    ltom = {"DIR": "XY", "bNODAL": True, "bBEAM": True, "bFLOOR": True, "bPRES": True,
            "GRAV": grav, "vLC": vlc}
    return {"vLC": vlc, "table": table, "warnings": warnings, "ltom": ltom}


def effective_stiffness_cases(stld: dict) -> list[dict]:
    """유효강성 검토용 중력하중: 1.0 D + 0.25 L + 0.2 S, 해당 케이스 전부 (협의 #21, #22)."""
    out = []
    for rid in _sorted_ids(stld):
        r = stld[rid]
        typ = str(r.get("TYPE") or "").upper()
        if is_snow(r):
            out.append({"LCNAME": r.get("NAME"), "FACTOR": SNOW_GRAVITY_FACTOR})
        elif typ == "D":
            out.append({"LCNAME": r.get("NAME"), "FACTOR": 1.0})
        elif typ == "L":
            out.append({"LCNAME": r.get("NAME"), "FACTOR": LIVE_GRAVITY_FACTOR})
    return out


def effective_stiffness_lines(stld: dict) -> list[str]:
    """MGT *SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS 데이터 줄 ('DL, 1' 형식, 실측 내보내기와 같음)."""
    return [f"{c['LCNAME']}, {c['FACTOR']:g}" for c in effective_stiffness_cases(stld)]
