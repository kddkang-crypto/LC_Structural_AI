"""MIDAS 결과 표를 기존 엑셀 시트의 '붙여넣기' 배치 그대로 만든다 (클립보드 없이 API 데이터로).

기존 프로그램은 MIDAS 표를 복사해 엑셀에 붙여넣었고, 엑셀 수식·매크로가 그 배치를 전제로 한다.
  - Mode_Shape!A6 부터 : Vibration Mode Shape 표 (수식: C=모드번호, H11~=주기, D열 "MASS(%)"/"MASS" 표식, E/G/O=SUM(%))
  - Story!A1 부터      : Story 표 (매크로: A열 개수, B=층 이름, C=레벨)
  - Input!A1 부터      : Story Shear(RS) 표 (매크로: Rx, Rx_PO, Ry, Ry_PO 순서의 블록, H/I 열)
기준: tests/fixtures/excel_paste_20261202.json (기존 프로그램 실행본의 붙여넣기 영역 값) 과 셀 단위로 같아야 한다.
"""
from __future__ import annotations

EIGEN_COLS = 15   # A..O
STORY_COLS = 7    # A..G
INPUT_COLS = 14   # A..N
RS_ORDER = ["Rx", "Rx_PO", "Ry", "Ry_PO"]
DIRS = ["TRAN-X", "TRAN-Y", "TRAN-Z", "ROTN-X", "ROTN-Y", "ROTN-Z"]


def _num(s):
    try:
        f = float(s)
    except (TypeError, ValueError):
        return s
    return int(f) if f.is_integer() and "e" not in str(s).lower() and "." not in str(s).rstrip("0").rstrip(".") else f


def _row(n: int, **cells) -> list:
    r = [None] * n
    for col, v in cells.items():
        r[ord(col) - 65] = v
    return r


def _sub(resp: dict, startswith: str) -> tuple[str, list]:
    body = next(iter(resp.values()))
    for t in body.get("SUB_TABLES", []):
        name, tab = next(iter(t.items()))
        if name.startswith(startswith):
            return name, tab["DATA"]
    raise KeyError(f"SUB_TABLES 에 '{startswith}' 가 없습니다")


def _mode(s) -> int:
    return int(float(s))


def _f(s) -> float:
    v = float(s)
    return 0 if v == 0 else v


def mode_shape_rows(eigen_resp: dict, unit: str = "kN,mm") -> list[list]:
    """POST /post/TABLE EIGENVALUEMODE 응답 → Mode_Shape!A6 부터 붙일 행들 (고유벡터 본문은 수식이 쓰지 않아 제목까지만)."""
    n = EIGEN_COLS
    rows = [_row(n),
            _row(n, B="Node", C="Mode", D="UX", F="UY", H="UZ", J="RX", L="RY", N="RZ"),
            _row(n, B="E I G E N V A L U E     A N A L Y S I S"),
            _row(n, C="Mode No", D="Frequency", H="Period", J="Tolerance"),
            _row(n, D="(rad/sec)", F="(cycle/sec)", H="(sec)")]
    _, eig = _sub(eigen_resp, "EIGENVALUE ANALYSIS")
    for m, fr, fh, per, tol in eig:
        rows.append(_row(n, C=_mode(m), D=_f(fr), F=_f(fh), H=_f(per), J=_f(tol)))

    head = dict(C="Mode No", **{c: d for c, d in zip("DFHJLN", DIRS)})
    for i, (title, mk, sk) in enumerate([("MODAL PARTICIPATION MASSES PRINTOUT", "MASS(%)", "SUM(%)"),
                                         (None, "MASS", "SUM")]):
        _, data = _sub(eigen_resp, f"MODAL PARTICIPATION MASSES PRINTOUT ({i + 1})")
        if title:
            rows.append(_row(n, B=title))
        rows.append(_row(n, **head))
        rows.append(_row(n, **{c: (mk if j % 2 == 0 else sk) for j, c in enumerate("DEFGHIJKLMNO")}))
        for rec in data:
            rows.append(_row(n, C=_mode(rec[0]), **{c: _f(v) for c, v in zip("DEFGHIJKLMNO", rec[1:])}))

    for key in ("MODAL PARTICIPATION FACTOR PRINTOUT", "MODAL DIRECTION FACTOR PRINTOUT"):
        name, data = _sub(eigen_resp, key)
        rows.append(_row(n, B=name))
        rows.append(_row(n, **head))
        rows.append(_row(n, **{c: "Value" for c in "DFHJLN"}))
        for rec in data:
            rows.append(_row(n, C=_mode(rec[0]), **{c: _f(v) for c, v in zip("DFHJLN", rec[1:])}))
    rows.append(_row(n, B=f"E I G E N V E C T O R ({unit})"))
    return rows


def story_rows(stor: dict) -> list[list]:
    """GET /db/STOR 레코드 → Story!A1 부터 (위층부터). D=윗층과의 레벨 차, E=강막 고려 여부.

    F·G 열은 기존 붙여넣기에서 'None', 0 이었다 (매크로가 쓰지 않음). 같은 값으로 채운다.
    """
    recs = sorted(stor.values(), key=lambda r: r["STORY_LEVEL"], reverse=True)
    rows, above = [], None
    for r in recs:
        lv = r["STORY_LEVEL"]
        rows.append(["Base", r["STORY_NAME"], _num(lv), 0 if above is None else _num(above - lv),
                     "Consider" if r.get("bFLOOR_DIAPHRAGM") else "Do not consider", "None", 0])
        above = lv
    return rows


INPUT_HEAD = ["Story", "Level(mm)", "Spectrum", "X(if)", "Y(if)", "X(r)", "Y(r)", "X(s)", "Y(s)",
              "X(ws)", "Y(ws)", "Eccentricity", "Story Force", "Eccentric Moment"]


def input_rows(shear_resp: dict) -> list[list]:
    """POST /post/TABLE STORY_SHEAR_FOR_RS 응답 → Input!A1 부터. 블록 순서 Rx, Rx_PO, Ry, Ry_PO 로 고정."""
    body = next(iter(shear_resp.values()))
    data = body["DATA"]
    order = {f"{c}(RS)": i for i, c in enumerate(RS_ORDER)}
    rows = sorted((r for r in data if r[3] in order), key=lambda r: (order[r[3]], int(r[0])))
    missing = [c for c in order if c not in {r[3] for r in rows}]
    if missing:
        raise ValueError(f"층전단력 표에 하중케이스가 없습니다: {missing}")
    out = [list(INPUT_HEAD)]
    for r in rows:
        out.append([r[1], _num(r[2]), r[3]] + [_f(v) for v in r[4:15]])
    return out
