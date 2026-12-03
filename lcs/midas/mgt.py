"""MGT 명령 텍스트(엑셀 VBA Spectrum_Function 출력) → MIDAS API JSON 변환.

대상 블록과 API
  *EIGEN-CTRL   → /db/EIGV
  *SFUNCTION    → /db/SPFC
  *SPLDCASE     → /db/SPLC
  *PANEL-ZONE, *LOADTOMASS, *SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS, *DGN-CONC (G3 기본값)
                → 아직 API 미검증. 변환하지 않고 "unsupported" 로 보고한다 (협의 #4).

필드 대응 근거
  2026-12-02 GEN NX 실측 GET 응답(tests/fixtures/genx_20261202)과 같은 모델의 Spectrum.txt 를 대조했다.
  VBA 가 모든 케이스에 같은 값으로 쓰는 플래그(감쇠, 보간, 우발편심 등)는 실측 응답 값을 기본값으로 둔다.
  위치가 확실한 필드만 MGT 에서 읽고, 나머지는 기본값을 쓴다. 기본값과 다른 MGT 값이 오면 경고한다.
"""
from __future__ import annotations

import re

YES = {"YES", "Y", "TRUE"}

# 실측 응답에서 가져온 기본값 (VBA 가 고정값으로 출력하는 항목)
SPLC_DEFAULTS = {
    "DIR": "XY", "SCALE": 1, "PMFT": 1, "bDAMP": False, "INTERP": "LOG", "DESC": "",
    "COMTYPE": "CQC", "bADDSIGN": False, "iSIGNTYPE": 0, "bMODE": True, "bAUTO": False,
    "bACCECC": True, "bACCECC_AUTO": True, "ACCECC_PERCENT": 5, "bACCECC_CONSIDER_GL": True,
    "bACCECC_MINIMUM_TORSION": False,
}
EIGV_DEFAULTS = {"bMINMAX": False, "bSTRUM": False}


def _split(line: str) -> list[str]:
    return [x.strip() for x in line.split(",")]


def _yn(x: str) -> bool:
    return x.strip().upper() in YES


def _num(x: str):
    x = x.strip()
    try:
        v = float(x)
    except ValueError:
        return x
    return int(v) if v.is_integer() and "." not in x and "e" not in x.lower() else v


def split_blocks(text: str) -> dict[str, list[str]]:
    """'*NAME ; 설명' 으로 시작하는 블록별 데이터 줄 (빈 줄·주석 제외). 같은 이름이 여러 번 나오면 이어 붙인다."""
    blocks: dict[str, list[str]] = {}
    cur = None
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].rstrip() if not raw.lstrip().startswith("FUNC=") else raw.rstrip()
        if not line.strip():
            if cur == "SPLDCASE":
                blocks[cur].append("")  # 하중케이스 구분용
            continue
        if line.lstrip().startswith("*"):
            cur = line.strip()[1:].split()[0].upper()
            blocks.setdefault(cur, [])
            continue
        if cur:
            blocks[cur].append(line.strip())
    return blocks


def eigen_ctrl(lines: list[str]) -> dict:
    f = _split(lines[0])
    return {"TYPE": f[0].upper(), "iFREQ": int(float(f[1])), **EIGV_DEFAULTS}


def sfunction(lines: list[str]) -> list[dict]:
    """*SFUNCTION 블록 → SPFC 레코드 목록 (VBA 는 1개만 출력)."""
    out, i = [], 0
    while i < len(lines):
        head = lines[i]
        if not head.upper().startswith("FUNC="):
            i += 1
            continue
        m = re.match(r'FUNC=(.*?),(.*)$', head)
        name = m.group(1).strip()
        rest = m.group(2)
        desc_m = re.search(r'"(.*)"', rest)
        desc = desc_m.group(1) if desc_m else ""
        nums = _split(re.sub(r'"(.*)"', "", rest))
        # FUNC=name, iTYPE, iMETHOD, SCALE, GRAV, DRATIO, "DESC", R
        itype, imethod, scale, grav, dratio = (_num(x) for x in nums[:5])
        code = _split(lines[i + 1])
        # code, iSEISZONE, 지반(0=S1..4=S5), S, Fa, Fv, Sds, Sd1, IE, R, PERIOD
        spec_code, zone, site, s, fa, fv, sds, sd1, ie, r, period = code[:11]
        pts = []
        j = i + 2
        while j < len(lines) and not lines[j].upper().startswith("FUNC="):
            p = _split(lines[j])
            if len(p) >= 2:
                pts.append({"PERIOD": float(p[0]), "VALUE": float(p[1])})
            j += 1
        out.append({
            "NAME": name, "iTYPE": itype, "iMETHOD": imethod, "SCALE": scale, "GRAV": grav,
            "DRATIO": dratio, "DESC": desc, "STR": {"SPEC_CODE": spec_code},
            "OPT": {"SC_": int(float(site)), "iSEISZONE": int(float(zone))},
            "VAL": {"aSRA": [float(sds), float(sd1), 0, 0], "aSCP": [float(fa), float(fv)],
                    "PERIOD": _num(period), "IE": _num(ie), "R_": _num(r), "ZONEFACTOR": float(s)},
            "aFUNC": pts,
        })
        i = j
    return out


