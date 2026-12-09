"""푸시오버 화면 자동조작 — JSON API 가 없는 단계 전용.

MIDAS JSON 매뉴얼(2026-12-09 확인)에 없는 기능만 여기서 화면으로 조작한다.
- 평가 단계 선택 (Pushover 탭 → Pre. Eval. 드롭다운 → 2nd Eval.(Pushover))
- Initialize / Update Pushover Hinge Properties
- Pushover Curve 대화상자: 이력모델(Strength Degrading), 층간변위 추가 Step 삭제, 설계스펙트럼 중요도계수 Ie, Draw

해석 실행(일반 해석, 푸시오버 해석)과 상태 확인은 API 로 한다 (run.py).

조작 순서·이미지는 기존 프로그램 C:\\midas_auto\\Pushover.py 와 같다. 이미지는 그 png 폴더에서 복사했다
(lcs/midas/gui_png/pushover/, 원본은 수정하지 않음). 달라진 점:
- 화면 절대좌표 클릭((873,40), (770,87), (1070,96))을 버튼 이미지 클릭으로 바꿨다 (창 크기·해상도에 덜 민감)
- 평가 단계가 이미 2nd Eval.(Pushover) 이면 드롭다운을 건드리지 않고, 바꾼 뒤에는 화면으로 다시 확인한다
- 푸시오버 해석을 API 로 실행하므로 성능곡선 창이 자동으로 뜨지 않으면 리본의 Pushover Curve 버튼으로 연다

중단: 마우스를 화면 왼쪽 위 모서리로 옮기거나(pyautogui FAILSAFE) ESC (keyboard 패키지가 있을 때).
"""
from __future__ import annotations

import time
from pathlib import Path

from lcs.midas.errors import LcsError
from lcs.midas.gui_shell import GuiAutomationError

IMAGE_DIR = Path(__file__).resolve().parents[2] / "midas" / "gui_png" / "pushover"
KEY_HINGE = ("GUI", "PUSHOVER_HINGE")
KEY_CURVE = ("GUI", "PUSHOVER_CURVE")


class PerformancePointNotFound(LcsError):
    """성능곡선 창에 'Failed in Finding the Performance Point' 가 떴다."""
    code = "PUSHOVER_PERFORMANCE_POINT_FAILED"


class UserAborted(LcsError):
    code = "GUI_USER_ABORTED"


