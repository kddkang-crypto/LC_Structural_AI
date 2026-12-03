"""지진하중 엑셀(Pushover_Seismic_Loads.xlsm)을 COM 으로 다룬다. 클립보드·화면 조작 없음.

기존 프로그램과 같은 셀을 쓴다 (legacy/Pushover_Seismic_Loads.py, vba_out/Module3.bas):
  지진하중!C1 설계스펙트럼, C2 지진구역, B3 IE, D3 R, B4 S, D4 지반, F1 Eigen, E6 Fv80%, C7 강도감소계수 기준
  지진하중!G3~G7 출력 블록 선택 (G3 패널존 등 / G4 스펙트럼 함수 / G5 Eigen / G6 하중케이스 / G7 PO 포함)
  지진하중!F2~F5 (Rx, Ry, Rx_PO, Ry_PO 모드: Mode_Shape 수식 결과), B5 Sds, D5 Fa, B6 Sd1, D6 Fv
  매크로 Spectrum_Function → C:\\TXT\\Spectrum.txt, 고차모드_판정 → 고차모드 시트
G3 블록(패널존·질량·설계기준)은 이제 API 로 처리하므로(협의 #20~22) 1차 실행에서 G3 = False 로 둔다.
"""
from __future__ import annotations

import os
from pathlib import Path

from lcs.midas.errors import LcsError

MACRO_SPECTRUM = "Spectrum_Function"
MACRO_HIGHER_MODE = "고차모드_판정"
SPECTRUM_TXT = Path(r"C:\TXT\Spectrum.txt")
SHEET = "지진하중"

INPUT_CELLS = {"design_spectrum": "C1", "zone": "C2", "ie": "B3", "r": "D3", "s": "B4", "site": "D4",
               "eigen": "F1", "fv80": "E6", "phi_criteria": "C7"}
CALC_CELLS = {"sds": "B5", "fa": "D5", "sd1": "B6", "fv": "D6",
              "mode_rx": "F2", "mode_ry": "F3", "mode_rx_po": "F4", "mode_ry_po": "F5"}
STAGE_FLAGS = {  # G3..G7
    1: (False, True, True, False, False),   # 스펙트럼 함수 + Eigen (G3 는 API 로 처리)
    2: (False, False, False, True, True),   # 하중케이스 + PO (기존 2차와 같음)
}


class ExcelError(LcsError):
    code = "EXCEL_ERROR"


PHI_ALIASES = {"design": "설계기준", "diagnosis": "진단기준", "seismic": "내진기준"}
SITES = ("S1", "S2", "S3", "S4", "S5")


def normalize_inputs(raw: dict) -> dict:
    """사용자 입력(CLI·GUI) → 엑셀에 쓸 값. None 은 '바꾸지 않음'. 잘못된 값은 ExcelError."""
    out = {}
    for k, v in raw.items():
        if v is None or v == "":
            continue
        if k not in INPUT_CELLS:
            raise ExcelError(f"알 수 없는 입력 항목: {k}", {"allowed": list(INPUT_CELLS)})
        try:
            if k == "design_spectrum":
                v = str(v).strip()
            elif k in ("zone", "eigen"):
                v = int(float(v))
                if k == "zone" and v not in (1, 2):
                    raise ValueError("지진구역은 1 또는 2")
                if k == "eigen" and v < 1:
                    raise ValueError("Eigen 은 1 이상")
            elif k in ("ie", "r", "s"):
                v = float(v)
                if v <= 0:
                    raise ValueError("0 보다 커야 합니다")
            elif k == "site":
                v = str(v).strip().upper()
                if v not in SITES:
                    raise ValueError("지반은 S1~S5")
            elif k == "fv80":
                if isinstance(v, str):
                    if v.lower() not in ("on", "off", "true", "false"):
                        raise ValueError("on/off")
                    v = v.lower() in ("on", "true")
                v = bool(v)
            elif k == "phi_criteria":
                v = PHI_ALIASES.get(v, v)
                if v not in ("설계기준", "진단기준", "내진기준"):
                    raise ValueError("설계기준·진단기준·내진기준 중 하나")
        except (TypeError, ValueError) as e:
            raise ExcelError(f"입력값이 올바르지 않습니다: {k}={raw[k]!r} ({e})", {"key": k, "value": raw[k]})
        out[k] = v
    return out


def _com():
    try:
        import pythoncom
        import win32com.client
    except ImportError as e:  # 클라우드/리눅스 테스트 환경
        raise ExcelError("엑셀 연결에는 Windows 와 pywin32 가 필요합니다.", {"error": str(e)})
    pythoncom.CoInitialize()
    return win32com.client


def _cell_eq(a, b) -> bool:
    if a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a))
    return a == b


