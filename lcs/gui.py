"""지진하중 GUI (P6) — 기존 legacy/Pushover_Seismic_Loads.py 화면을 CLI 기능 호출형으로 바꾼 것.

화면 자동조작·클립보드 대신 `lcs.cli.run([...])` 을 그대로 부른다. 결과·기록은 CLI 와 같이 runs\\ 에 남는다.
모델을 바꾸는 명령은 `--interactive` 로 부르고, 승인 질문(cli.CONFIRM)·중간 질문(cli.ASK)을 GUI 함수로 바꿔 끼운다.
계획 승인은 따로 묻지 않는다: 사람이 버튼을 누른 것을 승인으로 본다 (협의 #24). 계획은 로그 창과 run 폴더에 남는다.
실행 중 판단 질문(cli.ASK: Eigen 재시도, 계획 밖 변경 등)은 대화상자로 묻는다. 에이전트(Claude)는 이 GUI 를 쓰지 않는다.

실행: python -m lcs.gui   (p6_gui.bat)
"""
from __future__ import annotations

import json
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from lcs import cli

WORKBOOK = os.path.join("work", "00 Pushover_Seismic_Loads.xlsm")
FIELDS = [  # key, 라벨, 종류
    ("design_spectrum", "Design Spectrum", "entry"),
    ("zone", "Seismic Zone", ("1", "2")),
    ("ie", "IE", "entry"),
    ("s", "S", "entry"),
    ("r", "R", "entry"),
    ("site", "Site", ("S1", "S2", "S3", "S4", "S5")),
    ("fv80", "Fv 80% (S4)", "check"),
    ("eigen", "Eigen", "entry"),
    ("phi_criteria", "강도감소계수", ("설계기준", "진단기준", "내진기준")),
]
CLI_FLAG = {"design_spectrum": "--design-spectrum", "zone": "--zone", "ie": "--ie", "s": "--s", "r": "--r",
            "site": "--site", "eigen": "--eigen", "phi_criteria": "--criteria"}
BIG_KEYS = {"ops", "backup", "before", "raw", "mass_table"}


TITLES = {"midas status": "접속 확인", "midas apply-g3": "기본값 입력", "midas apply-effstiff": "유효강성 하중케이스 입력",
          "seismic run": "지진하중 전체 실행", "seismic check": "결과 점검", "excel set-input": "입력 저장",
          "pushover run": "푸시오버 해석", "pushover check": "푸시오버 준비 확인"}
PERIODS = ["1000", "1400", "2400"]
PERF_CHOICES = [("IO", "거주가능(IO)"), ("LS", "인명안전(LS)"), ("CP", "붕괴방지(CP)")]
DIR_CHOICES = [("X+", "X(+)"), ("X-", "X(-)"), ("Y+", "Y(+)"), ("Y-", "Y(-)")]


def pushover_args(period: str, perf_label: str, direction: str = "X(+)") -> list[str]:
    """푸시오버 탭 선택값 → CLI 인자. 버튼을 누른 것을 승인으로 본다 (협의 #24).
    --verify-endpoints: 하중케이스 쓰기(PUT /db/POLC)가 아직 candidate 일 때 첫 실행을 검증 실행으로 허용 (apply-g3 버튼과 같음)."""
    code = next((c for c, lab in PERF_CHOICES if perf_label in (lab, c)), None)
    dcode = next((c for c, lab in DIR_CHOICES if direction in (lab, c)), None)
    if period not in PERIODS or not code or not dcode:
        raise ValueError("재현주기·성능수준·하중 방향을 고르세요.")
    return ["pushover", "run", "--period", period, "--performance", code, "--direction", dcode,
            "--interactive", "--verify-endpoints"]


