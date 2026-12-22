"""Pong keyboard tests in the actual Games view."""
import json

from game_view import GameView


class PongInputTests(GameView):
    def test_keyboard_on_real_court(self):
        # Everything runs inside one JS task. A real refresh between press
        # and release would hide the very bug this test exercises.
        data = self.js(r"""
        (() => {
            let clock = performance.now(), next;
            performance.now = () => clock;
            window.requestAnimationFrame = fn => { next = fn; return 1; };
            window.cancelAnimationFrame = () => { next = null; };
            const tick = ms => { clock += ms; next(clock); };
            const key = (code, down=true, repeat=false) => $("pong-court").dispatchEvent(
                new KeyboardEvent(down ? "keydown" : "keyup", {code, repeat, bubbles:true, cancelable:true}));
            const y = () => pong._left.y, result = {};
            prefs.pong_sound = false;
            prefs.pong_mode = "cpu";
            pong.go();
            const start = y();
            key("ArrowUp");
            result.first = start - y();
            key("ArrowUp", false);
            tick(17);
            result.tap = start - y();
            key("ArrowDown");
            key("ArrowDown", true, true);
            const held = y();
            key("ArrowDown", true, true);
            result.repeat = y() - held;
            tick(25);
            tick(25);
            result.hold = y() - (start - result.tap);
            const down = y();
            key("ArrowUp");
            key("ArrowDown", true, true);
            tick(17);
            result.reverse = y() - down;
            const up = y();
            key("ArrowUp", false);
            tick(17);
            result.fallback = y() - up;
            pong.pause();
            prefs.pong_mode = "two";
            pong.go();
            const l = y(), r = pong._right.y;
            key("ArrowUp");
            key("KeyS");
            tick(17);
            result.two = [y() - l, pong._right.y - r];
            window.dispatchEvent(new Event("blur"));
            result.blur = pong.state;
            const paused = y();
            pong.go();
            tick(17);
            result.drift = y() - paused;
            pong.pause();
            return JSON.stringify(result);
        })()
        """)
        self.assertIsNotNone(data)
        state = json.loads(data)
        self.assertGreater(state["first"], 0, state)
        self.assertEqual(state["tap"], state["first"])
        self.assertEqual(state["repeat"], 0)
        self.assertAlmostEqual(state["hold"], 560 * .05, delta=560 / 240)
        self.assertLess(state["reverse"], 0)
        self.assertGreater(state["fallback"], 0)
        self.assertGreater(state["two"][0], 0)
        self.assertLess(state["two"][1], 0)
        self.assertEqual(state["blur"], "paused")
        self.assertEqual(state["drift"], 0)
