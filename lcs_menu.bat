@echo off
chcp 65001 >nul
cd /d "%~dp0"
:menu
cls
echo ============================================
echo  LC_Structural_AI  메뉴
echo ============================================
echo   0. GUI 열기 (지진하중 입력·실행)
echo   1. 설정·접속 확인              (모델 변경 없음)
echo   2. G3 관련 현재값 조회          (모델 변경 없음)
echo   3. G3 기본값 입력               (승인 후 변경)
echo   4. 유효강성 하중케이스 확인      (모델 변경 없음)
echo   5. 유효강성 하중케이스 입력      (승인 후 변경, 화면 자동조작)
echo   6. 지진하중 전체 실행            (승인 1회 + 필요 시 질문)
echo   7. 해석 결과 점검               (모델 변경 없음)
echo   8. MGT 내보내기                 (모델 변경 없음)
echo   9. Git 저장 + GitHub 올리기
echo   Q. 끝내기
echo.
set SEL=
set /p SEL=번호: 
if /i "%SEL%"=="Q" goto :eof
if "%SEL%"=="0" call p6_gui.bat
if "%SEL%"=="1" call p1_check.bat
if "%SEL%"=="2" call p3_g3_probe.bat
if "%SEL%"=="3" call p3_apply_g3.bat
if "%SEL%"=="4" call p3_check_effstiff.bat
if "%SEL%"=="5" call p3_apply_effstiff.bat
if "%SEL%"=="6" call p5_seismic_run.bat
if "%SEL%"=="7" call p2_seismic_check.bat
if "%SEL%"=="8" call p3_export_mgt.bat
if "%SEL%"=="9" call git_save.bat
goto menu
