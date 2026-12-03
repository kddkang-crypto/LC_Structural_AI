import os
import time
import shutil
import tkinter as tk
from tkinter import messagebox, filedialog

import pythoncom
import win32com.client

import pyautogui
import pyperclip
import pygetwindow as gw

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_DIR = os.path.join(BASE_DIR, "png")
DEBUG_DIR = os.path.join(BASE_DIR, "debug")


def asset_path(filename):
    if os.path.isabs(filename):
        return filename
    return os.path.join(IMAGE_DIR, filename)


def save_debug_screenshot(filename):
    os.makedirs(DEBUG_DIR, exist_ok=True)
    path = os.path.join(DEBUG_DIR, filename)
    pyautogui.screenshot(path)
    return path


def wait_and_click(
    image_file,
    label,
    timeout=10,
    confidence=0.7,
    delay_after_click=1.0,
    region=None,
    return_status=False,
    do_click=True
):
    image_path = asset_path(image_file)
    start = time.time()

    while time.time() - start < timeout:
        try:
            pos = pyautogui.locateCenterOnScreen(
                image_path,
                confidence=confidence,
                grayscale=False,
                region=region
            )

            if pos is not None:
                if do_click:
                    pyautogui.moveTo(pos.x, pos.y, duration=0.15)
                    pyautogui.click()
                    print(f"[OK] {label} 클릭 완료: {pos} / 파일: {image_path}")
                    time.sleep(delay_after_click)
                else:
                    print(f"[OK] {label} 발견(클릭 안 함): {pos} / 파일: {image_path}")

                return "found" if return_status else True

        except pyautogui.ImageNotFoundException:
            pass
        except OSError as e:
            print(f"[실패] 이미지 파일 읽기 오류: {image_path} / {e}")
            return "file_error" if return_status else False

        time.sleep(0.4)

    print(f"[미발견] {label} 이미지를 찾지 못했습니다. / 파일: {image_path}")

    if return_status:
        return "not_found"

    save_debug_screenshot(f"fail_{label}.png")
    return False


def wait_until_image(image_file, label, timeout=600, confidence=0.7, region=None):
    image_path = asset_path(image_file)
    start = time.time()
    last_print = -1

    while time.time() - start < timeout:
        try:
            pos = pyautogui.locateCenterOnScreen(
                image_path,
                confidence=confidence,
                grayscale=False,
                region=region
            )

            if pos is not None:
                print(f"[OK] {label} 화면 확인: {pos}")
                return True

        except pyautogui.ImageNotFoundException:
            pass
        except OSError as e:
            print(f"[실패] 이미지 파일 읽기 오류: {image_path} / {e}")
            return False

        elapsed = int(time.time() - start)
        if elapsed % 10 == 0 and elapsed != last_print:
            print(f"[대기중] {label} 대기... {elapsed}초")
            last_print = elapsed

        time.sleep(0.5)

    print(f"[실패] {label} 창을 찾지 못했습니다. / 파일: {image_path}")
    save_debug_screenshot(f"fail_wait_{label}.png")
    return False