class SeismicWorkbook:
    def __init__(self, path: str | Path, visible: bool = True):
        self.path = Path(path).resolve()
        if not self.path.exists():
            raise ExcelError(f"엑셀 파일이 없습니다: {self.path}", {"path": str(self.path)})
        client = _com()
        self.excel, self.wb = None, None
        try:  # 이미 열려 있으면 그 통합문서를 쓴다
            app = client.GetActiveObject("Excel.Application")
            for book in app.Workbooks:
                if os.path.abspath(book.FullName).lower() == str(self.path).lower():
                    self.excel, self.wb = app, book
                    break
        except Exception:
            pass
        if self.wb is None:
            self.excel = client.Dispatch("Excel.Application")
            self.excel.Visible = visible
            self.excel.DisplayAlerts = False
            self.wb = self.excel.Workbooks.Open(str(self.path))

    # -- 셀 ---------------------------------------------------------------
    def ws(self, name: str = SHEET):
        try:
            return self.wb.Worksheets(name)
        except Exception as e:
            raise ExcelError(f"시트가 없습니다: {name}", {"error": str(e)})

    def read_inputs(self) -> dict:
        ws = self.ws()
        out = {k: ws.Range(c).Value for k, c in {**INPUT_CELLS, **CALC_CELLS}.items()}
        out["flags_G3_G7"] = [ws.Range(f"G{i}").Value for i in range(3, 8)]
        return out

    def write_inputs(self, values: dict) -> None:
        ws = self.ws()
        for k, v in values.items():
            if k not in INPUT_CELLS:
                raise ExcelError(f"알 수 없는 입력 항목: {k}", {"allowed": list(INPUT_CELLS)})
            ws.Range(INPUT_CELLS[k]).Value = v

    def set_inputs(self, values: dict) -> list[dict]:
        """입력 셀에 쓰고 다시 읽어 확인한 뒤 저장. 바뀐 항목 목록을 돌려준다."""
        ws = self.ws()
        before = {k: ws.Range(INPUT_CELLS[k]).Value for k in values}
        self.write_inputs(values)
        self.calculate()
        changed = []
        for k, v in values.items():
            got = ws.Range(INPUT_CELLS[k]).Value
            if not _cell_eq(got, v):
                raise ExcelError(f"{SHEET}!{INPUT_CELLS[k]} 쓰기 확인 실패", {"key": k, "want": v, "got": got})
            if not _cell_eq(before[k], v):
                changed.append({"key": k, "cell": INPUT_CELLS[k], "before": before[k], "after": v})
        self.save()
        return changed

    def set_stage(self, stage: int) -> None:
        ws = self.ws()
        for i, flag in zip(range(3, 8), STAGE_FLAGS[stage]):
            ws.Range(f"G{i}").Value = flag

    def write_rows(self, sheet: str, top_left: str, rows: list[list], clear: str | None = None) -> None:
        ws = self.ws(sheet)
        if clear:
            ws.Range(clear).ClearContents()
        if not rows:
            return
        ncol = max(len(r) for r in rows)
        data = tuple(tuple(("" if v is None else v) for v in (r + [None] * (ncol - len(r)))) for r in rows)
        # 주의: pywin32 동적 호출에서 Range.Resize(n, m) 는 Resize 속성 → 기본 멤버 Item(n, m) 로 해석되어
        # 한 칸(예: O82)에만 써진다 (2026-12-03 실측). 시작·끝 셀 주소로 범위를 직접 만든다.
        start = ws.Range(top_left)
        r0, c0 = start.Row, start.Column
        rng = ws.Range(ws.Cells(r0, c0), ws.Cells(r0 + len(data) - 1, c0 + ncol - 1))
        rng.Value = data
        # 다시 읽어 첫 행·마지막 행이 맞는지 확인
        got = rng.Value
        for i in (0, len(data) - 1):
            if not all(_cell_eq(a, b) for a, b in zip(data[i], got[i])):
                raise ExcelError(f"{sheet}!{top_left} 쓰기 확인 실패 (행 {i + 1})",
                                 {"want": list(data[i]), "got": list(got[i])})

    def read_rows(self, sheet: str, address: str) -> list[list]:
        v = self.ws(sheet).Range(address).Value
        return [list(r) for r in v] if isinstance(v, tuple) else [[v]]

    # -- 매크로 -------------------------------------------------------------
    def run_macro(self, name: str) -> None:
        try:
            self.excel.Application.Run(f"'{self.wb.Name}'!{name}")
        except Exception as e:
            raise ExcelError(f"매크로 실행 실패: {name}", {"error": str(e)})

    def calculate(self) -> None:
        self.excel.Calculate()

    def save(self) -> None:
        self.wb.Save()

    def run_spectrum(self, stage: int) -> str:
        """G3~G7 을 단계에 맞추고 Spectrum_Function 실행 → Spectrum.txt 내용을 돌려준다."""
        before = SPECTRUM_TXT.stat().st_mtime if SPECTRUM_TXT.exists() else 0
        self.set_stage(stage)
        self.calculate()
        self.run_macro(MACRO_SPECTRUM)
        self.save()
        if not SPECTRUM_TXT.exists() or SPECTRUM_TXT.stat().st_mtime < before:
            raise ExcelError("Spectrum.txt 가 새로 만들어지지 않았습니다.", {"path": str(SPECTRUM_TXT)})
        from lcs.midas.services.mgt_io import decode
        return decode(SPECTRUM_TXT.read_bytes())