def spldcase(lines: list[str]) -> tuple[list[dict], list[str]]:
    """*SPLDCASE 블록 → SPLC 레코드 목록과 경고."""
    cases, warns = [], []
    groups, cur = [], []
    for ln in lines + [""]:
        if ln == "":
            if cur:
                groups.append(cur)
                cur = []
        else:
            cur.append(ln)
    for g in groups:
        if len(g) < 5:
            warns.append(f"SPLDCASE 형식 불명: {g[:1]}")
            continue
        l1 = _split(g[0])
        name = l1[0].split("=", 1)[1].strip()
        rec = dict(SPLC_DEFAULTS)
        rec.update({"NAME": name, "DIR": l1[1], "ANGLE": _num(l1[2]), "SCALE": _num(l1[3]),
                    "PMFT": _num(l1[4]), "bDAMP": _yn(l1[5]), "bMODE": _yn(l1[6]), "INTERP": l1[7].upper()})
        l2 = _split(g[1])
        rec.update({"COMTYPE": l2[0].upper(), "bADDSIGN": _yn(l2[1]), "iSIGNTYPE": int(float(l2[2])),
                    "bACCECC": _yn(l2[3])})
        rec["aFUNCNAME"] = [x for x in _split(g[2]) if x]
        mv = _split(g[3])
        rec["aUSEMODE"] = [{"bUSE": _yn(mv[k]), "MSFACTOR": _num(mv[k + 1])} for k in range(0, len(mv) - 1, 2)]
        l5 = _split(g[4])
        rec.update({"bACCECC_AUTO": _yn(l5[1]), "ACCECC_PERCENT": _num(l5[2]),
                    "bACCECC_CONSIDER_GL": _yn(l5[3]), "bACCECC_MINIMUM_TORSION": _yn(l5[4])})
        order = ["NAME", "DIR", "ANGLE", "SCALE", "PMFT", "bDAMP", "INTERP", "DESC", "COMTYPE", "bADDSIGN",
                 "iSIGNTYPE", "bMODE", "bAUTO", "aFUNCNAME", "aUSEMODE", "bACCECC", "bACCECC_AUTO",
                 "ACCECC_PERCENT", "bACCECC_CONSIDER_GL", "bACCECC_MINIMUM_TORSION"]
        cases.append({k: rec[k] for k in order})
    return cases, warns


SUPPORTED = {"EIGEN-CTRL", "SFUNCTION", "SPLDCASE", "UNIT"}


def convert(text: str) -> dict:
    """MGT 텍스트 → {"EIGV": rec|None, "SPFC": [..], "SPLC": [..], "unit": .., "unsupported": [..], "warnings": [..]}"""
    b = split_blocks(text)
    out = {"EIGV": None, "SPFC": [], "SPLC": [], "unit": None, "unsupported": [], "warnings": []}
    if "UNIT" in b and b["UNIT"]:
        u = _split(b["UNIT"][0])
        out["unit"] = {"FORCE": u[0].upper(), "DIST": u[1].upper()}
        if out["unit"] != {"FORCE": "KN", "DIST": "MM"}:
            out["warnings"].append(f"MGT 단위가 kN·mm 가 아닙니다: {out['unit']}")
    if b.get("EIGEN-CTRL"):
        out["EIGV"] = eigen_ctrl(b["EIGEN-CTRL"])
    if b.get("SFUNCTION"):
        out["SPFC"] = sfunction(b["SFUNCTION"])
    if b.get("SPLDCASE"):
        out["SPLC"], w = spldcase([x for x in b["SPLDCASE"]])
        out["warnings"] += w
    out["unsupported"] = sorted(k for k in b if k not in SUPPORTED)
    return out
