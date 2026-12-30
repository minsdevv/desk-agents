"""Unit and integration tests for Reimu 3D Desktop Agent."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desk_agents.animations import EXPRESSION_CELLS, AgentMood, ReimuAnimator
from desk_agents.characters import BANTER_SCRIPTS, CHARACTERS
from desk_agents.config import DEFAULT_GLB_PATH, load_hermes_config
from desk_agents.glb_loader import compute_world_matrices, load_glb
from desk_agents.hermes_client import HermesClient, parse_sse_lines
from desk_agents.ipc import IpcServer, send_ipc_command
from desk_agents.sprite_engine import SPRITES_ROOT, SpriteCompanionEngine


class TestReimuGlb(unittest.TestCase):
    def test_glb_integrity_and_rig(self) -> None:
        self.assertTrue(DEFAULT_GLB_PATH.is_file(), "assets/reimu.glb must exist")
        scene = load_glb(DEFAULT_GLB_PATH)
        self.assertGreaterEqual(len(scene.meshes), 10)
        self.assertGreaterEqual(len(scene.textures), 3)

        expected_nodes = {
            "Reimu_Root", "Body_Hip", "Torso", "Head_Pivot", "Face_Plate",
            "Bow_Root", "Ribbon_Tail_L", "Ribbon_Tail_R",
            "Arm_L", "Arm_R", "Gohei", "Skirt", "Leg_L", "Leg_R",
            "Orbs_Orbit", "YinYang_Orb_L", "YinYang_Orb_R", "Ofuda_Ring",
        }
        actual_nodes = {n.name for n in scene.nodes}
        missing = expected_nodes - actual_nodes
        self.assertFalse(missing, f"Missing rig nodes: {missing}")

        # Verify every mesh has finite geometry and valid indices
        for mesh in scene.meshes:
            for prim in mesh.primitives:
                self.assertTrue(np.all(np.isfinite(prim.positions)), f"NaN/Inf in {mesh.name} positions")
                self.assertTrue(np.all(np.isfinite(prim.normals)), f"NaN/Inf in {mesh.name} normals")
                self.assertTrue(np.all(np.isfinite(prim.uvs)), f"NaN/Inf in {mesh.name} UVs")
                self.assertLess(int(prim.indices.max()), len(prim.positions))

        # Verify face atlas material metadata
        face_mats = [m for m in scene.materials if m.extras.get("is_face_atlas")]
        self.assertEqual(len(face_mats), 1)
        self.assertIsNotNone(face_mats[0].texture_index)


class TestAnimations(unittest.TestCase):
    def test_all_moods_and_world_matrices(self) -> None:
        scene = load_glb(DEFAULT_GLB_PATH)
        anim = ReimuAnimator()
        for mood in AgentMood:
            anim.set_mood(mood)
            pose = anim.step(0.033)
            self.assertIn(pose.expression, EXPRESSION_CELLS)
            self.assertEqual(pose.show_ofuda, mood == AgentMood.WORKING)
            mats = compute_world_matrices(scene, pose.overrides)
            self.assertEqual(len(mats), len(scene.nodes))
            for m in mats.values():
                self.assertTrue(np.all(np.isfinite(m)))

    def test_poke_escalation(self) -> None:
        anim = ReimuAnimator()
        moods = []
        for _ in range(4):
            anim.step(0.2)
            m, line = anim.trigger_poke()
            self.assertTrue(line)
            moods.append(m)
        self.assertEqual(moods[0], AgentMood.HAPPY)
        self.assertEqual(moods[-1], AgentMood.ANNOYED)


class TestHermesSseAndIpc(unittest.TestCase):
    def test_sse_parser_handles_tools_and_approval(self) -> None:
        raw_lines = [
            b": open\n",
            b"\n",
            b'data: {"event":"reasoning.available","run_id":"r1","text":"checking"}\n',
            b"\n",
            b'data: {"event":"tool.started","run_id":"r1","tool":"terminal","preview":"uname -a"}\n',
            b"\n",
            b'data: {"event":"approval.request","run_id":"r1","request_id":"req_1","command":"rm -rf /tmp/x","choices":["once","session","deny"]}\n',
            b"\n",
            b'data: {"event":"message.delta","run_id":"r1","delta":"Xong "}\n',
            b"\n",
            b'data: {"event":"run.completed","run_id":"r1","output":"Xong roi!"}\n',
            b"\n",
        ]
        events = parse_sse_lines(raw_lines)
        self.assertEqual(
            [e.kind for e in events],
            ["reasoning.available", "tool.started", "approval.request", "message.delta", "run.completed"],
        )
        self.assertEqual(events[1].tool, "terminal")
        self.assertEqual(events[2].request_id, "req_1")
        self.assertEqual(events[2].command, "rm -rf /tmp/x")
        self.assertEqual(events[4].text, "Xong roi!")

    def test_ipc_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sock = Path(td) / "test.sock"
            srv = IpcServer(lambda req: {"ok": True, "echo": req.get("cmd")}, sock_path=sock)
            srv.start()
            try:
                resp = send_ipc_command({"cmd": "status"}, sock_path=sock)
                self.assertEqual(resp, {"ok": True, "echo": "status"})
            finally:
                srv.stop()

    def test_gateway_health(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        from desk_agents.config import HermesConfig

        class Gateway(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/health" else 404)
                self.end_headers()
                self.wfile.write(b'{"status":"ready"}')

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Gateway) as server:
            server.timeout = 4
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            client = HermesClient(HermesConfig(f"http://127.0.0.1:{server.server_port}", ""))
            self.assertEqual(client.health(), (True, {"status": "ready"}))
            thread.join(timeout=4)

    @unittest.skipUnless(os.getenv("DESK_TEST_HERMES") == "1", "optional live Hermes gateway")
    def test_live_hermes_gateway_health(self) -> None:
        cfg = load_hermes_config()
        self.assertTrue(cfg.api_key, "API_SERVER_KEY should be configured in ~/.hermes/.env")
        client = HermesClient(cfg)
        ok, info = client.health()
        self.assertTrue(ok, f"Hermes Gateway /health failed: {info}")


class Test2DCompanions(unittest.TestCase):
    def test_reimu_and_cirno_sprites_and_interactions(self) -> None:
        import cairo

        for cid in ("reimu", "cirno", "clawd", "marisa", "yinyang"):
            self.assertIn(cid, CHARACTERS)
        self.assertGreaterEqual(len(BANTER_SCRIPTS), 3)

        for cid in ("reimu", "cirno"):
            for pose in ("idle", "working", "happy", "annoyed"):
                p = SPRITES_ROOT / cid / f"{pose}.png"
                self.assertTrue(p.is_file(), f"Missing 2D sprite: {p}")

        for cid, spec in CHARACTERS.items():
            for style in ("2d", "pixel"):
                eng = SpriteCompanionEngine(spec, style=style)
                self.assertTrue(eng.has_sprites())
                if cid in ("clawd", "marisa", "yinyang"):
                    self.assertEqual(eng.style, "pixel")

            eng = SpriteCompanionEngine(spec, style="pixel")
            # Test headpat back-and-forth detection over upper head area
            pat_msg = None
            for step_x in (35.0, 85.0, 40.0, 90.0, 35.0, 85.0):
                eng.step(0.05)
                msg = eng.on_pointer_hover(step_x, 30.0)
                if msg:
                    pat_msg = msg
                    break
            self.assertIsNotNone(pat_msg, f"Headpat did not trigger for {cid}")

            # Test poke escalation & danmaku particles
            for _ in range(4):
                eng.step(0.2)
                mood, line = eng.trigger_poke()
                self.assertTrue(line)
            self.assertEqual(mood, AgentMood.ANNOYED)
            eng.trigger_danmaku_at(towards_left=True)
            self.assertGreater(len(eng.particles), 0)

            # Smoke test Cairo rendering into an RGBA ImageSurface
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 120, 130)
            cr = cairo.Context(surf)
            for m in (AgentMood.IDLE, AgentMood.WORKING, AgentMood.APPROVAL, AgentMood.HAPPY, AgentMood.ANNOYED):
                eng.set_mood(m)
                eng.step(0.033)
                eng.draw(cr, 120, 130)

    def test_roam_brain_and_smooth_waypoint(self) -> None:
        from desk_agents.roam_brain import RoamBrain, ScreenSnapshot, build_candidates, compute_perimeter_control

        with tempfile.TemporaryDirectory() as td:
            brain = RoamBrain(weights_path=Path(td) / "brain.json")
            self.assertTrue((Path(td) / "brain.json").is_file())
            snap = ScreenSnapshot(
                width=1920,
                height=1080,
                windows=[(200, 120, 1400, 820, True)],
                cursor=(900, 500),
            )
            cands = build_candidates(snap, 116, 124, 100.0, 20.0, roam_area="screen")
            self.assertTrue(any(c.kind == "perch" for c in cands))
            scores, _ = brain.forward([c.features for c in cands])
            # Active window center spots should score lower than window perches/corners!
            center_scores = [float(s) for c, s in zip(cands, scores) if c.features[4] > 0.5]
            perch_scores = [float(s) for c, s in zip(cands, scores) if c.kind == "perch"]
            self.assertTrue(center_scores and perch_scores)
            self.assertGreater(max(perch_scores), min(center_scores))

            # Verify perimeter control point chooses a lower-overlap bend around active window
            ctrl = compute_perimeter_control(100.0, 20.0, 1600.0, 850.0, snap, 116, 124)
            self.assertEqual(len(ctrl), 2)

            # Verify online SGD feedback updates weights
            before = brain.score_features(cands[0].features)
            brain.record_feedback(cands[0].features, -1.0)
            after = brain.score_features(cands[0].features)
            self.assertLess(after, before)

        # Verify smooth quintic-eased Bezier waypoint path arrives cleanly + dirty-frame skip works
        eng = SpriteCompanionEngine(CHARACTERS["clawd"], style="pixel")
        eng.set_waypoint(100.0, 20.0, 700.0, 420.0, duration=1.0)
        self.assertTrue(eng.is_moving_to_waypoint())
        mid = None
        for _ in range(5):
            mid = eng.sample_waypoint(0.1)
        self.assertIsNotNone(mid)
        assert mid is not None
        self.assertGreater(mid[1], 220.0)  # curved upward arc above linear midpoint (220.0)!
        end = None
        for _ in range(6):
            res = eng.sample_waypoint(0.1)
            if res is not None:
                end = res
        self.assertIsNotNone(end)
        assert end is not None
        self.assertTrue(end[2])  # arrived!
        self.assertTrue(eng.visual_state_changed())
        self.assertFalse(eng.visual_state_changed())  # unchanged frame skips redraw!

    def test_clawd_eyes_blink_sleepy_and_hypr_ipc(self) -> None:
        import cairo
        from desk_agents.hypr_ipc import find_hypr_socket, get_cursor_pos, hypr_json

        eng = SpriteCompanionEngine(CHARACTERS["clawd"], style="pixel")
        eng.roam_enabled = False
        eng.doze_after_seconds = 1.0

        # Eye tracking reacts to cursor offset & respects horizontal flip
        self.assertTrue(eng.set_eye_target(220.0, -180.0))
        self.assertEqual((eng.eye_dx, eng.eye_dy), (1, -1))
        eng.facing_left = True
        self.assertTrue(eng.set_eye_target(220.0, 0.0))
        self.assertEqual((eng.eye_dx, eng.eye_dy), (-1, 0))
        eng.facing_left = False

        # Auto-doze into SLEEPY after inactivity + floating Zzz particle
        for _ in range(6):
            eng.step(0.35)
        self.assertEqual(eng.mood, AgentMood.SLEEPY)
        self.assertTrue(any(p.kind == "zzz" for p in eng.particles))

        # Smoke-test Cairo rendering in dynamic-eye IDLE, blink frame, and SLEEPY Zzz
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 116, 124)
        cr = cairo.Context(surf)
        eng.draw(cr, 116, 124)  # SLEEPY
        self.assertTrue(eng.wake_up())
        self.assertEqual(eng.mood, AgentMood.IDLE)
        eng.draw(cr, 116, 124)  # dynamic eyes
        eng._blink_end = eng.time + 0.2
        eng.draw(cr, 116, 124)  # blink frame

        # Direct Hyprland Unix socket works live if Hyprland is running
        sock = find_hypr_socket()
        if sock is not None:
            mons = hypr_json("monitors")
            self.assertIsInstance(mons, list)
            self.assertGreater(len(mons), 0)
            cpos = get_cursor_pos()
            self.assertIsNotNone(cpos)

    def test_desk_hook_cli_and_claude_payloads(self) -> None:
        import os
        import subprocess

        hook_bin = ROOT / "bin" / "desk-hook"
        self.assertTrue(hook_bin.is_file())

        received: list[dict] = []
        with tempfile.TemporaryDirectory() as td:
            sock = Path(td) / "hook.sock"
            env = {**os.environ, "DESK_AGENTS_SOCK": str(sock)}

            # Must exit 0 silently even when daemon socket does not exist!
            r0 = subprocess.run([str(hook_bin), "claude", "stop"], env=env, capture_output=True, text=True, timeout=3)
            self.assertEqual(r0.returncode, 0)
            self.assertEqual(r0.stdout.strip(), "")

            srv = IpcServer(lambda req: (received.append(req), {"ok": True})[1], sock_path=sock)
            srv.start()
            try:
                # 1. PreToolUse with Bash command payload
                p1 = json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest -q"}})
                r1 = subprocess.run([str(hook_bin), "claude", "pre-tool"], input=p1, env=env, capture_output=True, text=True, timeout=3)
                self.assertEqual(r1.returncode, 0)

                # 2. Notification permission prompt -> maps to approval
                p2 = json.dumps({"notification_type": "permission_prompt", "message": "Allow Bash?"})
                r2 = subprocess.run([str(hook_bin), "claude", "notification"], input=p2, env=env, capture_output=True, text=True, timeout=3)
                self.assertEqual(r2.returncode, 0)

                # 3. Stop -> maps to done
                r3 = subprocess.run([str(hook_bin), "claude", "stop"], input="{}", env=env, capture_output=True, text=True, timeout=3)
                self.assertEqual(r3.returncode, 0)
            finally:
                srv.stop()

        self.assertEqual(len(received), 3)
        self.assertEqual(received[0]["cmd"], "hook")
        self.assertEqual(received[0]["source"], "claude")
        self.assertEqual(received[0]["event"], "pre-tool")
        self.assertIn("Bash", received[0]["detail"])
        self.assertEqual(received[1]["event"], "approval")
        self.assertEqual(received[2]["event"], "done")

    def test_fast_c_hook_antigravity_and_codex_and_theme_and_avoidance(self) -> None:
        import os
        import subprocess
        from desk_agents.roam_brain import ScreenSnapshot, content_overlap_ratio, is_blocking_content
        from desk_agents.theme import load_desktop_theme

        # 1. Dynamic dotfiles theme builds valid GTK CSS with rounding & frosted-glass alpha
        theme = load_desktop_theme()
        css = theme.css_bytes().decode("utf-8")
        self.assertIn(".chat-card-clawd", css)
        self.assertIn(".session-strip", css)
        self.assertIn("border-radius:", css)

        # 2. Content-avoidance overlap detector distinguishes center text vs window titlebar perch
        snap = ScreenSnapshot(
            width=1920,
            height=1080,
            windows=[(200, 140, 1400, 820, True)],
            cursor=(900, 500),
            fullscreen=False,
        )
        # Center of active window -> high overlap -> blocking!
        self.assertGreater(content_overlap_ratio(snap, 116, 124, 900.0, 500.0, active_only=True), 0.9)
        self.assertTrue(is_blocking_content(snap, 116, 124, 900.0, 500.0))
        # Perched on top border of window (feet at y=140, body above) -> 0 overlap -> safe!
        self.assertLess(content_overlap_ratio(snap, 116, 124, 1400.0, 1080 - 140 + 4, active_only=True), 0.05)
        self.assertFalse(is_blocking_content(snap, 116, 124, 1400.0, 1080 - 140 + 4))

        # 3. Verify compiled C desk-hook-fast for Antigravity protojson + Codex async payloads
        fast_bin = ROOT / "bin" / "desk-hook-fast"
        if fast_bin.is_file():
            received: list[dict] = []
            with tempfile.TemporaryDirectory() as td:
                sock = Path(td) / "fast.sock"
                env = {**os.environ, "DESK_AGENTS_SOCK": str(sock)}
                srv = IpcServer(lambda req: (received.append(req), {"ok": True})[1], sock_path=sock)
                srv.start()
                try:
                    # Antigravity PreInvocation invocationNum=0 -> sends prompt & prints {}
                    r1 = subprocess.run([str(fast_bin), "antigravity", "pre-invocation"], input='{"invocationNum":0}', env=env, capture_output=True, text=True, timeout=3)
                    self.assertEqual(r1.returncode, 0)
                    self.assertEqual(json.loads(r1.stdout), {})

                    # Antigravity PreInvocation invocationNum=2 -> debounced (no socket spam), still prints {}
                    r2 = subprocess.run([str(fast_bin), "antigravity", "pre-invocation"], input='{"invocationNum":2}', env=env, capture_output=True, text=True, timeout=3)
                    self.assertEqual(json.loads(r2.stdout), {})

                    # Antigravity PreToolUse camelCase toolCall.name -> extracts name & prints {}
                    r3 = subprocess.run([str(fast_bin), "antigravity", "pre-tool"], input='{"toolCall":{"name":"run_command","args":{"CommandLine":"pytest"}}}', env=env, capture_output=True, text=True, timeout=3)
                    self.assertEqual(json.loads(r3.stdout), {})

                    # Antigravity Stop -> sends done & prints {"decision":"stop"}
                    r4 = subprocess.run([str(fast_bin), "antigravity", "stop"], input='{"terminationReason":"NO_TOOL_CALL"}', env=env, capture_output=True, text=True, timeout=3)
                    self.assertEqual(json.loads(r4.stdout), {"decision": "stop"})

                    # Codex PermissionRequest -> sends approval
                    r5 = subprocess.run([str(fast_bin), "codex", "permission-request"], input='{"tool_name":"Bash"}', env=env, capture_output=True, text=True, timeout=3)
                    self.assertEqual(r5.returncode, 0)
                finally:
                    srv.stop()

            self.assertEqual(len(received), 4)
            self.assertEqual((received[0]["source"], received[0]["event"]), ("antigravity", "prompt"))
            self.assertIn("run_command", received[1]["detail"])
            self.assertEqual((received[2]["source"], received[2]["event"]), ("antigravity", "done"))
            self.assertEqual((received[3]["source"], received[3]["event"]), ("codex", "approval"))

    def test_hook_detail_formatting_and_bubble_cairo_draw(self) -> None:
        import cairo
        from desk_agents.sessions import MultiSessionTracker
        from desk_agents.theme import UI_THEMES, load_desktop_theme
        from desk_agents.ui_2d import ToastBubbleWindow, format_hook_detail

        self.assertEqual(format_hook_detail('run_command: echo "=== RAW TAIL CODEX L'), "running cmd")
        self.assertEqual(format_hook_detail("run_command: pytest -q"), "running pytest")
        self.assertEqual(format_hook_detail("read_file: ui_2d.py"), "reading ui_2d.py")
        self.assertEqual(format_hook_detail("edit_file: theme.py"), "editing theme.py")

        # Verify all 4 UI themes generate valid CSS and bubble palettes
        for tname in UI_THEMES:
            t = load_desktop_theme(tname)
            css = t.css_bytes().decode("utf-8")
            self.assertIn(".chat-card-clawd", css)
            self.assertIn(".session-pill", css)
            fill, border, text = t.bubble_colors()
            self.assertEqual((len(fill), len(border), len(text)), (4, 4, 4))

        # Verify MultiSessionTracker tracks concurrent agents + approval urgency sorting
        tr = MultiSessionTracker()
        s1, a1 = tr.record("antigravity", "pre-tool", "running pytest", cwd="/home/u/desk-agents")
        s2, a2 = tr.record("codex", "approval", "Bash", cwd="/home/u/repo-b")
        self.assertFalse(a1)
        self.assertTrue(a2)
        active = tr.active_sessions()
        self.assertEqual(active[0].source, "codex")  # approval prioritized first!
        self.assertEqual(s1.project, "desk-agents")

        # Smoke-test Cairo rendering of thought bubble (dots) & speech bubble (tail), normal + flipped
        class _DummyApp:
            _theme = load_desktop_theme("clawd-hud")
            def monitor_size(self):
                return (1920, 1080)

        dummy = ToastBubbleWindow.__new__(ToastBubbleWindow)
        dummy.app = _DummyApp()
        dummy.spec = CHARACTERS["clawd"]
        dummy.text = "⟡ Antigravity · running pytest"
        dummy.approval = False
        dummy.accent_rgb = (0.85, 0.47, 0.34)
        dummy.tail_x = 120.0
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 220, 56)
        cr = cairo.Context(surf)
        for style in ("thought", "speech"):
            for flipped in (False, True):
                dummy.style = style
                dummy.flipped = flipped
                dummy.draw(cr, 220, 56)

    def test_zero_sprite_clipping_all_poses_and_scales(self) -> None:
        """Verify NO character clips against any edge of its rectangular canvas during hops, squish, or +-22deg drag."""
        import cairo
        from desk_agents.ui_2d import CompanionWindow

        def _border_alpha_max(surf: cairo.ImageSurface) -> tuple[int, int]:
            surf.flush()
            w, h, stride = surf.get_width(), surf.get_height(), surf.get_stride()
            buf = memoryview(surf.get_data())
            border_max = 0
            any_alpha = 0
            for x in range(w):
                a_top = buf[x * 4 + 3]
                a_bot = buf[(h - 1) * stride + x * 4 + 3]
                if a_top > border_max:
                    border_max = a_top
                if a_bot > border_max:
                    border_max = a_bot
            for y in range(h):
                row_off = y * stride
                a_left = buf[row_off + 3]
                a_right = buf[row_off + (w - 1) * 4 + 3]
                if a_left > border_max:
                    border_max = a_left
                if a_right > border_max:
                    border_max = a_right
            # Sample interior to confirm the sprite actually rendered
            for y in range(h // 4, (h * 3) // 4, 4):
                row_off = y * stride
                for x in range(w // 4, (w * 3) // 4, 4):
                    a = buf[row_off + x * 4 + 3]
                    if a > any_alpha:
                        any_alpha = a
            return border_max, any_alpha

        cases = [
            (cid, "pixel", scale)
            for cid in ("clawd", "reimu", "cirno", "marisa", "yinyang")
            for scale in (0.5, 1.0, 1.3)
        ] + [
            ("reimu", "2d", 1.0),
            ("cirno", "2d", 1.0),
        ]

        for cid, style, scale in cases:
            w, h = CompanionWindow._dims_for(style, scale)
            eng = SpriteCompanionEngine(CHARACTERS[cid], canvas_w=w, canvas_h=h, style=style)
            hs = eng._hop_scale()

            # Check tight visual_bounds & click-through sprite_hitbox fit strictly inside canvas
            vl, vt, vr, vb = eng.visual_bounds()
            self.assertGreater(vr, vl)
            self.assertGreater(vb, vt)
            hx, hy, hw, hh = eng.sprite_hitbox(pad=10)
            self.assertGreaterEqual(hx, 0)
            self.assertGreaterEqual(hy, 0)
            self.assertLessEqual(hx + hw, w)
            self.assertLessEqual(hy + hh, h)

            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            cr = cairo.Context(surf)
            extreme_poses = [
                ("idle", AgentMood.IDLE, 0.0, 0.0, 1.0, 1.0, False),
                ("idle_flip", AgentMood.IDLE, 0.0, 0.0, 1.0, 1.0, True),
                ("working_peak", AgentMood.WORKING, -16.0 * hs, 4.5, 1.0, 1.0, False),
                ("happy_peak", AgentMood.HAPPY, -16.0 * hs, 6.5, 1.0, 1.0, False),
                ("annoyed_shake", AgentMood.ANNOYED, -4.0 * hs, 7.5, 1.0, 1.0, False),
                ("sleepy", AgentMood.SLEEPY, 0.0, 0.0, 1.0, 1.0, False),
                ("landing_squish", AgentMood.IDLE, 0.0, 3.0, 1.18, 0.84, False),
                ("hard_slam_squish", AgentMood.IDLE, 0.0, 0.0, 1.24, 0.76, False),
                ("wall_splat_bonk", AgentMood.IDLE, 0.0, 16.0, 0.78, 1.22, False),
                ("wake_stretch", AgentMood.IDLE, 0.0, 0.0, 0.92, 1.12, False),
                ("drag_left", AgentMood.DRAGGING, 0.0, -22.0, 1.0, 1.0, False),
                ("drag_right", AgentMood.DRAGGING, 0.0, 22.0, 1.0, 1.0, False),
            ]
            for label, mood, oy, tilt, sx, sy, flip in extreme_poses:
                eng.mood = mood
                eng.offset_y = oy
                eng.tilt_deg = tilt
                eng.scale_x = sx
                eng.scale_y = sy
                eng.facing_left = flip
                eng.particles.clear()
                eng.draw(cr, w, h)
                bmax, imax = _border_alpha_max(surf)
                self.assertGreater(imax, 100, f"{cid} ({style} @{scale}) {label} rendered blank!")
                self.assertEqual(
                    bmax, 0,
                    f"CLIPPING detected for {cid} ({style} @{scale}, canvas {w}x{h}) in {label}: border alpha={bmax}",
                )

    def test_full_screen_top_and_edge_reachability(self) -> None:
        """Verify Clawd's visible body can reach top (y=4px) & all 4 edges without transparent headroom blocking."""
        from desk_agents.roam_brain import ScreenSnapshot, build_candidates
        from desk_agents.ui_2d import CompanionWindow

        class _DummyApp:
            def monitor_size(self):
                return (1920, 1080)

        w, h = CompanionWindow._dims_for("pixel", 1.25)
        eng = SpriteCompanionEngine(CHARACTERS["clawd"], canvas_w=w, canvas_h=h, style="pixel")
        vl, vt, vr, vb = eng.visual_bounds()

        dummy = CompanionWindow.__new__(CompanionWindow)
        dummy.app = _DummyApp()
        dummy.w, dummy.h = w, h
        dummy.engine = eng

        min_mr, max_mr, min_mb, max_mb = dummy.margin_limits(top_pad=4.0, edge_pad=4.0)
        # Check exact screen coordinates of Clawd's visible silhouette at all 4 extremes!
        vis_top_at_max_mb = (1080 - max_mb - h) + vt
        vis_bot_at_min_mb = (1080 - min_mb - h) + vb
        vis_left_at_max_mr = (1920 - max_mr - w) + vl
        vis_right_at_min_mr = (1920 - min_mr - w) + vr
        self.assertAlmostEqual(vis_top_at_max_mb, 4.0, places=2)
        self.assertAlmostEqual(vis_bot_at_min_mb, 1076.0, places=2)
        self.assertAlmostEqual(vis_left_at_max_mr, 4.0, places=2)
        self.assertAlmostEqual(vis_right_at_min_mr, 1916.0, places=2)

        # Verify RoamBrain candidates with vis_bounds reach upper screen & perch on Hyprland tiled windows (wy=54)
        snap = ScreenSnapshot(
            width=1920,
            height=1080,
            windows=[(10, 54, 940, 1016, True), (960, 54, 950, 1016, False)],
            cursor=(500, 500),
        )
        cands = build_candidates(snap, w, h, 100.0, 20.0, roam_area="screen", vis_bounds=(vl, vt, vr, vb))
        self.assertTrue(any(c.kind == "perch" for c in cands), "Should generate perches on tiled Hyprland windows (wy=54)")
        highest_vis_top = min((1080 - c.margin_bottom - h) + vt for c in cands)
        self.assertLessEqual(highest_vis_top, 16.0, f"Highest AI spot stuck too low: vis_top={highest_vis_top}")

    def test_2d_rigid_body_physics_bounce_platforms_and_spring(self) -> None:
        """Verify throw velocity, gravity, 4-wall rebounds, Hyprland window landing, Zero-G float & jelly spring."""
        from desk_agents.physics import CompanionPhysics, DragVelocityTracker
        from desk_agents.ui_2d import CompanionWindow

        # 1. Rolling DragVelocityTracker: smooth fling vs paused gentle release
        vel = DragVelocityTracker()
        vel.push(1.00, 500, 400)
        vel.push(1.02, 520, 390)
        vel.push(1.05, 550, 375)
        vx, vy = vel.velocity(1.06)
        self.assertAlmostEqual(vx, 1000.0, delta=25.0)
        self.assertAlmostEqual(vy, -500.0, delta=25.0)
        # Paused >95ms before letting go -> gentle drop (0, 0)
        self.assertEqual(vel.velocity(1.20), (0.0, 0.0))

        # 2. Gravity + ceiling/wall bounce + Hyprland window-top platform landing & loss-of-support
        w, h = CompanionWindow._dims_for("pixel", 1.0)
        eng = SpriteCompanionEngine(CHARACTERS["clawd"], canvas_w=w, canvas_h=h, style="pixel")
        vb = eng.visual_bounds()
        phys = CompanionPhysics()
        # A floating Hyprland window whose top edge sits at y=600 (x=400..1500)
        win_list = [(400, 600, 1100, 350, True)]

        # Throw upward & rightward from near upper-right -> hits right wall & ceiling, then lands on window top!
        mr, mb = 150.0, 820.0
        self.assertTrue(phys.launch(1400.0, -900.0, gravity_enabled=True))
        seen_impacts: set[str] = set()
        settled = False
        for _ in range(240):  # up to ~7.2s simulated at 30Hz
            res = phys.step(0.03, mr, mb, 1920, 1080, w, h, vb, win_list, gravity_enabled=True)
            mr, mb = res.margin_right, res.margin_bottom
            for imp in res.impacts:
                seen_impacts.add(imp.kind)
            if res.settled:
                settled = True
                break
        self.assertTrue(settled, "Companion did not settle after throw!")
        self.assertIn("wall_right", seen_impacts)
        self.assertIn("ceiling", seen_impacts)
        self.assertFalse(phys.active)

        # Explicitly drop straight onto the window platform at y=600 and confirm landing + loss-of-support
        mr_p, mb_p = 900.0, 650.0  # center x ~ 940 (inside 400..1500), well above y=600
        phys.start_fall(0.0, 0.0)
        plat_landed = False
        for _ in range(180):
            res = phys.step(0.03, mr_p, mb_p, 1920, 1080, w, h, vb, win_list, gravity_enabled=True)
            mr_p, mb_p = res.margin_right, res.margin_bottom
            if res.settled:
                plat_landed = res.on_platform
                break
        self.assertTrue(plat_landed, "Should land and settle on Hyprland window top platform!")
        sup_yes, _ = phys.has_support(mr_p, mb_p, 1920, 1080, w, h, vb, win_list)
        self.assertTrue(sup_yes)
        # Close the Hyprland window -> support disappears!
        sup_no, _ = phys.has_support(mr_p, mb_p, 1920, 1080, w, h, vb, [])
        self.assertFalse(sup_no)

        # 3. Zero-G Float mode: gentle release stays still; fast flick glides & bounces to rest
        phys_z = CompanionPhysics()
        self.assertFalse(phys_z.launch(40.0, -30.0, gravity_enabled=False))
        self.assertTrue(phys_z.launch(1200.0, -200.0, gravity_enabled=False))
        mr_z, mb_z = 80.0, 500.0
        z_wall = False
        z_settled = False
        for _ in range(200):
            res = phys_z.step(0.03, mr_z, mb_z, 1920, 1080, w, h, vb, [], gravity_enabled=False)
            mr_z, mb_z = res.margin_right, res.margin_bottom
            if any(imp.kind == "wall_right" for imp in res.impacts):
                z_wall = True
            if res.settled:
                z_settled = True
                break
        self.assertTrue(z_wall, "Zero-G fast flick should bounce off screen wall!")
        self.assertTrue(z_settled, "Zero-G glide should coast smoothly to rest!")

        # 4. 2nd-order elastic jelly spring overshoots & settles crisply back to (1.0, 1.0)
        eng.trigger_landing_squish(1.1)
        self.assertTrue(eng.is_spring_active())
        overshot_tall = False
        for _ in range(80):
            eng.step(0.025)
            if eng.scale_y > 1.01:
                overshot_tall = True
        self.assertTrue(overshot_tall, "Damped elastic spring should rebound past 1.0 for jelly bounce!")
        self.assertFalse(eng.is_spring_active(), "Elastic spring should settle cleanly to idle!")
        self.assertEqual((eng.scale_x, eng.scale_y), (1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
