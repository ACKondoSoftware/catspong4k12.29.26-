#!/usr/bin/env python3
# pr 60 fps
"""
AC Kondo's Pong Engine 0.1
Single-file Tkinter Pong: main menu, help, play, 60 FPS fixed-step loop.
Famicom-style square-wave sound engine (beeps & boops), stdlib only.
Run: python3 ac_kondos_pong_engine0.1.py
"""

import io
import math
import os
import random
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import wave

BRAND = "AC Kondo's Pong Engine 0.1"
W, H = 960, 600
FPS = 60
FRAME = 1.0 / FPS
MAX_CATCHUP = 4

PADDLE_W, PADDLE_H = 14, 90
PADDLE_MARGIN = 30
PADDLE_SPEED = 520.0
BALL_R = 9
BALL_SPEED = 430.0
BALL_MAX = 720.0
WIN_SCORE = 5

BG = "#0b1020"
FG = "#e5edff"
ACCENT = "#8fc7ff"
DIM = "#30425f"


# ==============================================================================
# FAMICOM SOUND ENGINE — 2A03-style square wave, generated in memory
# ==============================================================================

class Famicom:
    """Square-wave beeper. No assets, no external libs, non-blocking playback."""

    SAMPLE_RATE = 22050

    def __init__(self):
        self.enabled = True
        self._lock = threading.Lock()

    def _square(self, freq, dur, duty=0.5, vol=0.22):
        n = max(1, int(self.SAMPLE_RATE * dur))
        period = self.SAMPLE_RATE / freq
        out = bytearray()
        for i in range(n):
            phase = (i % period) / period
            s = vol if phase < duty else -vol
            env = 1.0 - (i / n) * 0.65          # simple decay envelope
            out += struct.pack("<h", int(s * env * 32767))
        return bytes(out)

    def _wav(self, pcm):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.SAMPLE_RATE)
            w.writeframes(pcm)
        return buf.getvalue()

    def play(self, notes):
        """notes: list of (freq, dur, duty). Plays asynchronously."""
        if not self.enabled or not notes:
            return
        pcm = b"".join(self._square(f, d, duty) for f, d, duty in notes)
        data = self._wav(pcm)
        total = sum(d for _, d, _ in notes)
        threading.Thread(target=self._play_bytes, args=(data, total), daemon=True).start()

    def _play_bytes(self, data, total):
        path = None
        try:
            fd, path = tempfile.mkstemp(suffix=".wav")
            os.write(fd, data)
            os.close(fd)
            if sys.platform == "win32":
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            elif sys.platform == "darwin":
                subprocess.run(["afplay", path], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=total + 2)
            else:
                for cmd in (["paplay", path], ["aplay", "-q", path]):
                    try:
                        subprocess.run(cmd, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, timeout=total + 2)
                        break
                    except FileNotFoundError:
                        continue
        except Exception:
            pass
        finally:
            if path:
                threading.Timer(total + 0.6, lambda p=path: os.path.exists(p) and os.unlink(p)).start()


# ==============================================================================
# GAME
# ==============================================================================