def result_message(env: dict) -> str | None:
    """작업이 끝났을 때 창으로 알릴 내용. 엑셀 읽기처럼 알릴 필요 없는 것은 None."""
    step, status, data = env.get("step", ""), env.get("status"), env.get("data") or {}
    plan = data.get("plan") or {}
    if status == "cancelled":
        return "취소했습니다. 모델은 바뀌지 않았습니다."
    if step in ("midas apply-g3", "midas apply-effstiff") and plan.get("no_change"):
        what = "유효강성 하중케이스가" if step == "midas apply-effstiff" else "기본값이"
        msg = f"{what} 이미 입력되어 있습니다."
        if plan.get("current_lines"):
            msg += "\n\n현재 값:\n" + "\n".join(plan["current_lines"])
        return msg
    if step in ("midas apply-g3", "midas apply-effstiff") and status == "ok":
        if data.get("all_verified") is False:
            return f"적용했지만 다시 읽은 값이 계획과 다릅니다. 결과 폴더를 확인하세요.\n\n기록: {env.get('run_dir')}"
        return f"적용했습니다. 다시 읽어 확인까지 통과했습니다.\n\n기록: {env.get('run_dir')}"
    if step == "seismic run" and status == "ok":
        same = data.get("excel_equals_python")
        return (f"완료. 평가절차: {data.get('procedure')}\n"
                f"엑셀 판정 = Python 판정: {'일치' if same else '불일치 — 확인 필요'}\n\n기록: {env.get('run_dir')}")
    if step == "pushover run" and status == "ok":
        return (f"푸시오버 해석 완료 ({data.get('total_sec')}초). 재현주기 {data.get('recur_period')}년 · "
                f"Ie {data.get('importance_factor')}" + (f" · 성능수준 {data['performance']}" if data.get("performance") else "")
                + (f" · 방향 {data['direction']}" if data.get("direction") else "")
                + f"\n\nMIDAS 의 Pushover Curve 창에서 성능점을 확인하세요.\n\n기록: {env.get('run_dir')}")
    if step == "pushover check" and status == "ok":
        res = data.get("results") or []
        lines = [f"{r.get('case')}: {r.get('rows')}행, 마지막 Dx {r.get('last_Dx')}" for r in res]
        return ("푸시오버 준비: " + ("완료" if data.get("ready") else "안 됨 — 하중케이스·힌지 확인") + "\n"
                + ("\n".join(lines) if lines else "푸시오버 결과 없음"))
    if step == "midas status" and status == "ok":
        return "MIDAS 에 연결되었습니다."
    if step == "excel set-input" and status == "ok":
        ch = data.get("changed") or []
        if not ch:
            return None  # 전체 실행 앞단계에서도 불리므로 바뀐 게 없으면 조용히
        return "바뀐 입력값:\n" + "\n".join(f"{c['cell']} {c['key']}: {c['before']} → {c['after']}" for c in ch)
    return None


SNOW_FIELDS = [  # key, 라벨, 종류, 기본값
    ("sg", "기본지상설하중 Sg (kN/m²)", "entry", ""),
    ("mountain", "고지대·산간 (×1.5)", "check", False),
    ("exposure", "노출계수 구분", ["A", "B", "C", "D", "E"], "C"),
    ("deciduous", "낙엽수 장애물 (Ce −0.1)", "check", False),
    ("heated", "난방 상태", ["난방", "비난방"], "난방"),
    ("importance", "중요도", ["특", "1", "2", "3"], "2"),
    ("roof", "지붕 형식", ["평지붕", "경사", "곡면", "톱날"], "평지붕"),
    ("slope", "지붕 경사 (°)", "entry", "0"),
    ("slippery", "미끄러운 표면", "check", False),
    ("eave_slope", "곡면: 처마 접선경사 (°)", "entry", ""),
    ("eave_adjacent", "곡면: 처마 0.9m 내 지면·지붕", "check", False),
    ("eave_to_ridge", "처마~용마루 수평거리 W (m)", "entry", ""),
    ("valley_rise", "톱날: 골~마루 높이차 (m)", "entry", ""),
    ("drift_lu", "몰림: 높은쪽 지붕 길이 lu (m)", "entry", ""),
    ("drift_height", "몰림: 지붕 높이차 (m)", "entry", ""),
    ("drift_low_length", "몰림: 낮은쪽 지붕 길이 (m)", "entry", ""),
    ("drift_separation", "몰림: 인접 수평거리 s (m)", "entry", "0"),
    ("parapet_height", "파라펫 높이 (m)", "entry", ""),
    ("parapet_lu", "파라펫 lu (m, ≤15)", "entry", ""),
    ("sliding_slope", "흘러내림: 높은쪽 경사 (°)", "entry", ""),
    ("sliding_width", "흘러내림: 높은쪽 폭 (m)", "entry", ""),
    ("sliding_separation", "흘러내림: 이격거리 (m)", "entry", "0"),
    ("roof_live", "지붕 활하중 (kN/m²)", "entry", "1.0"),
]
SNOW_SPLIT = 12
ROOF_KEY = {"평지붕": "flat", "경사": "gable", "곡면": "curved", "톱날": "sawtooth"}


