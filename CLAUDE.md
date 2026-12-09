# LC_Structural_AI — AI 에이전트 작업 규칙

이 저장소에서 작업하는 Claude 는 아래 규칙을 따른다.

**작업을 시작하기 전에 `docs/HANDOFF.md` 를 먼저 읽는다** — 진행 상황, 다음 할 일, 코드 구조, 확정된 공학 규칙,
MIDAS API 실측 주의사항이 정리되어 있다. 사용자와의 대화는 한국어로 한다.

## 실행

- MIDAS 와의 모든 통신은 `python -m lcs ...` 명령 또는 `lcs.midas` 모듈을 통해서만 한다.
  MIDAS API 를 직접 호출하는 별도 스크립트를 만들지 않는다.
- 명령 출력(JSON)의 `status`, `error.code` 로 결과를 판단한다. 판단 근거는 run 폴더의
  `result.json`, `api_log.jsonl`, `responses\` 에서 확인한다.

## 모델 변경 금지 원칙

- 조회 명령(`config check`, `midas status`, `midas probe`, `midas endpoints`)은 자유롭게 실행한다.
- 모델을 바꾸는 명령은 반드시 `--plan` 으로 변경계획을 만든 뒤, 사용자가 **채팅에서 승인**한 경우에만
  `--approve <plan_id>` 로 적용한다. 승인 없이 `--approve` 를 실행하지 않는다. (P3 이후 해당)
- `config\endpoints.json` 에서 `kind=write` 항목의 `status` 를 `verified` 로 바꾸는 것은
  `docs\api_verification.md` 에 검증 근거(run_id, GEN NX 버전, 날짜)를 기록한 뒤에만 한다.
- 검증되지 않은 엔드포인트를 우회 호출하지 않는다.

## 해석 실행

- `midas analyze` 는 계획(plan.json)만 만들고 종료 코드 2(승인 필요)를 돌려준다. 계획 내용을 사용자에게
  요약해 보여주고 채팅에서 승인을 받은 뒤에만 `midas analyze --approve <plan_id>` 를 실행한다.
- `--interactive` 는 사람이 콘솔에서 직접 승인할 때만 쓴다. 에이전트는 쓰지 않는다.

## 모델 쓰기 (P3)

- `midas apply-mgt --txt <파일>` / `midas restore --from <run_id>` 는 계획만 만들고 종료 코드 2 를 돌려준다.
  계획의 changes(현재값 → 변경값)와 not_applied 를 사용자에게 요약해 보여주고 채팅에서 승인을 받은 뒤에만
  `--approve <plan_id>` 를 실행한다.
- `--verify-endpoints` 는 아직 검증되지 않은 쓰기 API 를 처음 검증할 때만 쓴다. 쓸 때는 사용자에게 "검증 실행"임을 알린다.
- 적용 결과의 all_verified 가 false 이면 즉시 사용자에게 알리고, 필요하면 restore 계획을 제안한다.

## G3 · 전체 실행 (P3 후반 ~ P5)

- `midas apply-g3`, `seismic run` 도 계획만 만들고 종료 코드 2 를 돌려준다. 계획을 요약해 보여주고 채팅 승인 후 `--approve`.
- `seismic run --approve` 는 중간 질문(Eigen 재시도 등)이 생기면 RUN_STOPPED 로 멈춘다. 질문 내용을 사용자에게 전하고 판단을 받는다.
- `/doc/IMPORTMXT` 는 rejected (세션 끊김·Masonry Strut 할당 삭제 실측). 우회하지 않는다.
- 유효강성 검토용 하중케이스는 `midas apply-effstiff`(기본 `--via shell` = MGT Command Shell 화면 자동조작)로 입력한다.
  화면 자동조작도 registry 의 `GUI MGT_COMMAND_SHELL`(kind=write) 규칙을 따른다: 계획 → 채팅 승인 → `--approve`.
  verified 전에는 `--verify-endpoints` 가 필요하며 "검증 실행"임을 알린다. 실행 중에는 사용자가 마우스·키보드를 쓰지 않아야 하므로
  에이전트가 실행할 때도 사용자에게 먼저 알린다. 결과는 `midas check-effstiff` 로도 확인할 수 있다.
- 엑셀 작업은 `work\00 Pushover_Seismic_Loads.xlsm` 사본으로만 한다. 원본(`C:\midas_auto\xlsx`)은 건드리지 않는다.
- 변경 후 `python -m pytest -q tests` 가 모두 통과해야 한다.

## GUI (P6)

- `p6_gui.bat`(`python -m lcs.gui`)은 사람이 쓰는 화면이다. 사람이 버튼을 누른 것을 계획 승인으로 본다(협의 #24, 계획은 로그·run 폴더에 남음).
  실행 전 계획이 모델에 이미 입력된 값과 다를 때(협의 #26)와 실행 중 이상 상황(엑셀≠Python 판정, 계획 밖 변경)만 대화상자로 묻는다.
  실행 중 Eigen 재시도·2차 하중케이스 덮어쓰기는 묻지 않고 진행한다(협의 #27). 이 예외는 GUI 를 쓰는 사람에게만 해당한다.
- 계획에 `existing_differs`(기존 값과 다른 항목)가 있으면 채팅 요약에서 "현재 → 변경"을 따로 강조해 보여 준다 (협의 #26).
  에이전트는 GUI 를 실행하지 않고, 지금처럼 계획 → 채팅 승인 → `--approve` 를 쓴다.
- `excel set-input` 은 work 사본의 입력 셀만 바꾼다 (MIDAS 변경 없음). R 등 입력값은 사용자가 정한 값만 넣는다 (협의 #17).

## 보안

- MAPI-Key 를 파일, 로그, 커밋, 채팅에 남기지 않는다. 환경변수 `MIDAS_MAPI_KEY` 로만 쓴다.
- `config\settings.json`, `runs\` 는 git 에 넣지 않는다.

## 공학 판단

- 스펙트럼 계산, 고차모드 판정 등 공학 로직의 기준은 기존 Excel VBA 다. Python 으로 옮길 때는 VBA 결과와
  대조해 검증한다.
- 기술 기준이나 판정 조건을 바꾸는 결정은 사용자와 협의 후 `docs\decisions.md` 에 기록한다.

## 기존 프로그램

- `legacy\` 와 `C:\midas_auto` 의 기존 프로그램은 수정하지 않는다. 결과 비교 기준으로만 쓴다.
