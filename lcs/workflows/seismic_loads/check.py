"""지진하중 결과 점검 (조회 전용). 해석이 끝난 모델에서 결과를 읽어 판정하고 results.json 을 만든다.

기존 프로그램에서 대체하는 단계:
  Results Tables → Vibration Mode Shape 복사 → Mode_Shape 시트 → J2:J4 판정   (질량참여율)
  Story Tables → Story Shear 복사 → Input 시트 → 고차모드_판정 매크로          (고차모드)
"""
from __future__ import annotations

from datetime import datetime

from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.services import connection, results
from lcs.workflows.seismic_loads import judge


def run_check(client: MidasClient, log: RunLog) -> dict:
    st = connection.status(client)
    stories = sorted(({"name": s.get("story_name"), "level": s.get("story_level")} for s in st.get("stories", [])),
                     key=lambda s: -s["level"])
    eigv = connection._first_record(client.get("/db/EIGV"), "EIGV")
    modal = results.get_modal(client)
    shear = results.get_story_shear(client)
    mass = judge.judge_mass_participation(modal, int(eigv.get("iFREQ", modal["mode_count"])))
    higher = judge.judge_higher_mode(shear, stories)

    out = {
        "_schema": "lcs.seismic.check/1",
        "created": datetime.now().isoformat(timespec="seconds"),
        "model": {"fingerprint": st["fingerprint"], "unit": st["unit"], "stories_top_down": stories,
                  "eigen_control": eigv},
        "modal": {"summary": modal["summary"], "modes": modal["modes"]},
        "mass_participation_check": mass,
        "story_shear": shear,
        "higher_mode": higher,
        "conclusions": {
            "mass_participation_ok": mass["ok"],
            "procedure": "비선형정적절차" if not any(h["x_judge"] == "고차모드" or h["y_judge"] == "고차모드" for h in higher)
            else "선형동적절차 적용조건 점검 필요",
            "next_step_if_higher_mode": ("선형동적절차 적용조건 점검 (협의 #19): 가능하면 선형동적절차만, "
                                         "불가하면 비선형정적절차(다축가진 미반영) + 선형동적절차(m×1.33)")
            if any(h["x_judge"] == "고차모드" or h["y_judge"] == "고차모드" for h in higher) else None,
            "higher_mode_stories": [h["story"] + ":" + d for h in higher for d, k in (("X", "x_judge"), ("Y", "y_judge"))
                                    if h[k] == "고차모드"],
        },
    }
    log.write_json("results.json", out)
    summary = {
        "results_file": str(log.dir / "results.json"),
        "eigen_modes": mass["eigen_modes"],
        "mass_participation": {d: {"total": v["total_sum"], "mode_90": v["mode_90"], "first_mode": v["first_mode"],
                                   "period": v["period"]} for d, v in modal["summary"].items()},
        "mass_participation_ok": mass["ok"],
        "next_eigen_modes": mass["next_eigen_modes"],
        "higher_mode": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in h.items()
                         if k in ("story", "x_ratio", "x_judge", "y_ratio", "y_judge")} for h in higher],
        "warnings": [],
    }
    if not mass["ok"]:
        summary["warnings"].append({"code": "MASS_PARTICIPATION_SHORT",
                                    "message": f"누적 질량참여율 90% 미달: {mass['short_directions']}",
                                    "next_eigen_modes": mass["next_eigen_modes"]})
    return summary