def snow_args(v: dict) -> list[str]:
    """설하중 탭 입력 → `snow calc` 인자. 숫자 칸 검사 (ValueError)."""
    def num(key, label):
        s = str(v.get(key) or "").strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            raise ValueError(f"{label}: 숫자를 넣으세요 ('{s}')")
    labels = {k: lab for k, lab, _, _ in SNOW_FIELDS}
    sg = num("sg", labels["sg"])
    if sg is None:
        raise ValueError("기본지상설하중 Sg 를 넣으세요")
    argv = ["snow", "calc", "--sg", f"{sg:g}", "--exposure", v.get("exposure") or "C",
            "--importance", v.get("importance") or "2", "--roof", ROOF_KEY.get(v.get("roof"), "flat")]
    for key in ("mountain", "deciduous", "slippery", "eave_adjacent"):
        if v.get(key):
            argv.append("--" + key.replace("_", "-"))
    if v.get("heated") == "비난방":
        argv.append("--unheated")
    for key in ("slope", "eave_slope", "eave_to_ridge", "valley_rise", "drift_lu", "drift_height", "drift_low_length",
                "drift_separation", "parapet_height", "parapet_lu", "sliding_slope", "sliding_width",
                "sliding_separation", "roof_live"):
        x = num(key, labels[key])
        if x is not None:
            argv += ["--" + key.replace("_", "-"), f"{x:g}"]
    return argv


def _short(v, limit: int = 200) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[:limit] + " …"


def auto_continue(detail: dict) -> bool:
    """GUI 에서 묻지 않고 진행할 실행 중 질문: Eigen 재시도·2차 하중케이스 덮어쓰기 (협의 #27).
    엑셀≠Python 판정 차이, 계획 밖 모델 변경은 이상 상황이라 계속 묻는다."""
    return bool(detail.get("existing_differs") or "next_eigen" in detail)


def format_differs(differs: list[dict]) -> str:
    """existing_differs → '항목 / 필드: 현재 → 변경' 목록 (기존 값과 다름 확인창용)."""
    out = []
    for d in differs:
        out.append(f"■ {d.get('target', '')} {d.get('name', '')}".rstrip())
        for field, v in (d.get("diffs") or {}).items():
            out.append(f"   {field}")
            out.append(f"      현재: {_short(v.get('현재'))}")
            out.append(f"      변경: {_short(v.get('변경'))}")
        out.append("")
    return "\n".join(out)


