@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem LC_Structural_AI 지진하중 GUI (P6). 입력값 저장, G3, 유효강성, 지진하중 전체 실행을 버튼으로 한다.
rem 모델을 바꾸는 작업은 계획 창에서 [승인] 을 눌러야 적용된다. 기록은 runs\ 에 남는다.
python -m lcs.gui
if errorlevel 1 pause
