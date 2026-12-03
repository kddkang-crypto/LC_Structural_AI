"""MGT Command Shell 화면 자동조작 — JSON API 로도, /doc/IMPORTMXT 로도 넣을 수 없는 블록 전용.

대상: 유효강성 검토용 하중케이스(*SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS).
- JSON API 엔드포인트가 공식 매뉴얼에 없다.
- /doc/IMPORTMXT 는 실측에서 MIDAS 세션을 끊었다 (rejected, docs/api_verification.md).
- 같은 모델에 MGT Command Shell 로 Spectrum.txt 를 실행하면 문제가 없었다 (사용자 확인).

조작 순서는 기존 프로그램(C:\\midas_auto\\Pushover_Seismic_Loads.py 의 send_spectrum_txt_to_midas)과 같다:
  MIDAS 창 활성화 → Ctrl+F12 → Tab×12 → Ctrl+V → Alt+R, Enter → [Run] 클릭 → [Close] 클릭
버튼 이미지(gui_png\\): run.png·Close.png 는 기존 프로그램 png 폴더에서 복사(원본은 수정하지 않음),
Close_shell.png 는 실제 Command Shell 화면에서 캡처. 화면 배율·테마가 바뀌어 버튼을 못 찾으면 다시 캡처해 바꾼다.

registry 에 'GUI MGT_COMMAND_SHELL' (kind=write) 로 등록해 쓰기 엔드포인트와 같은 규칙으로 막는다:
verified 가 되기 전에는 --verify-endpoints(검증 실행)에서만 쓴다. 결과 확인은 호출한 쪽(mgt_io)이 MGT 내보내기로 한다.
"""
from __future__ import annotations

import time
from pathlib import Path

from lcs.midas.errors import LcsError

IMAGE_DIR = Path(__file__).with_name("gui_png")
REGISTRY_KEY = ("GUI", "MGT_COMMAND_SHELL")


class GuiAutomationError(LcsError):
    """화면 자동조작 실패 (창·버튼을 찾지 못함 등). detail 에 진행 단계와 스크린샷 경로."""
    code = "GUI_AUTOMATION_FAILED"


def build_text(blocks: list[tuple[str, list[str]]]) -> str:
    """[(블록 이름, 줄 목록), ...] → Command Shell 에 붙여넣을 MGT 텍스트 (CRLF, Spectrum.txt 와 같은 형식)."""
    out: list[str] = []
    for name, lines in blocks:
        out.append("*" + name)
        out.extend(lines)
        out.append("")
    return "\r\n".join(out)


def _activate_midas(gw, timeout: float):
    end = time.time() + timeout
    while time.time() < end:
        titles = [t for t in gw.getAllTitles() if t and "MIDAS GEN" in t.upper()]
        if titles:
            try:
                win = gw.getWindowsWithTitle(titles[0])[0]
                if win.isMinimized:
                    win.restore()
                    time.sleep(0.3)
                win.activate()
                time.sleep(0.7)
                return win
            except Exception:
                pass
        time.sleep(0.3)
    return None


def _click_image(pyautogui, name: str, timeout: float, confidence: float = 0.8) -> bool:
    path = str(IMAGE_DIR / name)
    end = time.time() + timeout
    while time.time() < end:
        try:
            pos = pyautogui.locateCenterOnScreen(path, confidence=confidence, grayscale=False)
            if pos is not None:
                pyautogui.moveTo(pos.x, pos.y, duration=0.15)
                pyautogui.click()
                time.sleep(0.3)
                return True
        except pyautogui.ImageNotFoundException:
            pass
        time.sleep(0.4)
    return False


SHELL_TITLE = "MGT Command Shell"
# Close_shell.png: 2026-12-03 실제 Command Shell 화면(run 20261203-155120 gui_fail.png)에서 잘라 만든 이미지.
# Close.png: 기존 프로그램 이미지 (현재 화면과 맞지 않음, 예비)
CLOSE_IMAGES = ("Close_shell.png", "Close.png")


def _shell_windows(gw) -> list:
    return [w for w in gw.getWindowsWithTitle(SHELL_TITLE) if (w.title or "").strip() == SHELL_TITLE]


def _close_shell(gw, pyautogui, timeout: float) -> str | None:
    """Command Shell 창을 닫는다. 창 제목으로 찾아 닫기(WM_CLOSE)를 먼저 쓰고, 안 되면 Close 버튼 이미지.

    2026-12-03 실측(run 20261203-155120): 기존 프로그램의 Close.png 가 현재 화면의 Close 버튼과 맞지 않아 실패.
    명령 자체는 실행됨 ("Execute MGTX command - 0 error(s), 0 warning(s)").
    """
    if _shell_windows(gw):  # 최상위 창으로 보일 때만 창 닫기 (MIDAS 안에 붙은 창이면 목록에 없다)
        end = time.time() + timeout
        while time.time() < end:
            wins = _shell_windows(gw)
            if not wins:
                return "window_close"
            try:
                wins[0].close()
            except Exception:
                pass
            time.sleep(0.5)
    for img in CLOSE_IMAGES:
        if _click_image(pyautogui, img, 3.0):
            return f"image {img}"
    return None


def run_command_shell(text: str, shot_dir: Path, timeout: float = 20.0) -> dict:
    """MGT 텍스트를 MIDAS GEN NX 의 MGT Command Shell 로 실행한다. 실패하면 스크린샷을 남기고 GuiAutomationError."""
    try:
        import pyautogui
        import pygetwindow as gw
        import pyperclip
    except ImportError as e:
        raise GuiAutomationError(f"화면 자동조작 패키지가 없습니다: {e.name}. "
                                 "pip install pyautogui pyperclip pygetwindow opencv-python", {"missing": e.name})
    pyautogui.FAILSAFE = True   # 마우스를 화면 왼쪽 위 모서리로 옮기면 즉시 중단
    pyautogui.PAUSE = 0.15
    steps: list[str] = []
    shot_dir = Path(shot_dir)

    def fail(msg: str):
        shot = shot_dir / "gui_fail.png"
        try:
            pyautogui.screenshot(str(shot))
        except Exception:
            shot = None
        raise GuiAutomationError(msg, {"steps": steps, "screenshot": str(shot) if shot else None})

    try:
        if _activate_midas(gw, 10) is None:
            fail("실행 중인 MIDAS GEN NX 창을 찾지 못했습니다.")
        steps.append("MIDAS 창 활성화")

        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "f12")
        time.sleep(0.8)
        pyautogui.press("tab", presses=12, interval=0.01)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.2)
        pyautogui.hotkey("alt", "r")
        time.sleep(0.1)
        pyautogui.press("enter")
        time.sleep(0.5)
        steps.append("Command Shell 열기·붙여넣기")

        if not _click_image(pyautogui, "run.png", timeout):
            fail("MGT Command Shell 의 Run 버튼을 찾지 못했습니다.")
        steps.append("Run")
        time.sleep(1.0)
        how = _close_shell(gw, pyautogui, 10.0)
        if how is None:
            fail("MGT Command Shell 창을 닫지 못했습니다 (명령은 실행됐을 수 있음 — 재확인 결과를 보세요).")
        steps.append(f"Close ({how})")
    except pyautogui.FailSafeException:
        raise GuiAutomationError("사용자가 마우스를 화면 모서리로 옮겨 자동조작을 중단했습니다.", {"steps": steps})
    time.sleep(1.0)
    return {"steps": steps, "chars": len(text)}