class PushoverScreen:
    """pyautogui·pygetwindow 를 주입받아 쓴다 (시험에서는 가짜 객체)."""

    def __init__(self, shot_dir: Path, pyautogui=None, gw=None, sleep=time.sleep, clock=time.time):
        if pyautogui is None or gw is None:
            try:
                import pyautogui as _pg
                import pygetwindow as _gw
            except ImportError as e:
                raise GuiAutomationError(f"화면 자동조작 패키지가 없습니다: {e.name}. "
                                         "pip install pyautogui pygetwindow opencv-python", {"missing": e.name})
            pyautogui, gw = pyautogui or _pg, gw or _gw
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.15
        self.pg = pyautogui
        self.gw = gw
        self.sleep = sleep
        self.clock = clock
        self.shot_dir = Path(shot_dir)
        self.steps: list[str] = []
        self._aborted = False
        self._hotkey = None

    # ------------------------------------------------------------------ 공통
    def start_abort_key(self):
        """ESC 로 중단 (keyboard 패키지가 있을 때만). 없으면 FAILSAFE(화면 모서리)만 쓴다."""
        try:
            import keyboard
            self._hotkey = keyboard.add_hotkey("esc", self._set_abort)
        except Exception:
            self._hotkey = None

    def stop_abort_key(self):
        if self._hotkey is not None:
            try:
                import keyboard
                keyboard.remove_hotkey(self._hotkey)
            except Exception:
                pass
            self._hotkey = None

    def _set_abort(self):
        self._aborted = True

    def _check_abort(self):
        if self._aborted:
            raise UserAborted("사용자가 ESC 로 화면 자동조작을 중단했습니다.", {"steps": self.steps})

    def fail(self, msg: str, exc=GuiAutomationError):
        shot = self.shot_dir / f"gui_fail_{len(self.steps):02d}.png"
        try:
            self.pg.screenshot(str(shot))
        except Exception:
            shot = None
        raise exc(msg, {"steps": list(self.steps), "screenshot": str(shot) if shot else None})

    def _img(self, name: str) -> str:
        return str(IMAGE_DIR / name)

    def _locate(self, name: str, confidence: float, center: bool = True):
        try:
            if center:
                return self.pg.locateCenterOnScreen(self._img(name), confidence=confidence, grayscale=False)
            return self.pg.locateOnScreen(self._img(name), confidence=confidence, grayscale=False)
        except Exception as e:  # ImageNotFoundException 등 — 못 찾은 것으로 본다
            if type(e).__name__ in ("ImageNotFoundException",):
                return None
            if isinstance(e, OSError):
                raise GuiAutomationError(f"버튼 이미지 파일을 읽지 못했습니다: {name}", {"error": str(e)})
            return None

    def visible(self, name: str, timeout: float = 0.0, confidence: float = 0.8) -> bool:
        end = self.clock() + timeout
        while True:
            self._check_abort()
            if self._locate(name, confidence) is not None:
                return True
            if self.clock() >= end:
                return False
            self.sleep(0.3)

    def wait_any(self, names: list[str], timeout: float, confidence: float = 0.8) -> str | None:
        end = self.clock() + timeout
        while True:
            self._check_abort()
            for n in names:
                if self._locate(n, confidence) is not None:
                    return n
            if self.clock() >= end:
                return None
            self.sleep(0.5)

    def click(self, names, label: str, timeout: float = 10.0, confidence: float = 0.8, after: float = 0.3,
              required: bool = True) -> bool:
        names = [names] if isinstance(names, str) else list(names)
        end = self.clock() + timeout
        while True:
            self._check_abort()
            for n in names:
                pos = self._locate(n, confidence)
                if pos is not None:
                    self.pg.moveTo(pos.x, pos.y, duration=0.15)
                    self.pg.click()
                    self.steps.append(f"{label} 클릭")
                    self.sleep(after)
                    return True
            if self.clock() >= end:
                break
            self.sleep(0.4)
        if required:
            self.fail(f"화면에서 '{label}' 버튼을 찾지 못했습니다 (이미지: {', '.join(names)}).")
        self.steps.append(f"{label} 없음 → 건너뜀")
        return False

    def click_relative(self, name: str, label: str, dx: int, dy: int, timeout: float = 10.0,
                       confidence: float = 0.85, after: float = 0.1):
        """이미지 왼쪽 끝에서 dx, 아래 끝에서 dy 만큼 떨어진 곳 클릭 (기존 wait_and_click_below 와 같은 계산)."""
        end = self.clock() + timeout
        while True:
            self._check_abort()
            box = self._locate(name, confidence, center=False)
            if box is not None:
                x, y = box.left + dx, box.top + box.height + dy
                self.pg.moveTo(x, y, duration=0.15)
                self.pg.click()
                self.steps.append(f"{label} 클릭 ({x},{y})")
                self.sleep(after)
                return True
            if self.clock() >= end:
                self.fail(f"화면에서 '{label}' 위치 기준 이미지({name})를 찾지 못했습니다.")
            self.sleep(0.3)

    def press(self, key: str, presses: int = 1, interval: float = 0.02):
        self._check_abort()
        self.pg.press(key, presses=presses, interval=interval)

    def activate_midas(self, timeout: float = 20.0):
        end = self.clock() + timeout
        while True:
            self._check_abort()
            titles = [t for t in self.gw.getAllTitles() if t and "MIDAS GEN NX" in t.upper()]
            if titles:
                try:
                    win = self.gw.getWindowsWithTitle(titles[0])[0]
                    if win.isMinimized:
                        win.restore()
                        self.sleep(0.3)
                    if not win.isActive:
                        win.activate()
                    if not win.isMaximized:
                        win.maximize()
                    self.sleep(0.7)
                    self.steps.append("MIDAS 창 활성화")
                    return win
                except Exception:
                    pass
            if self.clock() >= end:
                self.fail("실행 중인 MIDAS GEN NX 창을 찾지 못했습니다.")
            self.sleep(0.3)

    # ------------------------------------------------------------------ 단계
    def open_pushover_tab(self):
        self.click(["Pushover_1.png", "Pushover_2.png"], "Pushover 탭", timeout=10, confidence=0.9, after=0.3)

    def open_seismic_tab(self):
        """평가 단계 드롭다운·힌지 초기화/갱신 버튼이 있는 'Seismic Perform.' 탭.

        2026-12-09 실측(run 20261209-145802 gui_fail_02.png): GEN NX 2026 의 Pushover 탭에는 평가 단계 드롭다운이 없다.
        기존 Pushover.py 의 좌표 (873,40) 이 이 탭이다. Seismic_Perform_tab.png 는 그 스크린샷에서 잘라 만든 이미지(선택 안 된 상태).
        """
        if self.wait_any(["Linear_Eval.png", "2nd_Eval_1.png", "2nd_Eval_2.png", "2nd_Eval_3.png",
                          "initialize_pushover_hinge.png"],
                         timeout=0, confidence=0.85):
            self.steps.append("Seismic Perform. 탭 이미 열림")
            return
        self.click("Seismic_Perform_tab.png", "Seismic Perform. 탭", timeout=10, confidence=0.85, after=0.5)

    def select_second_eval(self):
        """평가 단계를 2nd Eval.(Pushover) 로. 이미 그 상태면 그대로 둔다."""
        # GEN NX 2026 (2026-12-09 실측, run 20261209-150002 dropdown_open.png): Evaluation Type 목록은
        # Linear Eval. / m-Factor / Pushover 세 개. 예전 화면(2nd_Eval_*.png: Pre/1st/2nd Eval.)도 함께 찾는다.
        if self.wait_any(["2nd_Eval_3.png", "initialize_pushover_hinge.png"], timeout=1.0, confidence=0.9):
            self.steps.append("평가 단계 이미 Pushover")
            return
        self.click(["Linear_Eval.png", "2nd_Eval_1.png", "2nd_Eval_2.png"], "평가 단계(Evaluation Type) 드롭다운",
                   timeout=10, confidence=0.85, after=0.8)
        if not self.click("Eval_Pushover_item.png", "평가 단계 목록의 Pushover", timeout=3, confidence=0.85,
                          after=0.8, required=False):
            self.press("down", presses=3, interval=0.05)   # 예전 화면: 기존 Pushover.py 의 down×3 → enter
            self.press("enter")
            self.sleep(0.8)
        ok = self.wait_any(["initialize_pushover_hinge.png", "2nd_Eval_3.png"], timeout=5.0, confidence=0.85)
        if not ok and self.visible("Linear_Eval.png", timeout=0, confidence=0.85):
            self.fail("평가 단계를 Pushover 로 바꾸지 못했습니다 (아직 Linear Eval.).")
        self.steps.append("평가 단계 Pushover 선택")

    def initialize_hinges(self):
        """Initialize Pushover Hinge Properties → OK → 안내창 Enter (기존: Enter×5)."""
        self.open_seismic_tab()
        self.select_second_eval()
        self.click("initialize_pushover_hinge.png", "Initialize Pushover Hinge Properties", timeout=15, after=0.5)
        self.click("OK.png", "힌지 초기화 OK", timeout=15, confidence=0.7, after=0.2)
        self.press("enter", presses=5, interval=0.05)
        self.sleep(1.0)
        self.steps.append("힌지 초기화 완료")

    def update_hinges(self):
        """Update Pushover Hinge Properties: Tab×8 → End (목록 마지막 항목) → OK → Enter×3 (기존과 같음)."""
        self.open_seismic_tab()
        self.click("Update_pushover_hinge.png", "Update Pushover Hinge Properties", timeout=20, after=0.5)
        self.press("tab", presses=8, interval=0.02)
        self.press("end")
        self.click("OK.png", "힌지 갱신 OK", timeout=20, after=0.2)
        self.press("enter", presses=3, interval=0.05)
        self.sleep(0.5)
        self.steps.append("힌지 갱신 완료")

    CURVE_TITLE = "Pushover Curve"

    def close_auto_curve_windows(self, wait: float = 3.0) -> int:
        """API 푸시오버 해석 뒤 자동으로 뜨는 일반 'Pushover Curve' 창들을 닫는다 (POGD bSHOWGRAPHAFTER).

        2026-12-09 실측(run 20261209-150801): /doc/ANAL(TYPE Pushover) 뒤 Pushover 탭 형식(FEMA440/EC8) 성능곡선 창과
        그래프 창이 함께 뜬다. 그 창에서는 성능점·설계스펙트럼·추가 Step 이 꺼져 있고, 열려 있는 동안 리본 버튼도 꺼진다.
        창 제목으로 닫으면(WM_CLOSE) 설정 변경 없이 닫힌다.
        """
        self.sleep(wait)   # 해석 응답 직후 창이 뜰 시간
        closed = 0
        for _ in range(6):
            wins = [w for w in self.gw.getWindowsWithTitle(self.CURVE_TITLE) if (w.title or "").strip() == self.CURVE_TITLE]
            if not wins:
                break
            for w in wins:
                try:
                    w.close()
                    closed += 1
                except Exception:
                    pass
            self.sleep(0.8)
        self.steps.append(f"자동으로 뜬 일반 Pushover Curve 창 {closed}개 닫음")
        return closed

    def open_curve(self, timeout: float = 60.0):
        """Seismic Perform. 탭 > Result > Pushover Curve 로 성능평가 성능곡선 창을 연다. 성능점 못 찾음이면 중단.

        Pushover 탭의 Pushover Curve 는 성능점 기능이 꺼진 일반 창이므로 쓰지 않는다.
        창 확인은 'Define Design Spectrum' 버튼(성능평가 창에만 있음)으로 한다.
        """
        self.close_auto_curve_windows()
        self.open_seismic_tab()
        self.click(["Seismic_Pushover_Curve.png", "Pushover_curve_C.png"], "Seismic Perform. Pushover Curve",
                   timeout=15, confidence=0.85, after=1.5)
        seen = self.wait_any(["error_performance_point.png", "Define_Design_Spectrum.png"], timeout)
        if seen == "error_performance_point.png":
            self.fail("성능점을 찾지 못했습니다 (Failed in Finding the Performance Point).", PerformancePointNotFound)
        if seen is None:
            self.fail("성능평가 Pushover Curve 창을 찾지 못했습니다.")
        self.steps.append("성능평가 Pushover Curve 창 확인")

    def set_strength_degrading(self):
        if self.visible("Strength_Degrading.png", timeout=2.0, confidence=0.7):
            self.steps.append("이력모델 이미 Strength Degrading")
            return
        if self.click("Bilinear_Hysteretic.png", "이력모델 드롭다운", timeout=5, confidence=0.7, after=0.2, required=False):
            self.press("down", presses=2)
            self.press("enter")
            self.sleep(0.1)
            self.steps.append("이력모델 Strength Degrading 선택")

    def clear_additional_steps(self, max_rows: int = 50) -> int:
        """Additional Pushover Step for Story Drift 목록을 모두 지우고 닫는다. 지운 행 수를 돌려준다."""
        self.click("Additional_Pushover_Step_for_Story_Drift.png", "Additional Pushover Step for Story Drift",
                   timeout=15, confidence=0.7, after=0.3)
        deleted = 0
        while deleted < max_rows:
            if self.visible("Additional_Step_Data_1.png", timeout=1.0, confidence=0.98):   # 빈 목록
                break
            self.click_relative("Additional_Step_Data.png", f"추가 Step 행 {deleted + 1}", dx=40, dy=10, timeout=3)
            if not self.click("Delete.png", f"Delete {deleted + 1}", timeout=5, confidence=0.95, after=0.2,
                              required=False):
                break
            deleted += 1
        self.click_relative("Additional_Step_Data.png", "추가 Step 창 닫기", dx=160, dy=180, timeout=3)
        self.sleep(0.1)
        self.steps.append(f"추가 Step {deleted}건 삭제")
        return deleted

    def set_importance_factor(self, factor: str):
        """Define Design Spectrum → 중요도계수(Ie) 입력 → 확인 (기존과 같은 위치 계산)."""
        self.click("Define_Design_Spectrum.png", "Define Design Spectrum", timeout=20, after=0.3)
        self.click_relative("Ie.png", "Importance Factor(Ie) 입력칸", dx=200, dy=-10, timeout=10)
        self.pg.hotkey("ctrl", "a")
        self.sleep(0.05)
        self.pg.write(factor, interval=0.02)
        self.click_relative("Ie.png", "설계스펙트럼 확인", dx=150, dy=140, timeout=10)
        self.steps.append(f"중요도계수 Ie = {factor}")

    def draw(self):
        self.click("Draw.png", "Draw", timeout=20, after=0.5)

    def close_curve(self):
        self.click("OK.png", "Pushover Curve 닫기(OK)", timeout=20, after=0.3)
