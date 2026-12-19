"""Windows desktop host. All native controls live on the WebView2 GUI thread."""

import logging
from pathlib import Path
from typing import Callable

TITLE = "credit card fraud detection run"
BUTTON_TITLE = "Close Application"
ICON = Path(__file__).with_name("visa-classic.ico")


def position(work_area, size: int, padding: int) -> tuple[int, int]:
    """Use virtual desktop coordinates, including monitors left of the primary."""
    return work_area.Right - size - padding, work_area.Bottom - size - padding


class Lifetime:
    """Serialize all GUI and service shutdown requests into one window close."""

    def __init__(self, close: Callable, running: Callable, focus: Callable):
        self.close = close
        self.running = running
        self.focus = focus
        self.closing = False

    def request_close(self, *_):
        if not self.closing:
            self.closing = True
            self.close()

    def tick(self, *_):
        if self.closing:
            return
        if not self.running():
            self.request_close()
        else:
            self.focus()


def _attach(owner, running, focus_requested, ready):
    import System.Windows.Forms as forms
    from System.Drawing import Color, Icon, Pen, Point, Size
    from System.Drawing.Drawing2D import LineCap, SmoothingMode

    owner.Icon = Icon(str(ICON))
    button = forms.Form()
    button.Text = button.AccessibleName = BUTTON_TITLE
    button.FormBorderStyle = getattr(forms.FormBorderStyle, "None")
    button.StartPosition = forms.FormStartPosition.Manual
    button.ShowInTaskbar = False
    button.BackColor = button.TransparencyKey = Color.Magenta
    button.Cursor = forms.Cursors.Hand
    hint = forms.ToolTip()
    hint.SetToolTip(button, BUTTON_TITLE)
    timer = forms.Timer()
    timer.Interval = 200
    hovered = False

    def place():
        area = forms.Screen.FromControl(owner).WorkingArea
        scale = getattr(owner, "DeviceDpi", 96) / 96
        size = round(44 * scale)
        x, y = position(area, size, round(20 * scale))
        if button.Width != size:
            button.ClientSize = Size(size, size)
        if (button.Left, button.Top) != (x, y):
            button.Location = Point(x, y)

    def paint(_, event):
        # Reference artwork has two rounded diagonal strokes, 9 units thick
        # over a 49-unit span. Use a light keyline for contrast on dark windows.
        g = event.Graphics
        side = button.ClientSize.Width
        a, b = round(side * 0.23), round(side * 0.77)
        width = (b - a) * 9 / 49
        g.Clear(Color.Magenta)
        # Use a pale matte behind the strokes to avoid color-key fringes.
        for color, thickness in [
            (Color.White, width + 2),
            (Color.DimGray if hovered else Color.Black, width),
        ]:
            g.SmoothingMode = (
                getattr(SmoothingMode, "None")
                if color == Color.White
                else SmoothingMode.AntiAlias
            )
            pen = Pen(color, float(thickness))
            pen.StartCap = pen.EndCap = LineCap.Round
            g.DrawLine(pen, a, a, b, b)
            g.DrawLine(pen, a, b, b, a)
            pen.Dispose()

    def hover(inside):
        nonlocal hovered
        hovered = inside
        button.Invalidate()

    def focus():
        if focus_requested():
            if owner.WindowState == forms.FormWindowState.Minimized:
                owner.WindowState = forms.FormWindowState.Normal
            owner.Activate()
        place()

    lifetime = Lifetime(owner.Close, running, focus)

    def shown(*_):
        place()
        button.Show()
        owner.Activate()
        button.TopMost = True
        timer.Start()
        ready(owner.Handle.ToInt64(), button.Handle.ToInt64())

    def cleanup(*_):
        lifetime.closing = True
        timer.Stop()
        timer.Dispose()
        hint.Dispose()
        button.Dispose()

    button.Paint += paint
    button.MouseEnter += lambda *_: hover(True)
    button.MouseLeave += lambda *_: hover(False)
    button.Click += lifetime.request_close
    button.FormClosed += lifetime.request_close
    timer.Tick += lifetime.tick
    owner.Shown += shown
    owner.FormClosing += cleanup


def run(url, running, focus_requested, ready):
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(
        TITLE, url, width=1100, height=700, min_size=(720, 500), maximized=True
    )

    def attach():
        try:
            _attach(window.native, running, focus_requested, ready)
        except Exception:
            logging.exception("Could not initialize the floating control")
            window.native.Shown += lambda *_: window.native.Close()

    window.events.before_show += attach
    webview.start(gui="edgechromium", private_mode=True)