class SeismicLauncher:
    SOURCE_EXCEL = r"C:\midas_auto\xlsx\Pushover_Seismic_Loads.xlsm"
    TARGET_FILENAME = "00 Pushover_Seismic_Loads.xlsm"
    MACRO_NAME = "Spectrum_Function"
    HIGHER_MODE_MACRO_NAME = "고차모드_판정"
    TXT_PATH = r"C:\TXT\Spectrum.txt"

    def __init__(self, root):
        self.root = root
        self.root.title("지진하중 설정")
        self.root.geometry("520x340")
        self.root.resizable(False, False)
        self.root.configure(bg="#d9d9d9")

        pyautogui.PAUSE = 0.15
        pyautogui.FAILSAFE = True

        self.build_ui()

    def browse_folder(self):
        folder = filedialog.askdirectory()
        if folder:
            self.folder_var.set(folder)

    def build_ui(self):
        main = tk.Frame(self.root, bg="#d9d9d9", padx=15, pady=15)
        main.pack(fill="both", expand=True)

        self.folder_var = tk.StringVar(value="")
        self.design_spectrum_var = tk.StringVar(value="KDS(41-17-00:2019)")
        self.seismic_zone_var = tk.StringVar(value="1")
        self.ie_var = tk.StringVar(value="1")
        self.r_var = tk.StringVar(value="1")
        self.s_var = tk.StringVar(value="0.176")
        self.site_var = tk.StringVar(value="S4")
        self.eigen_var = tk.StringVar(value="12")
        self.fv80_var = tk.BooleanVar(value=False)

        form = tk.LabelFrame(
            main,
            text="지진하중 입력",
            bg="#d9d9d9",
            font=("맑은 고딕", 10, "bold"),
            padx=12,
            pady=12
        )
        form.pack(fill="both", expand=True)

        tk.Label(form, text="폴더 지정", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=0, column=0, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.folder_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=0, column=1, columnspan=4, sticky="we", padx=(10, 8), pady=6
        )
        tk.Button(
            form,
            text="찾아보기",
            command=self.browse_folder,
            font=("맑은 고딕", 9),
            width=10
        ).grid(
            row=0, column=5, sticky="w", pady=6
        )

        tk.Label(form, text="Design Spectrum", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=1, column=0, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.design_spectrum_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=1, column=1, columnspan=5, sticky="we", padx=(10, 0), pady=6
        )

        tk.Label(form, text="Seismic Zone", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=2, column=0, sticky="w", pady=6
        )
        zone_frame = tk.Frame(form, bg="#d9d9d9")
        zone_frame.grid(row=2, column=1, columnspan=2, sticky="w", padx=(10, 20), pady=6)

        tk.Radiobutton(
            zone_frame,
            text="1",
            variable=self.seismic_zone_var,
            value="1",
            bg="#d9d9d9",
            font=("맑은 고딕", 10)
        ).pack(side="left", padx=(0, 15))

        tk.Radiobutton(
            zone_frame,
            text="2",
            variable=self.seismic_zone_var,
            value="2",
            bg="#d9d9d9",
            font=("맑은 고딕", 10)
        ).pack(side="left")

        tk.Label(form, text="IE", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=2, column=3, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.ie_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=2, column=4, sticky="w", padx=(10, 0), pady=6
        )

        tk.Label(form, text="S", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=3, column=0, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.s_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=3, column=1, sticky="w", padx=(10, 20), pady=6
        )

        tk.Label(form, text="R", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=3, column=3, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.r_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=3, column=4, sticky="w", padx=(10, 0), pady=6
        )

        tk.Label(form, text="Site", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=4, column=0, sticky="w", pady=6
        )
        site_frame = tk.Frame(form, bg="#d9d9d9")
        site_frame.grid(row=4, column=1, columnspan=4, sticky="w", padx=(10, 0), pady=6)

        for site in ["S1", "S2", "S3", "S4", "S5"]:
            tk.Radiobutton(
                site_frame,
                text=site,
                variable=self.site_var,
                value=site,
                bg="#d9d9d9",
                font=("맑은 고딕", 10)
            ).pack(side="left", padx=(0, 12))

        tk.Label(form, text="Option", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=5, column=0, sticky="w", pady=6
        )
        tk.Checkbutton(
            form,
            text="Fv 80% 적용",
            variable=self.fv80_var,
            bg="#d9d9d9",
            font=("맑은 고딕", 10)
        ).grid(
            row=5, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=6
        )

        tk.Label(form, text="Eigen", bg="#d9d9d9", font=("맑은 고딕", 10)).grid(
            row=5, column=3, sticky="w", pady=6
        )
        tk.Entry(
            form,
            textvariable=self.eigen_var,
            font=("맑은 고딕", 10),
            width=12
        ).grid(
            row=5, column=4, sticky="w", padx=(10, 0), pady=6
        )

        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(4, weight=1)

        btn_frame = tk.Frame(main, bg="#d9d9d9")
        btn_frame.pack(fill="x", pady=(12, 0))

        tk.Button(
            btn_frame,
            text="닫기",
            command=self.root.destroy,
            font=("맑은 고딕", 10),
            width=12
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_frame,
            text="확인",
            command=self.run_process,
            font=("맑은 고딕", 10),
            width=12
        ).pack(side="right")

    def click_results_if_needed(self):
        status = wait_and_click(
            image_file="Results_1.png",
            label="Results_Active_Check",
            timeout=1.0,
            confidence=0.9,
            delay_after_click=0.0,
            return_status=True,
            do_click=False
        )

        if status == "found":
            print("[INFO] Results_1.png 발견 -> 이미 선택된 상태로 판단, 생략")
            return True

        status = wait_and_click(
            image_file="Results.png",
            label="Results_Button_Click",
            timeout=2.0,
            confidence=0.9,
            delay_after_click=0.3,
            return_status=True,
            do_click=True
        )

        if status == "found":
            print("[OK] Results.png 발견 -> 클릭 완료")
            return True

        print("[INFO] Results 버튼 이미지를 찾지 못해 생략")
        return False

    def activate_window_contains(self, keyword, timeout=10):
        end_time = time.time() + timeout

        while time.time() < end_time:
            wins = gw.getWindowsWithTitle(keyword)
            visible_wins = [w for w in wins if w.title.strip()]

            if visible_wins:
                win = visible_wins[0]
                try:
                    if win.isMinimized:
                        win.restore()
                        time.sleep(0.3)
                    win.activate()
                    time.sleep(0.5)
                    return win
                except Exception:
                    pass

            time.sleep(0.3)

        return None

    def activate_midas_window(self, timeout=10):
        end_time = time.time() + timeout

        while time.time() < end_time:
            candidates = []
            for title in gw.getAllTitles():
                t = (title or "").strip()
                if "MIDAS GEN NX" in t.upper() or "MIDAS GEN" in t.upper():
                    candidates.append(t)

            if candidates:
                try:
                    win = gw.getWindowsWithTitle(candidates[0])[0]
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

    def get_target_workbook(self, target_excel):
        pythoncom.CoInitialize()
        excel = win32com.client.GetActiveObject("Excel.Application")
        target_excel = os.path.abspath(target_excel)

        wb = None
        for book in excel.Workbooks:
            try:
                if os.path.abspath(book.FullName).lower() == target_excel.lower():
                    wb = book
                    break
            except Exception:
                pass

        if wb is None:
            wb = excel.Workbooks.Open(target_excel)

        return excel, wb

    def paste_clipboard_to_excel_sheet(self, target_excel, sheet_name, cell="A1", clear_range=None):
        try:
            excel, wb = self.get_target_workbook(target_excel)
            ws = wb.Worksheets(sheet_name)

            if clear_range:
                ws.Range(clear_range).ClearContents()

            ws.Activate()
            ws.Range(cell).Select()
            excel.Application.ActiveWindow.ScrollRow = 1
            excel.Application.ActiveWindow.ScrollColumn = 1
            ws.Paste(ws.Range(cell))
            wb.Save()

            print(f"[OK] Excel 붙여넣기 완료 -> {sheet_name}!{cell}")
            return True, None

        except Exception as e:
            return False, str(e)

    def run_macro_and_keep_excel_open(self, target_excel):
        try:
            pythoncom.CoInitialize()

            excel = win32com.client.Dispatch("Excel.Application")
            excel.Visible = True
            excel.DisplayAlerts = False

            target_excel = os.path.abspath(target_excel)
            wb = excel.Workbooks.Open(target_excel)
            ws = wb.Worksheets("지진하중")

            ws.Range("C1").Value = self.design_spectrum_var.get().strip()
            ws.Range("C2").Value = self.seismic_zone_var.get().strip()
            ws.Range("B3").Value = self.ie_var.get().strip()
            ws.Range("D3").Value = self.r_var.get().strip()
            ws.Range("B4").Value = self.s_var.get().strip()
            ws.Range("D4").Value = self.site_var.get().strip()
            ws.Range("F1").Value = self.eigen_var.get().strip()
            ws.Range("E6").Value = True if self.fv80_var.get() else False

            ws.Range("G3").Value = True
            ws.Range("G4").Value = True
            ws.Range("G5").Value = True
            ws.Range("G6").Value = False
            ws.Range("G7").Value = False

            wb.Save()

            macro_full_name = f"'{wb.Name}'!{self.MACRO_NAME}"
            excel.Application.Run(macro_full_name)

            wb.Save()
            return True, None

        except Exception as e:
            return False, str(e)

    def paste_to_mode_shape_sheet(self, target_excel):
        try:
            excel, wb = self.get_target_workbook(target_excel)

            ws_mode = wb.Worksheets("Mode_Shape")
            ws_mode.Range("A6:O1000").ClearContents()
            ws_mode.Activate()
            ws_mode.Range("A6").Select()

            try:
                excel.Application.ActiveWindow.ScrollRow = 1
                excel.Application.ActiveWindow.ScrollColumn = 1
            except Exception:
                pass

            ws_mode.Paste(ws_mode.Range("A6"))
            wb.Save()

            return True, None

        except Exception as e:
            return False, str(e)
        
    def get_mode_shape_min_j2_j4(self, target_excel):
        try:
            excel, wb = self.get_target_workbook(target_excel)
            ws_mode = wb.Worksheets("Mode_Shape")

            vals = ws_mode.Range("J2:J4").Value
            nums = []

            for row in vals:
                v = row[0]
                if v is None or v == "":
                    continue
                nums.append(float(v))

            if not nums:
                return False, "Mode_Shape!J2:J4 값이 비어 있습니다.", None

            min_val = min(nums)
            print(f"[INFO] Mode_Shape!J2:J4 최소값 = {min_val}")
            return True, None, min_val

        except Exception as e:
            return False, str(e), None
        
    def rerun_spectrum_with_eigen_50(self, target_excel):
        try:
            excel, wb = self.get_target_workbook(target_excel)
            ws = wb.Worksheets("지진하중")

            ws.Range("F1").Value = 50
            self.eigen_var.set("50")
            wb.Save()

            macro_full_name = f"'{wb.Name}'!{self.MACRO_NAME}"
            excel.Application.Run(macro_full_name)

            wb.Save()
            print("[OK] Eigen=50으로 Spectrum_Function 재실행 완료")
            return True, None

        except Exception as e:
            return False, str(e)        
        
    def set_second_stage_conditions_and_run_macro(self, target_excel):
        try:
            excel, wb = self.get_target_workbook(target_excel)
            ws_load = wb.Worksheets("지진하중")

            ws_load.Range("G3").Value = False
            ws_load.Range("G4").Value = False
            ws_load.Range("G5").Value = False
            ws_load.Range("G6").Value = True
            ws_load.Range("G7").Value = True

            wb.Save()

            macro_full_name = f"'{wb.Name}'!{self.MACRO_NAME}"
            excel.Application.Run(macro_full_name)

            wb.Save()
            print("[OK] 2차 조건(G3~G7) 변경 후 Spectrum_Function 실행 완료")
            return True, None

        except Exception as e:
            return False, str(e)

    def send_spectrum_txt_to_midas(self, stop_after_f5=False):
        txt_path = self.TXT_PATH

        end_time = time.time() + 15
        while time.time() < end_time:
            if os.path.exists(txt_path):
                break
            time.sleep(0.2)

        if not os.path.exists(txt_path):
            return False, f"텍스트 파일을 찾지 못했습니다: {txt_path}"

        notepad_win = self.activate_window_contains("Spectrum.txt - 메모장", timeout=3)
        if not notepad_win:
            notepad_win = self.activate_window_contains("Spectrum.txt - Notepad", timeout=3)
        if not notepad_win:
            notepad_win = self.activate_window_contains("Spectrum.txt", timeout=5)

        if not notepad_win:
            return False, "Spectrum.txt 메모장 창을 찾지 못했습니다."

        time.sleep(0.5)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "c")
        time.sleep(0.3)

        try:
            with open(txt_path, "r", encoding="utf-8") as f:
                pyperclip.copy(f.read())
        except UnicodeDecodeError:
            with open(txt_path, "r", encoding="cp949") as f:
                pyperclip.copy(f.read())
        except Exception:
            pass

        midas_win = self.activate_midas_window(timeout=10)
        if not midas_win:
            return False, "실행 중인 MIDAS 창을 찾지 못했습니다."

        pyautogui.hotkey("ctrl", "f12")
        time.sleep(0.2)

        pyautogui.press("tab", presses=12, interval=0.01)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.2)

        pyautogui.hotkey("alt", "r")
        time.sleep(0.1)
        pyautogui.press("enter")
        time.sleep(0.5)

        ok_run = wait_and_click(
            image_file="run.png",
            label="MGT Command Shell_Run",
            timeout=20,
            confidence=0.8,
            delay_after_click=0.3
        )
        if not ok_run:
            return False, "MGT Command Shell Run 버튼을 찾지 못했습니다."

        ok_close = wait_and_click(
            image_file="Close.png",
            label="MGT Command Shell_Close",
            timeout=20,
            confidence=0.8,
            delay_after_click=0.3
        )
        if not ok_close:
            return False, "MGT Command Shell Close 버튼을 찾지 못했습니다."

        pyautogui.press("f5")
        time.sleep(0.5)

        if stop_after_f5:
            print("[OK] F5 실행 후 종료")
            return True, None

        ok_analysis = wait_until_image(
            image_file="Perform_Analysis.png",
            label="FEA_solver_running",
            timeout=600,
            confidence=0.99,
        )
        if not ok_analysis:
            return False, "Perform_Analysis를 찾지 못했습니다."

        self.click_results_if_needed()

        ok_results = wait_and_click(
            image_file="Results_Tables.png",
            label="Results_Tables",
            timeout=20,
            confidence=0.8,
            delay_after_click=0.3
        )
        if not ok_results:
            return False, "Results_Tables 버튼을 찾지 못했습니다."

        pyautogui.press("down", presses=14, interval=0.01)
        pyautogui.press("enter")

        ok_ok = wait_and_click(
            image_file="OK.png",
            label="Vibration_Mode_Shape_OK",
            timeout=20,
            confidence=0.8,
            delay_after_click=0.3
        )
        if not ok_ok:
            return False, "Vibration_Mode_Shape_OK 버튼을 찾지 못했습니다."

        ok_all = wait_and_click(
            image_file="Mode_Shape_All.png",
            label="Vibration_Mode_Shape_All",
            timeout=20,
            confidence=0.8,
            delay_after_click=0.3
        )
        if not ok_all:
            return False, "Vibration_Mode_Shape_All 버튼을 찾지 못했습니다."

        pyautogui.hotkey("ctrl", "c")
        time.sleep(0.2)

        return True, None

    def wait_analysis_after_f5(self):
        ok_analysis = wait_until_image(
            image_file="Perform_Analysis.png",
            label="FEA_solver_running",
            timeout=600,
            confidence=0.99,
        )
        if not ok_analysis:
            return False, "Perform_Analysis를 찾지 못했습니다."
        return True, None

    def run_story_and_higher_mode_workflow(self, target_excel):
        try:
            midas_win = self.activate_midas_window(timeout=10)
            if not midas_win:
                return False, "실행 중인 MIDAS 창을 찾지 못했습니다."

            pyautogui.press("f10")
            time.sleep(1.0)

            ok = wait_and_click(
                image_file="Story_All.png",
                label="Story_All",
                timeout=20,
                confidence=0.8,
                delay_after_click=0.5
            )
            if not ok:
                return False, "Story_All 이미지를 찾지 못했습니다."

            pyautogui.hotkey("ctrl", "c")
            time.sleep(0.5)

            ok = wait_and_click(
                image_file="Close.png",
                label="Story_All_Close",
                timeout=20,
                confidence=0.8,
                delay_after_click=0.5
            )
            if not ok:
                return False, "Story 창 Close 이미지를 찾지 못했습니다."

            ok, err = self.paste_clipboard_to_excel_sheet(
                target_excel=target_excel,
                sheet_name="Story",
                cell="A1",
                clear_range="A:Z"
            )
            if not ok:
                return False, f"Story 시트 붙여넣기 실패: {err}"

            midas_win = self.activate_midas_window(timeout=10)
            if not midas_win:
                return False, "Story_Tables 작업 전 MIDAS 창 활성화 실패"

            ok = wait_and_click(
                image_file="Story_Tables.png",
                label="Story_Tables",
                timeout=20,
                confidence=0.8,
                delay_after_click=0.7
            )
            if not ok:
                return False, "Story_Tables 이미지를 찾지 못했습니다."

            pyautogui.press("down", presses=3, interval=0.1)
            pyautogui.press("enter")
            time.sleep(0.7)

            # Story_Shear.png가 화면에 있는지 확인
            status = wait_and_click(
                image_file="Story_Shear.png",
                label="Story_Shear_Check",
                timeout=1.0,
                confidence=0.9,
                delay_after_click=0.0,
                return_status=True,
                do_click=False
            )

            # Story_Shear.png가 있을 때만 아래 작업 실행
            if status == "found":
                print("[INFO] Story_Shear.png 발견 -> Story Shear 항목 선택 진행")

                pyautogui.press("space")
                time.sleep(0.05)
                pyautogui.press("down")
                time.sleep(0.05)
                pyautogui.press("space")
                time.sleep(0.05)
                pyautogui.press("down")
                time.sleep(0.05)
                pyautogui.press("space")
                time.sleep(0.05)
                pyautogui.press("down")
                time.sleep(0.05)
                pyautogui.press("space")
                time.sleep(0.2)
            else:
                print("[INFO] Story_Shear.png 미발견 -> Story Shear 선택 작업 생략")

            
            pyautogui.press("tab", presses=2, interval=0.1)
            pyautogui.press("enter")
            time.sleep(0.8)

            ok = wait_and_click(
                image_file="Story_Shear_All.png",
                label="Story_Shear_All",
                timeout=20,
                confidence=0.8,
                delay_after_click=0.5
            )
            if not ok:
                return False, "Story_Shear_All 이미지를 찾지 못했습니다."

            pyautogui.press("apps")
            time.sleep(0.1)
            pyautogui.press("down")
            time.sleep(0.1)
            pyautogui.press("enter")
            time.sleep(0.5)

            ok, err = self.paste_clipboard_to_excel_sheet(
                target_excel=target_excel,
                sheet_name="Input",
                cell="A1",
                clear_range="A:Z"
            )
            if not ok:
                return False, f"Input 시트 붙여넣기 실패: {err}"

            excel, wb = self.get_target_workbook(target_excel)
            ws = wb.Worksheets("고차모드")
            ws.Activate()
            ws.Range("A1").Select()

            macro_full_name = f"'{wb.Name}'!{self.HIGHER_MODE_MACRO_NAME}"
            excel.Application.Run(macro_full_name)

            wb.Save()
            print("[OK] 고차모드_판정 매크로 실행 완료")
            return True, None

        except Exception as e:
            return False, str(e)

    def run_process(self):
        target_folder = self.folder_var.get().strip()
        if not target_folder:
            messagebox.showerror("오류", "폴더를 지정하세요.")
            return

        if not os.path.exists(self.SOURCE_EXCEL):
            messagebox.showerror("오류", f"원본 파일이 없습니다.\n{self.SOURCE_EXCEL}")
            return

        try:
            os.makedirs(target_folder, exist_ok=True)
        except Exception as e:
            messagebox.showerror("오류", f"폴더 생성 실패\n{e}")
            return

        target_excel = os.path.join(target_folder, self.TARGET_FILENAME)

        try:
            if not os.path.exists(target_excel):
                shutil.copy2(self.SOURCE_EXCEL, target_excel)
                copied_msg = "복사 완료"
            else:
                copied_msg = "기존 파일 사용"
        except Exception as e:
            messagebox.showerror("오류", f"파일 복사 실패\n{e}")
            return

        ok, err = self.run_macro_and_keep_excel_open(target_excel)
        if not ok:
            messagebox.showerror("오류", f"엑셀 매크로 실행 실패\n{err}")
            return

        ok, err = self.send_spectrum_txt_to_midas()
        if not ok:
            messagebox.showerror("오류", f"MIDAS 전송 실패\n{err}")
            return

        ok, err = self.paste_to_mode_shape_sheet(target_excel)
        if not ok:
            messagebox.showerror("오류", f"Mode_Shape 시트 붙여넣기 실패\n{err}")
            return

        ok, err, min_val = self.get_mode_shape_min_j2_j4(target_excel)
        if not ok:
            messagebox.showerror("오류", f"Mode_Shape J2:J4 확인 실패\n{err}")
            return

        if min_val < 90:
            ok, err = self.rerun_spectrum_with_eigen_50(target_excel)
            if not ok:
                messagebox.showerror("오류", f"Eigen=50 재실행 실패\n{err}")
                return

            ok, err = self.send_spectrum_txt_to_midas()
            if not ok:
                messagebox.showerror("오류", f"Eigen=50 재실행 후 MIDAS 전송 실패\n{err}")
                return

            ok, err = self.paste_to_mode_shape_sheet(target_excel)
            if not ok:
                messagebox.showerror("오류", f"Eigen=50 재실행 후 Mode_Shape 붙여넣기 실패\n{err}")
                return

            ok, err, min_val = self.get_mode_shape_min_j2_j4(target_excel)
            if not ok:
                messagebox.showerror("오류", f"Eigen=50 재실행 후 J2:J4 확인 실패\n{err}")
                return

            if min_val < 90:
                messagebox.showerror(
                    "중단",
                    f"Mode_Shape 시트 J2:J4의 최소값이 {min_val:.2f}로 90 미만입니다.\n"
                    f"Eigen 값을 50으로 변경하여 다시 실행했으나 기준을 만족하지 못해 작업을 중단합니다."
                )
                return

        ok, err = self.set_second_stage_conditions_and_run_macro(target_excel)
        if not ok:
            messagebox.showerror("오류", f"2차 조건 매크로 실행 실패\n{err}")
            return

        ok, err = self.send_spectrum_txt_to_midas(stop_after_f5=True)
        if not ok:
            messagebox.showerror("오류", f"2차 MIDAS 전송 실패\n{err}")
            return
        
        ok, err = self.wait_analysis_after_f5()
        if not ok:
            messagebox.showerror("오류", f"2차 해석 대기 실패\n{err}")
            return

        ok, err = self.run_story_and_higher_mode_workflow(target_excel)
        if not ok:
            messagebox.showerror("오류", f"Story / 고차모드 작업 실패\n{err}")
            return


if __name__ == "__main__":
    root = tk.Tk()
    app = SeismicLauncher(root)
    root.mainloop()