def _fmt_num(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return "" if v is None else str(v)


def summarize(env: dict, limit: int = 20000) -> str:
    """CLI 결과 JSON → 사람이 읽을 요약 (로그용)."""
    lines = [f"[{env.get('status')}] {env.get('step')}  run_id={env.get('run_id')}"]
    err = env.get("error")
    if err:
        lines.append(f"오류 {err.get('code')}: {err.get('message')}")
    data = env.get("data") or {}
    for key in ("message", "next"):
        if data.get(key):
            lines.append(f"{key}: {data[key]}")
    for w in (env.get("warnings") or []) + ((data.get("plan") or {}).get("warnings") or []):
        lines.append(f"경고 {w.get('code', '')}: {w.get('message', w)}" if isinstance(w, dict) else f"경고: {w}")
    if (data.get("plan") or {}).get("no_change"):  # 이미 입력됨: 계획 내용은 생략
        return "\n".join(lines)
    if data.get("report"):  # 계산서 (설하중 등)
        lines.append(data["report"])
        lines.append(f"기록: {data.get('report_file') or env.get('run_dir')}")
        return "\n".join(lines)
    body = data.get("plan", data)
    if isinstance(body, dict):
        body = {k: v for k, v in body.items() if k not in BIG_KEYS}
    text = json.dumps(body, ensure_ascii=False, indent=2, default=str)
    lines.append(text if len(text) <= limit else text[:limit] + "\n… (생략, 전체는 run 폴더의 result.json)")
    return "\n".join(lines)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("LC_Structural_AI 지진하중 · 설하중 · 푸시오버")
        self.vars: dict[str, tk.Variable] = {}
        self.buttons: list[tk.Button] = []
        self.busy = False
        self.last_run_dir: str | None = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._build()
        root.after(100, self._drain)

    # -- 화면 ----------------------------------------------------------------
    def _build(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        nb = ttk.Notebook(main)
        nb.grid(row=0, column=0, sticky="nsew")
        seis = ttk.Frame(nb, padding=4)
        nb.add(seis, text="지진하중")
        snow = ttk.Frame(nb, padding=4)
        nb.add(snow, text="설하중")
        self._build_snow(snow)
        po = ttk.Frame(nb, padding=4)
        nb.add(po, text="푸시오버")
        self._build_pushover(po)
        form = ttk.LabelFrame(seis, text=f"입력값 (엑셀 {WORKBOOK} 지진하중 시트)", padding=8)
        form.grid(row=0, column=0, sticky="nsew")
        for i, (key, label, kind) in enumerate(FIELDS):
            ttk.Label(form, text=label, width=16).grid(row=i, column=0, sticky="w", pady=2)
            if kind == "entry":
                v = tk.StringVar()
                ttk.Entry(form, textvariable=v, width=28).grid(row=i, column=1, sticky="w")
            elif kind == "check":
                v = tk.BooleanVar()
                ttk.Checkbutton(form, variable=v).grid(row=i, column=1, sticky="w")
            else:
                v = tk.StringVar()
                fr = ttk.Frame(form)
                fr.grid(row=i, column=1, sticky="w")
                for opt in kind:
                    ttk.Radiobutton(fr, text=opt, value=opt, variable=v).pack(side="left")
            self.vars[key] = v
        r = len(FIELDS)
        ttk.Label(form, text="적설 Pf (kN/m²)", width=16).grid(row=r, column=0, sticky="w", pady=2)
        self.vars["snow_pf"] = tk.StringVar()
        ttk.Entry(form, textvariable=self.vars["snow_pf"], width=10).grid(row=r, column=1, sticky="w")
        ttk.Label(form, text="기본값 입력 때만 사용. 적설 케이스 없으면 비움").grid(row=r + 1, column=1, sticky="w")

        bar = ttk.Frame(form)
        bar.grid(row=r + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._btn(bar, "엑셀에서 읽기", self.load_inputs)
        self._btn(bar, "입력 저장", self.save_inputs)

        acts = ttk.LabelFrame(seis, text="MIDAS 작업 (버튼을 누르면 바로 적용. 적용 전 백업·적용 후 재확인)", padding=8)
        acts.grid(row=1, column=0, sticky="ew", pady=8)
        self._btn(acts, "1. 접속 확인", lambda: self.start(["midas", "status"]))
        self._btn(acts, "2. 기본값 입력", self.apply_g3)
        self._btn(acts, "3. 유효강성 하중케이스 입력", self.apply_effstiff)
        self._btn(acts, "4. 지진하중 전체 실행", self.seismic_run)
        self._btn(acts, "결과 점검", lambda: self.start(["seismic", "check"]))
        self._btn(acts, "결과 폴더 열기", self.open_run_dir, track=False)

        self.log = scrolledtext.ScrolledText(main, width=100, height=22, font=("Consolas", 9))
        self.log.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        main.rowconfigure(2, weight=1)
        main.columnconfigure(0, weight=1)
        self.status = tk.StringVar(value="준비")
        ttk.Label(main, textvariable=self.status).grid(row=3, column=0, sticky="w")
        ttk.Label(main, foreground="#555",
                  text="기본값 = 패널존(0.5, 2) · 하중→질량 · RC 설계기준(KDS 41 20:2022) · 강도감소계수 φ.   "
                       "유효강성 하중케이스 = 1.0D + 0.25L (+0.2S)").grid(row=4, column=0, sticky="w")

    def _build_snow(self, tab):
        """설하중 탭: KDS 41 12 00 4장. 계산만 (MIDAS 변경 없음)."""
        form = ttk.LabelFrame(tab, text="설하중 입력 (KDS 41 12 00 4장 · Sg 는 MIDAS Ground Snow Load Map 에서)", padding=8)
        form.grid(row=0, column=0, sticky="nsew")
        self.snow: dict[str, tk.Variable] = {}
        for i, (key, label, kind, default) in enumerate(SNOW_FIELDS):
            col, row = (0, i) if i < SNOW_SPLIT else (3, i - SNOW_SPLIT)
            ttk.Label(form, text=label, width=27).grid(row=row, column=col, sticky="w", pady=1)
            if kind == "entry":
                v = tk.StringVar(value=default)
                ttk.Entry(form, textvariable=v, width=10).grid(row=row, column=col + 1, sticky="w")
            elif kind == "check":
                v = tk.BooleanVar(value=bool(default))
                ttk.Checkbutton(form, variable=v).grid(row=row, column=col + 1, sticky="w")
            else:
                v = tk.StringVar(value=default)
                fr = ttk.Frame(form)
                fr.grid(row=row, column=col + 1, sticky="w")
                for opt in kind:
                    ttk.Radiobutton(fr, text=opt, value=opt, variable=v).pack(side="left")
            self.snow[key] = v
        ttk.Label(form, text="   ").grid(row=0, column=2)
        bar = ttk.Frame(tab)
        bar.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self._btn(bar, "설하중 계산", self.snow_calc)
        self._btn(bar, "Sf → 지진하중 탭 '적설 Pf'", self.snow_to_pf, track=False)
        self._btn(bar, "결과 폴더 열기", self.open_run_dir, track=False)
        ttk.Label(tab, foreground="#555", text="노출 A 0.8 · B 0.9 · C 1.0 · D 1.1 · E 1.2 (표 4.3-1).  빈 칸은 해당 항목 계산 안 함 "
                  "(몰림적설·파라펫·흘러내림)").grid(row=2, column=0, sticky="w")
        self.last_sf: float | None = None

    def _build_pushover(self, tab):
        """푸시오버 탭: pushover run (해석은 API, 힌지·성능곡선·성능수준 입력은 화면 자동조작)."""
        form = ttk.LabelFrame(tab, text="푸시오버 해석 (기존 Pushover.py 의 API 판)", padding=8)
        form.grid(row=0, column=0, sticky="nsew")
        self.po_period = tk.StringVar(value="1000")
        self.po_perf = tk.StringVar(value="붕괴방지(CP)")
        ttk.Label(form, text="재현주기", width=12).grid(row=0, column=0, sticky="w", pady=2)
        fr = ttk.Frame(form)
        fr.grid(row=0, column=1, sticky="w")
        for p, ie in zip(PERIODS, ("1.0", "1.2", "1.5")):
            ttk.Radiobutton(fr, text=f"{p}년 (Ie {ie})", value=p, variable=self.po_period).pack(side="left", padx=(0, 8))
        ttk.Label(form, text="성능수준", width=12).grid(row=1, column=0, sticky="w", pady=2)
        fr = ttk.Frame(form)
        fr.grid(row=1, column=1, sticky="w")
        for _, lab in PERF_CHOICES:
            ttk.Radiobutton(fr, text=lab, value=lab, variable=self.po_perf).pack(side="left", padx=(0, 8))
        self.po_dir = tk.StringVar(value="X(+)")
        ttk.Label(form, text="하중 방향", width=12).grid(row=2, column=0, sticky="w", pady=2)
        fr = ttk.Frame(form)
        fr.grid(row=2, column=1, sticky="w")
        for _, lab in DIR_CHOICES:
            ttk.Radiobutton(fr, text=lab, value=lab, variable=self.po_dir).pack(side="left", padx=(0, 8))
        ttk.Label(form, foreground="#555", text="모델의 푸시오버 하중케이스(1개)를 이 방향으로 바꿉니다: 이름 PO_Y(-) 등, "
                  "DX/DY, 패턴 Ex_*/Ey_*, 음방향은 최대변위만 음수").grid(row=3, column=1, sticky="w")
        bar = ttk.Frame(tab)
        bar.grid(row=1, column=0, sticky="w", pady=8)
        self._btn(bar, "준비 확인", lambda: self.start(["pushover", "check"]))
        self._btn(bar, "푸시오버 실행", self.pushover_run)
        self._btn(bar, "결과 폴더 열기", self.open_run_dir, track=False)
        ttk.Label(tab, foreground="#555", justify="left",
                  text="순서: (방향이 다르면 하중케이스 변경, 성능수준이 다르면 MGT Command Shell 로 입력) → 구조해석 → 힌지 초기화 → 푸시오버 해석 → "
                       "성능곡선(Ie 1.0) → 힌지 갱신 → 재해석 → 성능곡선(Ie 재현주기).\n"
                       "해석은 API, 나머지는 MIDAS 화면 자동조작 — 실행 중 마우스·키보드를 건드리지 마세요 (중단: ESC).").grid(
            row=2, column=0, sticky="w")

    def pushover_run(self):
        try:
            argv = pushover_args(self.po_period.get(), self.po_perf.get(), self.po_dir.get())
        except ValueError as e:
            messagebox.showerror("입력 오류", str(e))
            return
        if not messagebox.askokcancel(
                "화면 자동조작", f"푸시오버 해석을 시작합니다 (재현주기 {self.po_period.get()}년, 성능수준 {self.po_perf.get()}, "
                f"방향 {self.po_dir.get()}).\n"
                "약 1~2분 동안 MIDAS 화면을 자동으로 조작합니다. 끝날 때까지 마우스·키보드를 건드리지 마세요.\n"
                "중단하려면 ESC."):
            return
        self.start(argv)

    def snow_calc(self):
        try:
            argv = snow_args({k: v.get() for k, v in self.snow.items()})
        except ValueError as e:
            messagebox.showerror("입력 오류", str(e))
            return

        def keep(env):
            self.last_sf = ((env.get("data") or {}).get("summary") or {}).get("sf")
        self.start(argv, then=keep)

    def snow_to_pf(self):
        if self.last_sf is None:
            messagebox.showinfo("설하중", "먼저 [설하중 계산] 을 누르세요.")
            return
        self.vars["snow_pf"].set(f"{self.last_sf:g}")
        self.write(f"지진하중 탭 '적설 Pf' 에 Sf = {self.last_sf:g} kN/m² 를 넣었습니다 (기본값 입력 때 질량 반영 판정에 사용).")

    def _btn(self, parent, text, cmd, track=True):
        b = ttk.Button(parent, text=text, command=cmd)
        b.pack(side="left", padx=3)
        if track:
            self.buttons.append(b)
        return b

    def write(self, text: str):
        self.log.insert("end", text + "\n")
        self.log.see("end")

    # -- 작업 스레드 ↔ 화면 -------------------------------------------------------
    def _drain(self):
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            fn()
        self.root.after(100, self._drain)

    def _on_ui(self, fn):
        """작업 스레드에서 화면 함수를 부르고 결과를 기다린다."""
        box, done = {}, threading.Event()

        def call():
            try:
                box["v"] = fn()
            finally:
                done.set()
        self._ui_queue.put(call)
        done.wait()
        return box.get("v")

    def confirm(self, question: str, env: dict) -> bool:
        """계획 승인: 버튼을 누른 것으로 승인 (협의 #24). 단, 모델에 이미 입력된 값과 다르면 현재 → 변경을 보여 주고 묻는다 (#26)."""
        differs = (env.get("data", {}).get("plan") or {}).get("existing_differs") or []
        if differs:
            return bool(self._on_ui(lambda: self._dialog(
                "기존 값과 다름", "모델에 이미 입력된 값과 다릅니다. 입력값으로 바꿀까요?", format_differs(differs),
                ok_text="입력값으로 바꾸기", cancel_text="취소 (모델 그대로)")))
        self._ui_queue.put(lambda: self.write("[계획 — 버튼 실행으로 승인]\n" + summarize(env, limit=4000)))
        return True

    def ask(self, question: str, detail: dict) -> bool:
        # 실행 중 모델 수정(Eigen 재시도, 2차 하중케이스 덮어쓰기)은 묻지 않고 진행하고 로그만 남긴다 (협의 #27)
        if auto_continue(detail):
            body = (format_differs(detail["existing_differs"]) if detail.get("existing_differs")
                    else json.dumps(detail, ensure_ascii=False, default=str))
            self._ui_queue.put(lambda: self.write(f"[자동 진행] {question}\n{body}\n"))
            return True
        text = json.dumps(detail, ensure_ascii=False, indent=2, default=str)[:20000]
        return bool(self._on_ui(lambda: self._dialog("실행 중 질문", question + "\n계속할까요?", text)))

    def _dialog(self, title: str, question: str, body: str, ok_text: str = "계속", cancel_text: str = "멈춤") -> bool:
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.grab_set()
        txt = scrolledtext.ScrolledText(win, width=110, height=30, font=("Consolas", 9))
        txt.insert("1.0", body)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=8, pady=8)
        ttk.Label(win, text=question, wraplength=760).pack(padx=8, anchor="w")
        res = {"ok": False}
        bar = ttk.Frame(win)
        bar.pack(pady=8)

        def close(ok):
            res["ok"] = ok
            win.destroy()
        ttk.Button(bar, text=ok_text, command=lambda: close(True)).pack(side="left", padx=6)
        ttk.Button(bar, text=cancel_text, command=lambda: close(False)).pack(side="left", padx=6)
        win.protocol("WM_DELETE_WINDOW", lambda: close(False))
        self.root.wait_window(win)
        return res["ok"]

    def start(self, argv: list[str], then=None):
        """CLI 명령(들)을 작업 스레드에서 실행. argv 가 list 의 list 면 차례로, 실패하면 멈춤."""
        if self.busy:
            return
        seq = argv if argv and isinstance(argv[0], list) else [argv]
        self._set_busy(True)

        def work():
            cli.CONFIRM, cli.ASK = self.confirm, self.ask
            env = None
            try:
                for a in seq:
                    self._ui_queue.put(lambda a=a: self.write("\n> python -m lcs " + " ".join(a)))
                    try:
                        env, code = cli.run(a)
                    except Exception as e:  # cli.run 은 대부분 잡지만, 혹시 새는 오류
                        self._ui_queue.put(lambda e=e: _report_crash(e))
                        break
                    except SystemExit:
                        env, code = {"status": "failed", "step": " ".join(a),
                                     "error": {"code": "BAD_ARGS", "message": "명령 인자 오류"}}, 1
                    self._ui_queue.put(lambda e=env: self._show(e))
                    if code != cli.EXIT_OK:
                        break
                if then and env and env.get("status") == "ok":
                    self._ui_queue.put(lambda e=env: then(e))
            finally:
                cli.CONFIRM, cli.ASK = cli._console_confirm, cli._console_ask
                self._ui_queue.put(lambda: self._set_busy(False))
        threading.Thread(target=work, daemon=True).start()

    def _show(self, env: dict):
        if env.get("run_dir"):
            self.last_run_dir = env["run_dir"]
        self.write(summarize(env, limit=4000))
        self.status.set(f"{env.get('step')}: {env.get('status')}")
        if env.get("status") == "failed":
            err = env.get("error") or {}
            messagebox.showerror("실패", f"{err.get('code')}: {err.get('message')}\n\n기록: {env.get('run_dir')}")
        else:
            msg = result_message(env)
            if msg:
                messagebox.showinfo(TITLES.get(env.get("step", ""), env.get("step", "")), msg)

    def _set_busy(self, busy: bool):
        self.busy = busy
        for b in self.buttons:
            b.state(["disabled"] if busy else ["!disabled"])
        if busy:
            self.status.set("실행 중…")

    # -- 입력값 ----------------------------------------------------------------
    def load_inputs(self):
        def fill(env):
            inp = env["data"].get("inputs", {})
            for key, _, kind in FIELDS:
                v = inp.get(key)
                if kind == "check":
                    self.vars[key].set(bool(v))
                else:
                    self.vars[key].set(_fmt_num(v))
        self.start([["excel", "prepare"], ["excel", "check"]], then=fill)

    def input_args(self) -> list[str]:
        args = []
        for key, _, kind in FIELDS:
            if kind == "check":
                args += ["--fv80", "on" if self.vars[key].get() else "off"]
            else:
                v = str(self.vars[key].get()).strip()
                if v:
                    args += [CLI_FLAG[key], v]
        return args

    def save_inputs(self):
        self.start(["excel", "set-input"] + self.input_args())

    # -- MIDAS 작업 ---------------------------------------------------------------
    def apply_g3(self):
        crit = self.vars["phi_criteria"].get() or "내진기준"
        argv = ["midas", "apply-g3", "--criteria", crit, "--interactive", "--verify-endpoints"]
        pf = self.vars["snow_pf"].get().strip()
        if pf:
            argv += ["--snow-pf", pf]
        self.start(argv)

    def apply_effstiff(self):
        if not messagebox.askokcancel(
                "화면 자동조작", "MGT Command Shell 을 화면 자동조작으로 엽니다.\n"
                "[확인] 을 누르면 바로 시작합니다. 끝날 때까지 마우스·키보드를 건드리지 마세요.\n"
                "MIDAS 에서 다른 파일을 열거나 바꾸지 마세요."):
            return
        self.start(["midas", "apply-effstiff", "--interactive"])

    def seismic_run(self):
        self.start([["excel", "prepare"], ["excel", "set-input"] + self.input_args(),
                    ["seismic", "run", "--interactive"]])

    def open_run_dir(self):
        target = self.last_run_dir if self.last_run_dir and os.path.isdir(self.last_run_dir) else os.path.abspath("runs")
        if os.path.isdir(target):
            os.startfile(target)


def _report_crash(exc: BaseException) -> None:
    """콘솔 없이(pythonw) 실행하므로 예상 못 한 오류는 runs/gui_error.log 와 메시지 창으로 알린다."""
    import traceback
    text = "".join(traceback.format_exception(exc))
    try:
        os.makedirs("runs", exist_ok=True)
        with open(os.path.join("runs", "gui_error.log"), "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass
    try:
        messagebox.showerror("GUI 오류", f"{exc}\n\n자세한 내용: " + os.path.join("runs", "gui_error.log"))
    except tk.TclError:
        pass


def main():
    from lcs.core.config import PROJECT_ROOT
    os.chdir(PROJECT_ROOT)
    try:
        root = tk.Tk()
        root.report_callback_exception = lambda et, ev, tb: _report_crash(ev)
        app = App(root)
        app.load_inputs()
        root.mainloop()
    except Exception as e:
        _report_crash(e)


if __name__ == "__main__":
    main()