class Pong:
    def __init__(self, root):
        self.root = root
        root.title(BRAND)
        root.resizable(False, False)
        self.canvas = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0)
        self.canvas.pack()

        self.state = "menu"
        self.keys = set()
        self.tick = 0
        self.acc = 0.0
        self.clock = time.perf_counter()
        self.buttons = []
        self.winner = ""
        self.snd = Famicom()

        self.reset_match()

        root.bind("<KeyPress>", self.on_key_down)
        root.bind("<KeyRelease>", self.on_key_up)
        self.canvas.bind("<Button-1>", self.on_click)
        self.loop()

    # ---------------- match state ----------------
    def reset_match(self):
        self.p1_y = H / 2 - PADDLE_H / 2
        self.p2_y = H / 2 - PADDLE_H / 2
        self.p1_score = 0
        self.p2_score = 0
        self.serve_dir = random.choice((-1, 1))
        self.serve()

    def serve(self):
        self.bx = W / 2
        self.by = H / 2
        self.ball_speed = BALL_SPEED
        ang = random.uniform(-0.35, 0.35)
        self.bvx = self.serve_dir * self.ball_speed * math.cos(ang)
        self.bvy = self.ball_speed * math.sin(ang)
        self.snd.play([(330, 0.05, 0.5)])

    def bounce(self, paddle_y):
        offset = (self.by - (paddle_y + PADDLE_H / 2)) / (PADDLE_H / 2)
        offset = max(-1.0, min(1.0, offset))
        ang = offset * 1.05
        self.ball_speed = min(BALL_MAX, self.ball_speed * 1.05)
        direction = -1 if self.bvx > 0 else 1
        self.bvx = direction * self.ball_speed * math.cos(ang)
        self.bvy = self.ball_speed * math.sin(ang)
        self.snd.play([(880, 0.045, 0.5)])          # paddle blip

    def check_win(self):
        if self.p1_score >= WIN_SCORE:
            self.winner = "PLAYER 1 WINS"
            self.state = "over"
            self.snd.play([(523, 0.08, 0.5), (659, 0.08, 0.5),
                           (784, 0.08, 0.5), (1047, 0.22, 0.5)])
        elif self.p2_score >= WIN_SCORE:
            self.winner = "PLAYER 2 WINS"
            self.state = "over"
            self.snd.play([(523, 0.08, 0.5), (659, 0.08, 0.5),
                           (784, 0.08, 0.5), (1047, 0.22, 0.5)])

    # ---------------- physics ----------------
    def step_play(self, dt):
        if "w" in self.keys:
            self.p1_y -= PADDLE_SPEED * dt
        if "s" in self.keys:
            self.p1_y += PADDLE_SPEED * dt
        if "up" in self.keys:
            self.p2_y -= PADDLE_SPEED * dt
        if "down" in self.keys:
            self.p2_y += PADDLE_SPEED * dt
        self.p1_y = max(0, min(H - PADDLE_H, self.p1_y))
        self.p2_y = max(0, min(H - PADDLE_H, self.p2_y))

        self.bx += self.bvx * dt
        self.by += self.bvy * dt

        if self.by - BALL_R <= 0:
            self.by = BALL_R
            self.bvy = abs(self.bvy)
            self.snd.play([(440, 0.035, 0.25)])     # wall boop
        if self.by + BALL_R >= H:
            self.by = H - BALL_R
            self.bvy = -abs(self.bvy)
            self.snd.play([(440, 0.035, 0.25)])

        # left paddle
        if (self.bvx < 0 and self.bx - BALL_R <= PADDLE_MARGIN + PADDLE_W
                and self.bx + BALL_R >= PADDLE_MARGIN
                and self.p1_y <= self.by <= self.p1_y + PADDLE_H):
            self.bx = PADDLE_MARGIN + PADDLE_W + BALL_R
            self.bounce(self.p1_y)

        # right paddle
        if (self.bvx > 0 and self.bx + BALL_R >= W - PADDLE_MARGIN - PADDLE_W
                and self.bx - BALL_R <= W - PADDLE_MARGIN
                and self.p2_y <= self.by <= self.p2_y + PADDLE_H):
            self.bx = W - PADDLE_MARGIN - PADDLE_W - BALL_R
            self.bounce(self.p2_y)

        if self.bx + BALL_R < 0:
            self.p2_score += 1
            self.serve_dir = 1
            self.snd.play([(660, 0.06, 0.5), (520, 0.06, 0.5), (392, 0.12, 0.5)])
            self.check_win()
            if self.state == "play":
                self.serve()
        elif self.bx - BALL_R > W:
            self.p1_score += 1
            self.serve_dir = -1
            self.snd.play([(660, 0.06, 0.5), (520, 0.06, 0.5), (392, 0.12, 0.5)])
            self.check_win()
            if self.state == "play":
                self.serve()

    # ---------------- input ----------------
    def on_key_down(self, event):
        k = event.keysym.lower()
        if k == "m":
            self.snd.enabled = not self.snd.enabled
            return
        if k == "escape":
            self.state = "menu"
            return
        if self.state == "over" and k in ("space", "return"):
            self.reset_match()
            self.state = "play"
            return
        self.keys.add(k)

    def on_key_up(self, event):
        self.keys.discard(event.keysym.lower())

    def on_click(self, event):
        for x1, y1, x2, y2, action in self.buttons:
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                self.snd.play([(660, 0.04, 0.5)])
                if action == "play":
                    self.reset_match()
                    self.state = "play"
                elif action == "help":
                    self.state = "help"
                elif action == "menu":
                    self.state = "menu"
                elif action == "quit":
                    self.root.destroy()
                return

    # ---------------- rendering ----------------
    def draw_button(self, label, cx, cy, w, h, action):
        x1, y1, x2, y2 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        self.canvas.create_rectangle(x1, y1, x2, y2, fill="#101c30", outline=ACCENT, width=2)
        self.canvas.create_text(cx, cy, text=label, fill=FG, font=("Helvetica", 16, "bold"))
        self.buttons.append((x1, y1, x2, y2, action))

    def render_menu(self):
        c = self.canvas
        c.delete("all")
        self.buttons = []
        c.create_text(W / 2, 115, text="AC KONDO'S", fill=ACCENT, font=("Helvetica", 31, "bold"))
        c.create_text(W / 2, 170, text="PONG ENGINE", fill=ACCENT, font=("Helvetica", 52, "bold"))
        c.create_text(W / 2, 230, text="VERSION 0.1 · 60 FPS",
                      fill=DIM, font=("Menlo", 14, "bold"))
        self.draw_button("PLAY", W / 2, 320, 260, 56, "play")
        self.draw_button("HELP", W / 2, 396, 260, 56, "help")
        self.draw_button("QUIT", W / 2, 472, 260, 56, "quit")
        c.create_text(W / 2, H - 40, text="W/S — left paddle   ·   ↑/↓ — right paddle   ·   M — mute",
                      fill=DIM, font=("Menlo", 11))

    def render_help(self):
        c = self.canvas
        c.delete("all")
        self.buttons = []
        c.create_text(W / 2, 42, text=BRAND, fill=ACCENT, font=("Menlo", 12, "bold"))
        c.create_text(W / 2, 90, text="HELP", fill=ACCENT, font=("Helvetica", 40, "bold"))
        lines = [
            "PLAYER 1 (left):  W = up,  S = down",
            "PLAYER 2 (right): ↑ = up,  ↓ = down",
            "",
            "First to 5 points wins.",
            "The ball speeds up on every paddle hit.",
            "M toggles the Famicom sound engine.",
            "ESC returns to the menu at any time.",
        ]
        for i, line in enumerate(lines):
            c.create_text(W / 2, 180 + i * 32, text=line, fill=FG, font=("Menlo", 14))
        self.draw_button("BACK", W / 2, 470, 220, 52, "menu")

    def render_play(self):
        c = self.canvas
        c.delete("all")
        self.buttons = []
        for y in range(0, H, 28):
            c.create_line(W / 2, y, W / 2, y + 14, fill=DIM, width=2)
        c.create_text(W / 2, 14, text=BRAND, fill=ACCENT, font=("Menlo", 10, "bold"))
        c.create_text(W / 2 - 90, 44, text=str(self.p1_score), fill=FG, font=("Helvetica", 40, "bold"))
        c.create_text(W / 2 + 90, 44, text=str(self.p2_score), fill=FG, font=("Helvetica", 40, "bold"))
        c.create_rectangle(PADDLE_MARGIN, self.p1_y,
                           PADDLE_MARGIN + PADDLE_W, self.p1_y + PADDLE_H, fill=ACCENT, outline="")
        c.create_rectangle(W - PADDLE_MARGIN - PADDLE_W, self.p2_y,
                           W - PADDLE_MARGIN, self.p2_y + PADDLE_H, fill=ACCENT, outline="")
        c.create_oval(self.bx - BALL_R, self.by - BALL_R,
                      self.bx + BALL_R, self.by + BALL_R, fill=FG, outline="")

    def render_over(self):
        c = self.canvas
        c.delete("all")
        self.buttons = []
        c.create_text(W / 2, 110, text=BRAND, fill=ACCENT, font=("Menlo", 14, "bold"))
        c.create_text(W / 2, 200, text=self.winner, fill=ACCENT, font=("Helvetica", 48, "bold"))
        c.create_text(W / 2, 270, text=f"{self.p1_score} — {self.p2_score}",
                      fill=FG, font=("Menlo", 20, "bold"))
        self.draw_button("PLAY AGAIN", W / 2, 360, 260, 56, "play")
        self.draw_button("MENU", W / 2, 436, 260, 56, "menu")

    def render(self):
        if self.state == "menu":
            self.render_menu()
        elif self.state == "help":
            self.render_help()
        elif self.state == "play":
            self.render_play()
        else:
            self.render_over()

    # ---------------- 60 FPS fixed-step loop ----------------
    def loop(self):
        now = time.perf_counter()
        self.acc += now - self.clock
        self.clock = now
        ticks = 0
        while self.acc >= FRAME and ticks < MAX_CATCHUP:
            self.acc -= FRAME
            self.tick += 1
            if self.state == "play":
                self.step_play(FRAME)
            ticks += 1
        if self.acc >= FRAME:
            self.acc = 0.0
        self.render()
        spent = time.perf_counter() - self.clock
        wait = max(1, int((FRAME - self.acc - spent) * 1000))
        self.root.after(wait, self.loop)


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass
    root = tk.Tk()
    Pong(root)
    root.mainloop()


if __name__ == "__main__":
    main()