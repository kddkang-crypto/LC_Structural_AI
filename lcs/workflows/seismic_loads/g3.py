"""G3 기본값 (기존 VBA Spectrum_Function 의 G3 체크 블록)을 API 레코드로 만든다.

기존 MGT 블록 → API 대응 (공식 매뉴얼, 실측 GET 2026-12-03 run 20261203-115304)
  *PANEL-ZONE  YES, 0.5, 2                → /db/PZEF  {OPT_OFFSET, OFFS_FACTOR, OUTPUT_POSITION}
  *LOADTOMASS  XY, YES×4, 9806, DL×1       → /db/LTOM  (하중케이스는 mass_source.select, 협의 #20)
  *DGN-CONC    CODE=KDS 41 20 : 2022 + φ   → /db/DCON {DGNCODE} + /DESIGN/RC/KDS-41-20-2022/SRDF {PHI_*}
  *SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS → API 없음 (공식 매뉴얼에서 찾지 못함) → 수동 안내

φ 값은 기존 VBA 의 C7(설계기준/진단기준/내진기준) 선택을 따른다. MGT 두 번째 줄의 2~5번째 값이
SRDF 의 PHI_T, PHI_C1, PHI_C2, PHI_V 에 대응한다 (설계기준 값 = SRDF 기본값과 일치).
"""
from __future__ import annotations

from lcs.workflows.seismic_loads import mass_source

PHI = {
    "설계기준": {"PHI_T": 0.85, "PHI_C1": 0.7, "PHI_C2": 0.65, "PHI_V": 0.75},
    "진단기준": {"PHI_T": 1.0, "PHI_C1": 0.85, "PHI_C2": 0.8, "PHI_V": 0.8},
    "내진기준": {"PHI_T": 1.0, "PHI_C1": 1.0, "PHI_C2": 1.0, "PHI_V": 1.0},
}
PZEF = {"OPT_OFFSET": True, "OFFS_FACTOR": 0.5, "OUTPUT_POSITION": 2}
DGNCODE = "KDS 41 20 : 2022"


def desired(stld: dict, dist_unit: str, criteria: str, snow_pf: float | None = None) -> tuple[dict, list, list, dict]:
    """반환: (desired 레코드, not_applied 목록, warnings, 참고정보)"""
    if criteria not in PHI:
        raise ValueError(f"기준은 {', '.join(PHI)} 중 하나여야 합니다: {criteria}")
    mass = mass_source.select(stld, dist_unit, snow_pf)
    eff = mass_source.effective_stiffness_cases(stld)
    want = {"PZEF": dict(PZEF), "LTOM": mass["ltom"], "DCON": {"DGNCODE": DGNCODE}, "SRDF": dict(PHI[criteria])}
    not_applied = [{"block": "SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS",
                    "reason": "JSON API 없음 → apply-effstiff (MGT Command Shell 화면 자동조작)로 입력 (협의 #21·#22: 1.0D + 0.25L + 0.2S, 해당 케이스 전부)",
                    "입력할 값": [f"{c['LCNAME']} × {c['FACTOR']}" for c in eff]}]
    info = {"criteria": criteria, "snow_pf": snow_pf, "mass_table": mass["table"], "effective_stiffness": eff}
    return want, not_applied, mass["warnings"], info
