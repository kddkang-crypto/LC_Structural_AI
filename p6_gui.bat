@echo off
cd /d "%~dp0"
rem LC_Structural_AI 지진하중 GUI (P6). 콘솔 창 없이 연다 (pythonw).
rem 모델을 바꾸는 작업은 계획 창에서 [승인] 을 눌러야 적용된다. 기록은 runs\ 에 남는다.
rem 예상 못 한 오류는 메시지 창과 runs\gui_error.log 로 알린다.
start "" pythonw -m lcs.gui
