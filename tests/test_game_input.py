"""Rapid keyboard and pointer input in the actual Games view."""
import json

from game_view import GameView


class GameInputTests(GameView):
    def play(self, code):
        data = self.js(r"""
        (() => {
            gameSound.prime = () => {};
            const key = (code, down=true, repeat=false, key=code) =>
                document.dispatchEvent(new KeyboardEvent(down ? "keydown" : "keyup",
                    {code, key, repeat, bubbles:true, cancelable:true}));
            const result = {};
        """ + code + """
            return JSON.stringify(result);
        })()
        """)
        self.assertTrue(data, "No result from the Games page")
        return json.loads(data)

    def test_breakout_between_frames(self):
        s = self.play("""
            showGame("breakout");
            let now = performance.now(), next;
            performance.now = () => now;
            window.requestAnimationFrame = fn => { next = fn; return 1; };
            window.cancelAnimationFrame = () => { next = null; };
            const tick = ms => { now += ms; next(now); };
            breakout.go();
            const x = () => breakout.ball.x;  // attached to the paddle until launch
            const start = x();
            key("ArrowLeft");
            result.first = start - x();
            key("ArrowLeft", false);
            tick(16);
            result.tap = start - x();
            const left = x();
            key("ArrowRight");
            key("ArrowRight", true, true);
            tick(50);
            result.hold = x() - left;
            const right = x();
            key("KeyA");
            key("ArrowRight", true, true);
            tick(16);
            result.reverse = x() - right;
            const reversed = x();
            key("KeyA", false);
            tick(16);
            result.fallback = x() - reversed;
            window.dispatchEvent(new Event("blur"));
            result.paused = breakout.state;
            result.cancelled = !next;
            const paused = x();
            breakout.go();
            tick(16);
            result.drift = x() - paused;
            breakout.pause();
        """)
        self.assertGreater(s["first"], 0)
        self.assertEqual(s["tap"], s["first"])
        self.assertAlmostEqual(s["hold"], 720 * .05)
        self.assertLess(s["reverse"], 0)
        self.assertGreater(s["fallback"], 0)
        self.assertEqual(s["paused"], "paused")
        self.assertTrue(s["cancelled"])
        self.assertEqual(s["drift"], 0)

    def test_blocks_overlap_and_soft_drop(self):
        s = self.play("""
            showGame("blocks");
            blocks.go();
            const {x,y} = blocks.piece;
            key("ArrowLeft");
            key("KeyD");
            key("KeyD", false);
            result.direction = blocks.piece.x - x;
            blocks._step(.17);
            result.held = blocks.piece.x - x;
            key("ArrowLeft", false);
            blocks._step(.31);
            key("ArrowDown");
            result.tap = blocks.piece.y - y;
            key("ArrowDown", true, true);
            blocks._step(.02);
            result.gravity = blocks.piece.y - y;
            key("ArrowDown", false);
            key("KeyP");
            key("KeyP", true, true);
            result.pause = blocks.state;
        """)
        self.assertEqual(s, dict(direction=-1, held=-2, tap=1, gravity=1, pause="paused"))

    def test_snake_keeps_deliberate_turns_only(self):
        s = self.play("""
            showGame("snake");
            snake.go();
            const {x,y} = snake.body[0];
            key("ArrowUp");
            key("KeyA");
            key("ArrowUp", true, true);
            for (let i=0; i<3; i++) snake._move();
            result.path = [snake.body[0].x-x, snake.body[0].y-y];
            snake.pause();
        """)
        self.assertEqual(s["path"], [-2, -1])

    def test_rapid_moves_and_notes(self):
        s = self.play("""
            showGame("2048");
            game2048._set([[8,8,0,0],[0,0,0,0],[0,0,0,0],[0,0,0,0]]);
            key("ArrowLeft");
            key("ArrowRight");
            // A new tile can spawn to the right of the merged 16.
            result.moved = game2048.values()[0].indexOf(16) >= 2;
            showGame("sudoku");
            sudoku.resume();
            const i = sudoku.given.findIndex(v => !v);
            sudoku.select(i);
            sudoku.setPencil(false);
            key("KeyN");
            key("KeyN", true, true);
            key("Digit1");
            key("Digit1", true, true);
            result.note = sudoku.notes[i];
            key("KeyP");
            key("KeyP", true, true);
            result.pause = sudoku.state;
        """)
        self.assertEqual(s, dict(moved=True, note=1, pause="paused"))

    def test_typing_during_word_reveal(self):
        s = self.play("""
            showGame("words");
            const callbacks = [];
            window.setTimeout = fn => callbacks.push(fn);
            const [one,two] = words.answers.filter(w => w !== words.answer);
            const type = word => [...word].forEach(c => key("Key"+c.toUpperCase(),true,false,c));
            type(one);
            key("Enter");
            result.flipping = words.busy;
            type("a");
            key("KeyA",true,true,"a");
            key("Backspace");
            type(two);
            result.typed = $("words-board").children[1].textContent.toLowerCase() === two;
            key("Enter");
            callbacks.slice().forEach(fn => fn());
            result.guesses = words.guesses.length;
        """)
        self.assertEqual(s, dict(flipping=True, typed=True, guesses=2))

    def test_pointer_games_respond_before_next_frame(self):
        s = self.play("""
            // Lay out each newly visible canvas before aiming at it. The
            // input and its assertions then run without another paint.
            const open = name => {
                const frames = [];
                const original = window.requestAnimationFrame;
                window.requestAnimationFrame = fn => frames.push(fn);
                showGame(name);
                window.requestAnimationFrame = original;
                frames.forEach(fn => fn(performance.now()));
            };
            const click = (name,x,y,button=0) => {
                const canvas = $(name+"-canvas"), r = canvas.getBoundingClientRect();
                const opts = {bubbles:true,button,clientX:r.left+x*r.width,clientY:r.top+y*r.height};
                if (name === "sol") canvas.dispatchEvent(new PointerEvent("pointerdown",opts));
                else {
                    canvas.dispatchEvent(new MouseEvent("mousedown",opts));
                    canvas.dispatchEvent(new MouseEvent("mouseup",opts));
                }
            };
            open("mines");
            click("mines",.5/mines.size.cols,.5/mines.size.rows,2);
            result.flag = mines.cells[0].flag;
            open("solitaire");
            // The worker may still be looking for its initial deal.
            solitaire.dealFrom(Array.from({length:52}, (_,i) => i));
            const count = solitaire.game.stock.length;
            click("sol",.08,.14);
            result.draw = solitaire.game.stock.length < count;
            const cell = (name,c,r) => click(name,(BOARD.X+(c+.5)*BOARD.CELL)/BOARD.W,
                                                   (BOARD.Y+(r+.5)*BOARD.CELL)/BOARD.H);
            open("chess");
            prefs.chess_mode = "two";
            chess.newGame();
            cell("chess",4,6);
            cell("chess",4,4);
            result.chess = chess.moves.length;
            open("checkers");
            prefs.checkers_mode = "two";
            checkers.newGame();
            cell("checkers",1,2);
            cell("checkers",0,3);
            result.checkers = checkers.played.length;
        """)
        self.assertEqual(s, dict(flag=True, draw=True, chess=1, checkers=1))
