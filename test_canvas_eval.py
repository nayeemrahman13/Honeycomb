"""Tests for the offline canvas evaluation harness (canvas_eval.py)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import socket
import subprocess
import sys  # noqa: F401  (kept explicit for clarity)
import sys as _sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import canvas_eval  # noqa: E402

CASES_DIR = ROOT / "fixtures" / "canvas" / "eval"
REPLAY_DIR = ROOT / "tests" / "canvas" / "replay"
INVALID_DIR = REPLAY_DIR / "invalid_fixtures"

VALID_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="44" viewBox="0 0 160 44" '
    'role="img" aria-labelledby="title desc">'
    '<title id="title">Stub answer</title><desc id="desc">Stub compiled answer variant.</desc>'
    '<rect x="2" y="2" width="156" height="40" rx="6" fill="#ffffff" stroke="#cbd5e1"/>'
    '<text x="12" y="27" font-size="13" font-family="sans-serif" fill="#1e293b">Stub answer</text>'
    "</svg>"
)


def run_cli(args, timeout=90):
    cmd = [_sys.executable, str(ROOT / "canvas_eval.py")] + list(args)
    return subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)


def run_inprocess(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = canvas_eval.main(args)
    return code, buf.getvalue()


def normalize_report(report):
    r = copy.deepcopy(report)
    r["harness"].pop("offline_guard_attempts", None)
    for suite in ("baseline", "fixture_reference"):
        if r.get(suite):
            for case in r[suite]["cases"].values():
                case.pop("timings", None)
    for case in r["candidate"]["cases"].values():
        case.pop("timings", None)
        if case.get("prefixes"):
            for prefix in case["prefixes"]:
                prefix.pop("at_ms", None)
    if r.get("comparison"):
        r["comparison"].pop("timings", None)
    return r


def write_temp_case(tmpdir, base_case_id, mutate):
    base = json.loads((CASES_DIR / f"{base_case_id}.json").read_text())
    mutate(base)
    path = Path(tmpdir) / f"{base['id']}.json"
    path.write_text(json.dumps(base, indent=2))
    return path


def write_stub_modules(root, planner_body, render_body=None, contract_body=None):
    root = Path(root)
    (root / "canvas_contract.py").write_text(
        contract_body
        or "def validate_plan(plan, source_ids=None, verified_crop=False):\n"
           "    return {'ok': True, 'errors': [], 'plan': plan}\n"
    )
    (root / "canvas_planner.py").write_text(planner_body)
    (root / "canvas_render.py").write_text(
        render_body
        or "def compile_variants(plan, scene_id, source_ids=None):\n"
           "    return [{'layout': 'answer', 'width': 160, 'height': 44, 'svg': %r}]\n" % VALID_SVG
    )


class OfflineGuardTests(unittest.TestCase):
    def test_guard_blocks_socket_and_subprocess(self):
        with canvas_eval.offline_guard():
            with self.assertRaises(canvas_eval.OfflineViolation):
                socket.socket()
            with self.assertRaises(canvas_eval.OfflineViolation):
                subprocess.run(["true"], check=False)
            with self.assertRaises(canvas_eval.OfflineViolation):
                os.system("true")
        # Guard restores the original functions on exit.
        s = socket.socket()
        s.close()

    def test_inprocess_run_attempts_no_network_or_capture(self):
        with tempfile.TemporaryDirectory() as empty_root:
            args = [
                "--offline", "--compare", "--cases", str(CASES_DIR),
                "--case", "cache-race", "--repetitions", "2", "--json",
                "--root", empty_root,
            ]
            code, out = run_inprocess(args)
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertEqual(report["harness"]["offline_guard_attempts"], 0)
            self.assertTrue(report["harness"]["network_blocked"])
            self.assertFalse(report["harness"]["capture_used"])
            self.assertTrue(report["harness"]["offline"])
            self.assertIsNone(report["harness"]["model"])
            self.assertEqual(report["errors"], [])


class FixtureCoverageTests(unittest.TestCase):
    def test_cases_load_without_errors(self):
        cases, errors = canvas_eval.load_cases(CASES_DIR)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(cases), 18)

    def test_plan_cases_and_variants_present(self):
        cases, errors = canvas_eval.load_cases(CASES_DIR)
        self.assertEqual(errors, [])
        by_id = {c["id"]: c for c in cases}
        required = {
            "cache-race", "cache-which-line", "cache-where-deletion",
            "flash-attention", "causal-mask", "heat-pump",
            "unreadable-crop-auto", "unreadable-crop-ask",
            "ambiguous-duplicates", "dense-text-fullscreen",
        }
        self.assertTrue(required.issubset(by_id), required - set(by_id))
        variants = [c for c in cases if c.get("variant_of")]
        self.assertTrue(any(c.get("variant_kind") in ("renamed", "mixed") for c in variants))
        self.assertTrue(any(c.get("variant_kind") == "shuffled" for c in variants))
        # Renamed cache variant really renames symbols and shuffles block order.
        renamed = by_id["cache-race-renamed"]
        self.assertNotIn("_store", " ".join(b["text"] for b in renamed["source_blocks"]))
        ids = [b["id"] for b in renamed["source_blocks"]]
        self.assertNotEqual(ids, sorted(ids))
        # Every case documents failure modes and forbids at least one.
        for case in cases:
            self.assertTrue(case["failure_modes"])
            self.assertTrue(case["expect"]["forbidden_failures"])
        # Reference streams emit exactly one final revision, or a recovery/timeout event.
        for case in cases:
            events = case["streams"]["candidate_reference"]["events"]
            finals = [e for e in events if e["type"] == "scene_update" and e["final"]]
            if finals:
                if case["id"] == "stream-duplicate-revisions":
                    self.assertGreaterEqual(len(finals), 1, case["id"])
                else:
                    self.assertEqual(len(finals), 1, case["id"])
                self.assertEqual(canvas_eval._plan_shape_issues(finals[0]["plan"]), [], case["id"])
            else:
                self.assertTrue(any(e["type"] in ("recovery", "timeout", "error") for e in events), case["id"])


class HarnessRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.empty_root = cls.tmp.name
        proc = run_cli([
            "--offline", "--compare", "--cases", str(CASES_DIR),
            "--repetitions", "3", "--json", "--root", cls.empty_root,
        ])
        cls.proc = proc
        cls.report = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_exit_zero_and_json_schema(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIsNotNone(self.report)
        r = self.report
        self.assertEqual(r["schema"], canvas_eval.SCHEMA_REPORT)
        self.assertEqual(r["exit_code"], 0)
        h = r["harness"]
        for key in ("version", "mode", "offline", "network_blocked", "capture_used",
                    "model", "revision", "platform", "machine", "python",
                    "repetitions", "warmups", "target_repetitions"):
            self.assertIn(key, h)
        self.assertEqual(h["mode"], "offline_replay")
        self.assertEqual(h["repetitions"], 3)
        for key in ("contract", "planner", "render", "layout", "runtime", "dock", "server_canvas", "pipeline"):
            self.assertIn(key, r["capabilities"])
        self.assertGreater(len(r["cases"]), 0)
        for suite in ("fixture_reference", "baseline", "candidate"):
            self.assertIn(suite, r)
            self.assertIn("summary", r[suite])
            self.assertIn("cases", r[suite])
        self.assertIn("comparison", r)
        self.assertIn("per_case", r["comparison"])
        self.assertIn("timings", r["comparison"])
        self.assertEqual(r["errors"], [])
        for cid, case in r["fixture_reference"]["cases"].items():
            self.assertEqual(case["status"], "passed", (cid, case["failures"]))
            self.assertIn("observation", case)
            self.assertIn("failure_flags", case)
            timings = case["timings"]
            self.assertIn("stages_ms", timings)
            self.assertIn("outcomes", timings)
            self.assertEqual(set(timings["outcomes"]), {"completed", "failed", "timeout"})
            for stage in canvas_eval.STAGES:
                entry = timings["stages_ms"][stage]
                for key in ("samples", "median", "p95", "source"):
                    self.assertIn(key, entry)
            obs = case["observation"]
            self.assertIn("events_raw", obs)
            self.assertIn("visible_text", obs)
        # Baseline fails the canvas expectations on the same inputs.
        self.assertGreater(r["baseline"]["summary"]["failed"], 0)
        self.assertEqual(r["baseline"]["summary"]["passed"], 0)

    def test_candidate_off_reported_without_crashing(self):
        r = self.report
        cand = r["candidate"]
        self.assertEqual(cand["status"], "off")
        self.assertEqual(cand["summary"]["unavailable"], len(r["cases"]))
        self.assertEqual(cand["summary"]["passed"], 0)
        self.assertIn("canvas_contract.py", cand["missing_capabilities"])
        self.assertIn("canvas_planner.py", cand["missing_capabilities"])
        self.assertEqual(r["capabilities"]["contract"]["status"], "missing")
        self.assertEqual(r["capabilities"]["pipeline"]["status"], "off")
        for case in cand["cases"].values():
            self.assertEqual(case["status"], "unavailable")
            self.assertIsNone(case["observation"])
            self.assertIsNone(case["timings"])
        self.assertTrue(any("candidate pipeline off" in w for w in r["warnings"]))

    def test_timings_have_client_stage_sources(self):
        ref_case = self.report["fixture_reference"]["cases"]["cache-race"]
        stages = ref_case["timings"]["stages_ms"]
        self.assertEqual(stages["acknowledgement"]["source"], canvas_eval.STAGE_SOURCE_REPLAY)
        self.assertEqual(stages["first_useful_sentence"]["source"], canvas_eval.STAGE_SOURCE_REPLAY)
        self.assertEqual(stages["first_working_control"]["source"], canvas_eval.STAGE_SOURCE_REPLAY)
        self.assertEqual(stages["final_stable_placement"]["source"], canvas_eval.STAGE_SOURCE_REPLAY)
        self.assertEqual(stages["svg_compilation"]["source"], canvas_eval.STAGE_SOURCE_SVG_REPLAY)
        self.assertEqual(stages["layout"]["source"], canvas_eval.STAGE_SOURCE_LAYOUT_REPLAY)
        for stage in ("acknowledgement", "first_useful_sentence", "first_working_control",
                      "final_stable_placement", "svg_compilation", "layout"):
            self.assertEqual(stages[stage]["samples"], 3, stage)
            self.assertIsNotNone(stages[stage]["median"])
            self.assertGreaterEqual(stages[stage]["p95"], stages[stage]["median"])

    def test_determinism_across_runs(self):
        proc2 = run_cli([
            "--offline", "--compare", "--cases", str(CASES_DIR),
            "--repetitions", "3", "--json", "--root", self.empty_root,
        ])
        self.assertEqual(proc2.returncode, 0)
        report2 = json.loads(proc2.stdout)
        self.assertEqual(normalize_report(self.report), normalize_report(report2))

    def test_case_filter(self):
        proc = run_cli([
            "--offline", "--compare", "--cases", str(CASES_DIR),
            "--case", "cache-race", "--case", "cache-which-line",
            "--repetitions", "2", "--json", "--root", self.empty_root,
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual([c["id"] for c in r["cases"]], ["cache-race", "cache-which-line"])
        self.assertEqual(set(r["fixture_reference"]["cases"]), {"cache-race", "cache-which-line"})
        self.assertEqual(set(r["comparison"]["per_case"]), {"cache-race", "cache-which-line"})

    def test_compare_omitted_runs_candidate_and_reference_only(self):
        proc = run_cli([
            "--offline", "--cases", str(CASES_DIR), "--case", "cache-race",
            "--repetitions", "1", "--json", "--root", self.empty_root,
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertIsNone(r["baseline"])
        self.assertIsNone(r["comparison"])
        self.assertEqual(r["fixture_reference"]["summary"]["passed"], 1)


class DefaultRepetitionTests(unittest.TestCase):
    def test_default_repetitions_meet_target(self):
        with tempfile.TemporaryDirectory() as empty_root:
            proc = run_cli([
                "--offline", "--compare", "--cases", str(CASES_DIR),
                "--case", "cache-race", "--json", "--root", empty_root,
            ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertGreaterEqual(r["harness"]["repetitions"], 100)
        ref = r["fixture_reference"]["cases"]["cache-race"]
        for stage in canvas_eval.STAGES:
            entry = ref["timings"]["stages_ms"][stage]
            self.assertGreaterEqual(entry["samples"], 100, stage)
            self.assertIsNotNone(entry["median"])
            self.assertIsNotNone(entry["p95"])
        base = r["baseline"]["cases"]["cache-race"]
        for stage in ("acknowledgement", "first_useful_sentence", "final_stable_placement",
                      "svg_compilation", "layout"):
            self.assertGreaterEqual(base["timings"]["stages_ms"][stage]["samples"], 100, stage)
        self.assertEqual(ref["timings"]["outcomes"], {"completed": 120, "failed": 0, "timeout": 0})


class ExitCodeTests(unittest.TestCase):
    def test_missing_offline_flag(self):
        proc = run_cli(["--compare", "--cases", str(CASES_DIR)])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("offline", proc.stderr.lower())

    def test_unknown_case(self):
        proc = run_cli(["--offline", "--cases", str(CASES_DIR), "--case", "nope", "--json"])
        self.assertEqual(proc.returncode, 2)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["exit_code"], 2)
        self.assertTrue(any("nope" in e for e in payload["errors"]))

    def test_missing_cases_dir(self):
        proc = run_cli(["--offline", "--cases", "/nonexistent/cases/dir", "--json"])
        self.assertEqual(proc.returncode, 2)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["exit_code"], 2)

    def test_invalid_fixture_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(INVALID_DIR / "bad_schema.json", Path(tmp) / "bad_schema.json")
            proc = run_cli(["--offline", "--cases", tmp, "--json"])
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["exit_code"], 2)
            self.assertTrue(any("schema" in e for e in payload["errors"]))

    def test_all_invalid_fixtures_rejected(self):
        files = sorted(INVALID_DIR.glob("*.json"))
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            with self.subTest(path=path.name), tempfile.TemporaryDirectory() as tmp:
                shutil.copy(path, Path(tmp) / path.name)
                _, errors = canvas_eval.load_cases(tmp)
                self.assertTrue(errors, f"{path.name} should be rejected")


class ReplayScriptTests(unittest.TestCase):
    def test_split_and_malformed_chunks_are_valid_fixture_data(self):
        split = json.loads((REPLAY_DIR / "split_json_chunks.json").read_text())
        joined = "".join(split["model_chunks"])
        self.assertEqual(json.loads(joined), split["reassembled_plan"])
        trunc = json.loads((REPLAY_DIR / "malformed_truncated.json").read_text())
        with self.assertRaises(json.JSONDecodeError):
            json.loads(trunc["raw_text"])
        bad = json.loads((REPLAY_DIR / "malformed_unknown_op.json").read_text())
        self.assertTrue(canvas_eval._plan_shape_issues(bad["plan"]))
        with tempfile.TemporaryDirectory() as tmp:
            write_temp_case(tmp, "cache-where-deletion", lambda c: c.__setitem__(
                "model_chunks", split["model_chunks"]))
            cases, errors = canvas_eval.load_cases(tmp)
            self.assertEqual(errors, [])
            self.assertEqual(len(cases), 1)
        with tempfile.TemporaryDirectory() as tmp:
            write_temp_case(tmp, "cache-where-deletion", lambda c: c.__setitem__(
                "model_chunks", [trunc["raw_text"]]))
            cases, errors = canvas_eval.load_cases(tmp)
            self.assertEqual(errors, [])

    def test_duplicate_events_script_ignored(self):
        script = json.loads((REPLAY_DIR / "duplicate_events_script.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(c):
                c["streams"]["candidate_reference"] = {"events": script["events"]}
            write_temp_case(tmp, "stream-duplicate-revisions", mutate)
            proc = run_cli(["--offline", "--cases", tmp, "--repetitions", "2", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        case = r["fixture_reference"]["cases"]["stream-duplicate-revisions"]
        self.assertEqual(case["status"], "passed", case["failures"])
        obs = case["observation"]
        self.assertEqual(obs["final_revisions"], 1)
        self.assertGreaterEqual(obs["ignored_events"], script["expected"]["ignored_events_min"])
        self.assertNotIn("duplicate_output", [f["id"] for f in case["failure_flags"]])

    def test_timeout_script_counts_timeout(self):
        script = json.loads((REPLAY_DIR / "timeout_script.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            def mutate(c):
                c["streams"]["candidate_reference"] = {"events": script["events"]}
            write_temp_case(tmp, "stream-timeout", mutate)
            proc = run_cli(["--offline", "--cases", tmp, "--repetitions", "2", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        case = r["fixture_reference"]["cases"]["stream-timeout"]
        self.assertEqual(case["status"], "passed", case["failures"])
        self.assertEqual(case["observation"]["outcome"], script["expected"]["outcome"])
        self.assertEqual(case["observation"]["mode"], script["expected"]["mode"])
        self.assertEqual(case["timings"]["outcomes"]["timeout"], 2)


class CandidatePipelineTests(unittest.TestCase):
    def test_stub_candidate_pipeline_runs_and_measures(self):
        with tempfile.TemporaryDirectory() as root:
            write_stub_modules(
                root,
                "PLAN = {'v': 1, 'mode': 'answer', 'answer': 'Timed out. Ask again.',\n"
                "        'anchor': '', 'basis': 'inference', 'parts': []}\n"
                "def stream_plan(client, context, on_prefix=None):\n"
                "    client.stream_json([], lambda chunk: None)\n"
                "    if on_prefix:\n"
                "        on_prefix(dict(PLAN, answer=''))\n"
                "        on_prefix(PLAN)\n"
                "    return dict(PLAN)\n",
            )
            proc = run_cli([
                "--offline", "--compare", "--cases", str(CASES_DIR),
                "--case", "stream-timeout", "--repetitions", "4", "--json", "--root", root,
            ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["capabilities"]["planner"]["entrypoint"], "stream_plan")
        self.assertEqual(r["capabilities"]["pipeline"]["status"], "ok")
        cand = r["candidate"]
        self.assertEqual(cand["status"], "ok")
        case = cand["cases"]["stream-timeout"]
        self.assertEqual(case["status"], "passed", case["failures"])
        timings = case["timings"]
        self.assertEqual(timings["source"], "offline_module_measured")
        stages = timings["stages_ms"]
        self.assertEqual(stages["svg_compilation"]["source"], canvas_eval.STAGE_SOURCE_MODULE)
        self.assertEqual(stages["svg_compilation"]["samples"], 4)
        self.assertEqual(stages["first_useful_sentence"]["samples"], 4)
        self.assertEqual(stages["layout"]["source"], "unavailable")
        self.assertEqual(stages["layout"]["samples"], 0)
        self.assertEqual(timings["outcomes"]["completed"], 4)
        self.assertEqual(r["comparison"]["per_case"]["stream-timeout"]["candidate_status"], "passed")

    def test_stub_candidate_exception_is_reported_not_crashed(self):
        with tempfile.TemporaryDirectory() as root:
            write_stub_modules(
                root,
                "def stream_plan(client, context, on_prefix=None):\n"
                "    raise RuntimeError('stub planner exploded')\n",
            )
            proc = run_cli([
                "--offline", "--compare", "--cases", str(CASES_DIR),
                "--case", "stream-timeout", "--repetitions", "2", "--json", "--root", root,
            ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["candidate"]["status"], "failed")
        case = r["candidate"]["cases"]["stream-timeout"]
        self.assertEqual(case["status"], "failed")
        self.assertEqual(case["observation"]["outcome"], "failed")
        self.assertTrue(any("stub planner exploded" in e["error"] for e in case["observation"]["exceptions"]))
        self.assertIn("crash", [f["id"] for f in case["failure_flags"]])

    def test_candidate_module_import_error_reported_as_off(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "canvas_contract.py").write_text("def validate_plan(plan):\n    return {'ok': True, 'errors': []}\n")
            (Path(root) / "canvas_planner.py").write_text("raise RuntimeError('broken import')\n")
            proc = run_cli([
                "--offline", "--compare", "--cases", str(CASES_DIR),
                "--case", "stream-timeout", "--repetitions", "1", "--json", "--root", root,
            ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(r["capabilities"]["planner"]["status"], "error")
        self.assertIn("broken import", r["capabilities"]["planner"]["error"])
        self.assertEqual(r["candidate"]["status"], "off")
        self.assertEqual(r["candidate"]["cases"]["stream-timeout"]["status"], "unavailable")

    def test_repo_root_detection_is_safe_when_modules_present(self):
        # Parallel workers may or may not have landed modules; either way the run exits 0
        # and reports capabilities explicitly.
        proc = run_cli([
            "--offline", "--compare", "--cases", str(CASES_DIR),
            "--case", "cache-race", "--repetitions", "1", "--json",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(r["errors"], [])
        self.assertIn(r["candidate"]["status"], ("off", "ok", "partial", "failed"))
        self.assertIn("pipeline", r["capabilities"])


if __name__ == "__main__":
    unittest.main()
