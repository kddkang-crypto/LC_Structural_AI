"""푸시오버 흐름(lcs.workflows.pushover) 시험 — MIDAS·화면 없이 실행.

실측 응답: tests/fixtures/genx_20261209_pushover/ (run 20261209-145108_midas_probe, POGD·POLC·PHGE·UNIT·STOR)
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lcs.core.runlog import RunLog
from lcs.midas.errors import EndpointBlocked
from lcs.midas.registry import Registry
from lcs.workflows.pushover import run as prun
from lcs.workflows.pushover import screen as scr

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "genx_20261209_pushover"


def _fixture(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


class FakeClient:
    def __init__(self, overrides=None):
        self.registry = Registry.load(ROOT / "config" / "endpoints.json")
        self.calls = []
        self.data = {f"/db/{k}": _fixture(k) for k in ("UNIT", "STOR", "POGD", "POLC", "PHGE")}
        self.data.update(overrides or {})

    def get(self, path, timeout=None):
        return self.request("GET", path)

    def request(self, method, path, body=None, timeout=None, approved=False, verifying=False):
        self.registry.check(method, path, approved=approved, verifying=verifying)
        self.calls.append((method, path, body))
        if method == "GET":
            return self.data[path]
        if path == "/post/TEXT":
            return {"PO_DISP": {"DIST": "mm", "HEAD": ["Index", "Node", "Load", "Step", "Dx", "Dy", "Dz", "Rx", "Ry", "Rz"],
                                "DATA": [["1", "9999", "PO_X(+)", "1", "1.0", "0", "0", "0", "0", "0"],
                                         ["2", "9999", "PO_X(+)", "2", "2.5", "0", "0", "0", "0", "0"]]}}
        return {"message": "MIDAS GEN NX command complete"}


class FakeScreen:
    """PushoverScreen 과 같은 메서드 이름. 호출 순서를 calls 에 기록한다."""

    def __init__(self, log_to=None):
        self.steps = []
        self.calls = log_to if log_to is not None else []

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append(("GUI", name, a))
            return 0
        return f


class PushoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_period_factor_same_as_legacy(self):
        self.assertEqual(prun.RECUR_FACTORS, {"1000": "1.0", "1400": "1.2", "2400": "1.5"})
        self.assertEqual(prun.normalize_period("2400년"), "2400")
        with self.assertRaises(prun.PlanError):
            prun.normalize_period("500")

    def test_read_setup_real_model(self):
        s = prun.read_setup(FakeClient())
        self.assertEqual([c["name"] for c in s["load_cases"]], ["PO_X(+)"])
        lc = s["load_cases"][0]
        self.assertEqual((lc["control_node"], lc["direction"], lc["target_disp"]), (9999, "DX", 100))
        self.assertEqual(s["hinges"]["count"], 109)
        self.assertEqual(s["control"]["initial_load"], ["DL×1", "LL×0.25"])
        self.assertEqual(s["warnings"], [])

    def test_plan_steps_and_factor(self):
        log = RunLog(self.runs, "pushover_run_plan")
        plan = prun.make_plan(FakeClient(), log, "1400")
        self.assertTrue(plan["ready"])
        self.assertEqual(plan["importance_factor"], "1.2")
        self.assertEqual(len(plan["steps"]), 7)
        self.assertTrue((log.dir / "plan.json").exists())
        self.assertEqual(prun.load_plan(self.runs, plan["plan_id"])["plan_id"], plan["plan_id"])
        plan2 = prun.make_plan(FakeClient(), RunLog(self.runs, "p2"), "1000", skip_analysis=True)
        self.assertEqual(len(plan2["steps"]), 6)

    def test_plan_refuses_model_without_pushover_cases(self):
        c = FakeClient({"/db/POLC": {"POLC": {}}})
        with self.assertRaises(prun.PushoverNotReady):
            prun.make_plan(c, RunLog(self.runs, "p"), "1000")

    def test_execute_blocked_without_verification_before_any_call(self):
        c = FakeClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "1000")
        c.registry.get(*scr.KEY_CURVE).status = "candidate"   # 검증 전 상태를 흉내
        c.calls.clear()
        screen = FakeScreen()
        with self.assertRaises(EndpointBlocked):
            prun.execute(c, RunLog(self.runs, "x"), plan, verifying=False, screen=screen)
        self.assertEqual(c.calls, [])
        self.assertEqual(screen.calls, [])

    def test_execute_order_api_and_gui(self):
        c = FakeClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "2400")
        seq = []
        c.calls = seq
        screen = FakeScreen(seq)
        out = prun.execute(c, RunLog(self.runs, "x"), plan, verifying=True, screen=screen)
        actions = [x for x in seq if x[0] == "GUI" or (x[0] == "POST" and x[1] == "/doc/ANAL")]
        names = [(a[1], (a[2] or {}).get("Argument", {}).get("TYPE")) if a[0] == "POST" else a[1] for a in actions]
        self.assertEqual(names, [
            "start_abort_key",
            ("/doc/ANAL", None),
            "activate_midas", "initialize_hinges",
            ("/doc/ANAL", "Pushover"),
            "activate_midas", "open_curve", "set_strength_degrading", "clear_additional_steps",
            "set_importance_factor", "draw", "close_curve",
            "update_hinges",
            ("/doc/ANAL", "Pushover"),
            "activate_midas", "open_curve", "set_importance_factor", "draw",
            "stop_abort_key",
        ])
        factors = [a[2][0] for a in actions if a[0] == "GUI" and a[1] == "set_importance_factor"]
        self.assertEqual(factors, ["1.0", "1.5"])
        self.assertEqual(out["importance_factor"], "1.5")
        res = out["steps"][2]["results"][0]
        self.assertEqual((res["rows"], res["last_step"], res["last_Dx"]), (2, 2, 2.5))

    def test_execute_stops_when_model_changed(self):
        c = FakeClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "1000")
        c.data["/db/POLC"] = {"POLC": {}}
        with self.assertRaises(prun.PlanError):
            prun.execute(c, RunLog(self.runs, "x"), plan, verifying=True, screen=FakeScreen())

    def test_registry_entries(self):
        reg = Registry.load(ROOT / "config" / "endpoints.json")
        self.assertEqual(reg.get("POST", "/doc/ANAL:PUSHOVER").kind, "analysis")
        for key in (scr.KEY_HINGE, scr.KEY_CURVE):
            ep = reg.get(*key)
            self.assertEqual((ep.kind, ep.status), ("write", "verified"))   # run 20261209-151418
        self.assertEqual(reg.get("GET", "/db/POLC").kind, "read")

    def test_images_exist(self):
        names = ["Seismic_Perform_tab.png", "Linear_Eval.png", "Eval_Pushover_item.png", "Seismic_Pushover_Curve.png", "Pushover_1.png", "Pushover_2.png", "2nd_Eval_1.png", "2nd_Eval_2.png", "2nd_Eval_3.png",
                 "initialize_pushover_hinge.png", "Update_pushover_hinge.png", "OK.png", "Pushover_curve.png",
                 "Pushover_curve_C.png", "error_performance_point.png", "Strength_Degrading.png",
                 "Bilinear_Hysteretic.png", "Additional_Pushover_Step_for_Story_Drift.png", "Additional_Step_Data.png",
                 "Additional_Step_Data_1.png", "Delete.png", "Define_Design_Spectrum.png", "Ie.png", "Draw.png"]
        missing = [n for n in names if not (scr.IMAGE_DIR / n).exists()]
        self.assertEqual(missing, [])


EVAL_CP = ["KISTEC2019, CP, RC_M_Frame, 1, S4, 1, with 90 Hooks, 0.6, KISTEC2019, AUTO, 0, YES",
           "AUTO, 0.8h, AUTO, AUTO, M/P, M/P, P, P, YES"]


class PerformanceLevelTests(unittest.TestCase):
    """성능수준(IO/LS/CP): MGT 내보내기로 읽고, 다르면 해석 전에 Command Shell 로 입력 (실제 MGT 블록 실측 2026-12-09)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name)
        self.model = {"UNIT": ["KN, MM, KJ, C"], prun.EVAL_BLOCK: list(EVAL_CP), "NODE": ["1, 0, 0, 0"]}
        self.shell_texts = []
        self._orig = (prun._export, prun._shell)
        prun._export = lambda client, log, name: {k: list(v) for k, v in self.model.items()}

        def shell(text, shot_dir):
            self.shell_texts.append(text)
            if self.apply_shell:
                self.model[prun.EVAL_BLOCK] = prun.performance_lines(self.model[prun.EVAL_BLOCK], "LS")
            return {"ok": True}
        prun._shell = shell
        self.apply_shell = True

    def tearDown(self):
        prun._export, prun._shell = self._orig
        self.tmp.cleanup()

    def test_normalize(self):
        for v, code in (("LS", "LS"), ("인명안전(LS)", "LS"), ("인명보호(LS)", "LS"), ("거주가능", "IO"), ("cp", "CP")):
            self.assertEqual(prun.normalize_performance(v), code, v)
        self.assertIsNone(prun.normalize_performance(""))
        with self.assertRaises(prun.PlanError):
            prun.normalize_performance("XX")

    def test_lines_change_only_level(self):
        out = prun.performance_lines(EVAL_CP, "LS")
        self.assertTrue(out[0].startswith("KISTEC2019, LS, RC_M_Frame, 1, S4"))
        self.assertEqual(out[1], EVAL_CP[1])

    def test_plan_same_level_no_step(self):
        plan = prun.make_plan(FakeClient(), RunLog(self.runs, "p"), "1000", performance="CP")
        self.assertFalse(plan["performance"]["change"])
        self.assertEqual(plan["existing_differs"], [])
        self.assertEqual(len(plan["steps"]), 7)

    def test_plan_and_execute_writes_level_before_analysis(self):
        c = FakeClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "2400", performance="인명안전(LS)")
        self.assertTrue(plan["performance"]["change"])
        self.assertIn("붕괴방지(CP) → 인명안전(LS)", plan["steps"][0]["step"])
        self.assertEqual(plan["existing_differs"][0]["diffs"]["성능수준"], {"현재": "붕괴방지(CP)", "변경": "인명안전(LS)"})
        seq = []
        c.calls = seq
        out = prun.execute(c, RunLog(self.runs, "x"), plan, screen=FakeScreen(seq))
        self.assertEqual(out["steps"][0]["step"], "성능수준 입력")
        self.assertEqual(out["steps"][1]["step"], "구조해석")
        self.assertEqual(out["performance"], "인명안전(LS)")
        self.assertIn("*SEISMIC-EVALUATION-METHOD\r\nKISTEC2019, LS, RC_M_Frame", self.shell_texts[0])
        self.assertIn("*UNIT\r\n", self.shell_texts[0])
        self.assertEqual(out["warnings"], [])

    def test_execute_stops_if_level_not_applied(self):
        self.apply_shell = False
        c = FakeClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "1000", performance="LS")
        seq = []
        c.calls = seq
        with self.assertRaises(prun.PlanError):
            prun.execute(c, RunLog(self.runs, "x"), plan, screen=FakeScreen(seq))
        self.assertFalse(any(x[0] == "POST" and x[1] == "/doc/ANAL" for x in seq))   # 해석 안 함

    def test_gui_args(self):
        from lcs import gui
        self.assertEqual(gui.pushover_args("1400", "거주가능(IO)")[:6],
                         ["pushover", "run", "--period", "1400", "--performance", "IO"])
        with self.assertRaises(ValueError):
            gui.pushover_args("1400", "")
        msg = gui.result_message({"step": "pushover run", "status": "ok", "run_dir": "r",
                                  "data": {"recur_period": "2400", "importance_factor": "1.5",
                                           "performance": "인명안전(LS)", "total_sec": 60}})
        self.assertIn("Ie 1.5 · 성능수준 인명안전(LS)", msg)


