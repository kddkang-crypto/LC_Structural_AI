# LC_Structural_AI — AI 에이전트 작업 규칙

이 저장소에서 작업하는 Claude 는 아래 규칙을 따른다.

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

## 보안

- MAPI-Key 를 파일, 로그, 커밋, 채팅에 남기지 않는다. 환경변수 `MIDAS_MAPI_KEY` 로만 쓴다.
- `config\settings.json`, `runs\` 는 git 에 넣지 않는다.

## 공학 판단

- 스펙트럼 계산, 고차모드 판정 등 공학 로직의 기준은 기존 Excel VBA 다. Python 으로 옮길 때는 VBA 결과와
  대조해 검증한다.
- 기술 기준이나 판정 조건을 바꾸는 결정은 사용자와 협의 후 `docs\decisions.md` 에 기록한다.

## 기존 프로그램

- `legacy\` 와 `C:\midas_auto` 의 기존 프로그램은 수정하지 않는다. 결과 비교 기준으로만 쓴다.