class DirClient(FakeClient):
    """STLD(Ex_PO·Ey_PO 실측) + PUT /db/POLC 를 반영하는 가짜 MIDAS."""

    def __init__(self, apply_put=True):
        super().__init__({"/db/STLD": {"STLD": {"1": {"NAME": "DL"}, "2": {"NAME": "LL"},
                                                "3": {"NAME": "Ex_PO"}, "4": {"NAME": "Ey_PO"}}}})
        self.apply_put = apply_put

    def request(self, method, path, body=None, timeout=None, approved=False, verifying=False):
        out = super().request(method, path, body, timeout, approved, verifying)
        if method == "PUT" and path == "/db/POLC" and self.apply_put:
            self.data["/db/POLC"] = {"POLC": json.loads(json.dumps(body["Assign"]))}
        return out


class DirectionTests(unittest.TestCase):
    """하중 방향 X(+)/X(-)/Y(+)/Y(-): 하중케이스 1개를 PUT 으로 바꾼 뒤 해석 (음방향 = 패턴 +1, 최대변위 음수, 협의 2026-12-09)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_conversion(self):
        rec = _fixture("POLC")["POLC"]["1"]
        a = prun.load_case_for_direction(rec, "Y-", ["Ex_PO", "Ey_PO"])
        self.assertEqual((a["LCNAME"], a["MASTERDIRECTION"], a["MASTERMAXDISP"]), ("PO_Y(-)", "DY", -100))
        self.assertEqual(a["LOADPATTERN"], [{"LCNAME": "Ey_PO", "SF": 1}])
        self.assertEqual(a["INCRE_STEP"], rec["INCRE_STEP"])
        b = prun.load_case_for_direction(a, "X+", ["Ex_PO", "Ey_PO"])
        self.assertEqual((b["LCNAME"], b["MASTERDIRECTION"], b["MASTERMAXDISP"], b["LOADPATTERN"][0]["LCNAME"]),
                         ("PO_X(+)", "DX", 100, "Ex_PO"))
        with self.assertRaises(prun.PushoverNotReady):
            prun.load_case_for_direction(rec, "Y+", ["Ex_PO"])
        self.assertEqual(prun.normalize_direction("X(-)"), "X-")
        with self.assertRaises(prun.PlanError):
            prun.normalize_direction("Z+")

    def test_same_direction_no_step(self):
        plan = prun.make_plan(DirClient(), RunLog(self.runs, "p"), "1000", direction="X+")
        self.assertFalse(plan["load_case_change"]["change"])
        self.assertEqual(len(plan["steps"]), 7)

    def test_execute_puts_load_case_first_and_reads_new_name(self):
        c = DirClient()
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "1000", direction="Y-")
        self.assertIn("PO_Y(-)", plan["steps"][0]["step"])
        self.assertEqual(plan["existing_differs"][0]["target"], "푸시오버 하중케이스")
        with self.assertRaises(EndpointBlocked):     # PUT /db/POLC 는 아직 candidate
            prun.execute(c, RunLog(self.runs, "y"), plan, screen=FakeScreen())
        seq = []
        c.calls = seq
        out = prun.execute(c, RunLog(self.runs, "x"), plan, verifying=True, screen=FakeScreen(seq))
        posts = [x for x in seq if x[0] in ("PUT", "POST") and x[1] in ("/db/POLC", "/doc/ANAL")]
        self.assertEqual(posts[0][0:2], ("PUT", "/db/POLC"))
        self.assertEqual(out["steps"][0]["step"], "하중 방향 변경")
        self.assertEqual(out["direction"], "Y(-)")
        self.assertEqual(out["load_cases"], ["PO_Y(-)"])
        texts = [x for x in seq if x[1] == "/post/TEXT"]
        self.assertTrue(texts and all("PO_Y(-)" in json.dumps(x[2], ensure_ascii=False) for x in texts))

    def test_execute_stops_if_put_not_applied(self):
        c = DirClient(apply_put=False)
        plan = prun.make_plan(c, RunLog(self.runs, "p"), "1000", direction="X-")
        seq = []
        c.calls = seq
        with self.assertRaises(prun.PlanError):
            prun.execute(c, RunLog(self.runs, "x"), plan, verifying=True, screen=FakeScreen(seq))
        self.assertFalse(any(x[0] == "POST" and x[1] == "/doc/ANAL" for x in seq))

    def test_gui_args_direction(self):
        from lcs import gui
        self.assertEqual(gui.pushover_args("2400", "붕괴방지(CP)", "Y(-)"),
                         ["pushover", "run", "--period", "2400", "--performance", "CP", "--direction", "Y-",
                          "--interactive", "--verify-endpoints"])


class ScreenLogicTests(unittest.TestCase):
    """PushoverScreen 을 가짜 pyautogui 로 돌려 분기(이미 2nd Eval, 성능점 실패)를 확인."""

    class P:
        def __init__(self, x, y):
            self.x, self.y = x, y

    def _screen(self, visible: set):
        test = self

        class PG:
            clicks, keys = [], []

            def locateCenterOnScreen(self, path, **k):
                return test.P(10, 10) if Path(path).name in visible else None

            def locateOnScreen(self, path, **k):
                class B:
                    left, top, width, height = 0, 0, 10, 10
                return B() if Path(path).name in visible else None

            def moveTo(self, *a, **k):
                pass

            def click(self):
                PG.clicks.append(1)

            def press(self, key, presses=1, interval=0):
                PG.keys.append((key, presses))

            def screenshot(self, p):
                pass

        t = [0.0]

        def clock():
            t[0] += 1.0
            return t[0]

        tmp = tempfile.mkdtemp()
        class GW:
            closed = []

            def getWindowsWithTitle(self, title):
                class W:
                    def __init__(self, n):
                        self.title, self.n = title, n

                    def close(self):
                        GW.closed.append(self.n)
                return [] if GW.closed else [W(1), W(2)]

        return scr.PushoverScreen(Path(tmp), pyautogui=PG(), gw=GW(), sleep=lambda s: None, clock=clock), PG

    def test_second_eval_already_selected_no_dropdown(self):
        s, PG = self._screen({"2nd_Eval_3.png"})
        s.select_second_eval()
        self.assertEqual(PG.keys, [])
        self.assertIn("평가 단계 이미 Pushover", s.steps)

    def test_linear_eval_switches_by_clicking_pushover_item(self):
        s, PG = self._screen({"Linear_Eval.png", "Eval_Pushover_item.png", "Seismic_Pushover_Curve.png", "initialize_pushover_hinge.png"})
        s.wait_any = (lambda orig: (lambda names, timeout, confidence=0.8:
                       None if timeout == 1.0 else orig(names, timeout, confidence)))(s.wait_any)
        s.select_second_eval()
        self.assertEqual(PG.keys, [])
        self.assertIn("평가 단계 목록의 Pushover 클릭", s.steps)

    def test_performance_point_failure_stops(self):
        s, _ = self._screen({"error_performance_point.png", "initialize_pushover_hinge.png", "Seismic_Pushover_Curve.png"})
        with self.assertRaises(scr.PerformancePointNotFound):
            s.open_curve(timeout=1)
        self.assertIn("자동으로 뜬 일반 Pushover Curve 창 2개 닫음", s.steps)

    def test_open_curve_uses_seismic_perform_button(self):
        s, _ = self._screen({"initialize_pushover_hinge.png", "Seismic_Pushover_Curve.png", "Define_Design_Spectrum.png"})
        s.open_curve(timeout=1)
        self.assertIn("Seismic Perform. Pushover Curve 클릭", s.steps)
        self.assertEqual(s.steps[-1], "성능평가 Pushover Curve 창 확인")


if __name__ == "__main__":
    unittest.main()
