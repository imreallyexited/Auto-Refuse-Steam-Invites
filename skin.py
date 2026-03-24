import ctypes
import tkinter
from tkinter import font, ttk

# The green Steam client from 2003.
OLIVE, MOSS, LIGHT, DARK = "#4C5844", "#3E4637", "#889180", "#282E22"
TEXT, NOTE, FADED, WHITE = "#D8DED3", "#C4CBBA", "#758666", "#FFFFFF"
BRASS, MUSTARD, TROUGH = "#D9CB6B", "#7F7429", "#5A6A50"

TEXT_BOX = dict(bg=MOSS, fg=TEXT, insertbackground=TEXT, selectbackground=MUSTARD, selectforeground=WHITE,
                font="TkTextFont", borderwidth=0, highlightthickness=0)
MENU = dict(bg=OLIVE, fg=TEXT, activebackground=MUSTARD, activeforeground=WHITE, disabledforeground=FADED,
            font="TkDefaultFont", borderwidth=0, activeborderwidth=0)

scale = edge = 1
images = []

# Windows would enlarge the windows itself otherwise, which blurs them.
ctypes.windll.shcore.SetProcessDpiAwareness(1)

def px(size):
    return round(size * scale)

def mix(back, front, amount):
    pairs = zip(bytes.fromhex(back[1:]), bytes.fromhex(front[1:]))
    return "#%02x%02x%02x" % tuple(round(b + (f - b) * amount) for b, f in pairs)

def picture(width, height, color):
    image = tkinter.PhotoImage(width=width, height=height)
    image.put(" ".join("{" + " ".join(color(x, y) for x in range(width)) + "}" for y in range(height)))
    # Tk forgets images that Python does not hold on to.
    images.append(image)
    return image

def bevel(fill, upper, lower, size=24, ring=None):
    """A flat area with a light and a dark side, the ring goes around it."""
    size, margin = px(size), edge if ring else 0
    def color(x, y):
        near, far = min(x, y) - margin, size - max(x, y) - margin
        if near < 0 or far <= 0:
            return ring
        return lower if far <= edge else upper if near < edge else fill
    return picture(size, size, color)

def mark(image, *points, thickness=1.9):
    """Copies an image and draws a line on it through points given in 13ths of its size."""
    size = image.width()
    unit = size / 13
    def distance(x, y, start, end):
        dx, dy = end[0] - start[0], end[1] - start[1]
        along = ((x - start[0]) * dx + (y - start[1]) * dy) / (dx * dx + dy * dy)
        along = max(0, min(1, along))
        return ((x - start[0] - along * dx) ** 2 + (y - start[1] - along * dy) ** 2) ** 0.5
    def color(x, y):
        away = min(distance((x + 0.5) / unit, (y + 0.5) / unit, *line) for line in zip(points, points[1:]))
        back = "#%02x%02x%02x" % image.get(x, y)
        return mix(back, TEXT, max(0, min(1, (thickness / 2 - away) * unit + 0.5)))
    return picture(size, size, color)

def apply(root):
    global scale, edge
    scale = root.winfo_fpixels("1i") / 96
    edge = max(1, round(scale - 0.2))
    for name in ("TkDefaultFont", "TkTextFont"):
        font.nametofont(name, root).configure(family="Tahoma", size=9)

    style = ttk.Style(root)
    style.theme_create("green", parent="default")
    style.theme_use("green")
    style.configure(".", background=OLIVE, foreground=TEXT, font="TkDefaultFont", borderwidth=0)
    style.configure("Note.TLabel", foreground=NOTE)

    raised, pressed = bevel(OLIVE, LIGHT, DARK, ring=OLIVE), bevel(OLIVE, DARK, LIGHT, ring=OLIVE)
    focused = bevel(OLIVE, LIGHT, DARK, ring=BRASS)
    style.element_create("Skin.button", "image", raised, ("pressed", "!disabled", pressed), ("focus", focused),
                         border=2 * edge, sticky="nsew")
    style.layout("TButton", [("Skin.button", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    style.configure("TButton", anchor="w", width=-10, padding=(px(8), px(3), px(8), px(4)))

    style.element_create("Skin.well", "image", bevel(MOSS, DARK, LIGHT, size=64), border=edge, sticky="nsew",
                         width=px(16), height=px(16))
    style.layout("Well.TFrame", [("Skin.well", {"sticky": "nsew"})])
    style.layout("TEntry", [("Skin.well", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
    style.configure("TEntry", padding=(px(5), px(3), px(5), px(4)), insertcolor=TEXT, insertwidth=edge,
                    selectbackground=MUSTARD, selectforeground=WHITE, selectborderwidth=0)

    box = bevel(MOSS, DARK, LIGHT, size=13)
    style.element_create("Skin.box", "image", box, ("selected", mark(box, (3.6, 6.4), (5.7, 8.7), (9.7, 4))),
                         width=px(20), sticky="w")
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nsew", "children": [
        ("Skin.box", {"side": "left"}),
        ("Checkbutton.focus", {"side": "left", "children": [("Checkbutton.label", {"sticky": "nsew"})]})]})])
    style.configure("TCheckbutton", focuscolor=OLIVE, focusthickness=edge, padding=(0, px(2)))
    style.map("TCheckbutton", focuscolor=[("focus", BRASS)])
    style.map(".", foreground=[("disabled", FADED)])
    for name in ("TButton", "TCheckbutton"):
        style.map(name, foreground=[("disabled", FADED), ("active", WHITE)])

    raised, pressed = bevel(OLIVE, LIGHT, DARK, size=16), bevel(OLIVE, DARK, LIGHT, size=16)
    for name, points in (("up", [(4, 7.6), (6.5, 5.1), (9, 7.6)]), ("down", [(4, 5.4), (6.5, 7.9), (9, 5.4)])):
        style.element_create(f"Skin.{name}arrow", "image", mark(raised, *points, thickness=1.4),
                             ("pressed", mark(pressed, *points, thickness=1.4)))
    style.element_create("Skin.thumb", "image", raised, border=edge, sticky="nsew")
    style.element_create("Skin.trough", "image", picture(px(16), px(16), lambda x, y: TROUGH), sticky="nsew")
    style.layout("Vertical.TScrollbar", [("Skin.trough", {"sticky": "nsew", "children": [
        ("Skin.uparrow", {"side": "top"}), ("Skin.downarrow", {"side": "bottom"}),
        ("Skin.thumb", {"expand": True, "sticky": "nsew"})]})])

    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
    style.configure("Treeview", background=MOSS, fieldbackground=MOSS, rowheight=px(20))
    style.map("Treeview", background=[("selected", "focus", MUSTARD), ("selected", DARK)],
              foreground=[("selected", WHITE)])
    # Tk adds 4 pixels itself.
    style.configure("Cell", padding=(px(5) + edge - 4, 0))
    style.element_create("Skin.heading", "image", bevel(OLIVE, LIGHT, DARK), border=edge, sticky="nsew",
                         width=px(16), height=px(16))
    style.layout("Heading", [("Skin.heading", {"sticky": "nsew", "children": [
        ("Treeheading.padding", {"sticky": "nsew", "children": [("Treeheading.text", {"sticky": "w"})]})]})])
    style.configure("Heading", padding=(px(5), px(2), px(5), px(3)))

def title_bar(window):
    """Makes the title bar dark, on Windows 11 also green."""
    window.update_idletasks()
    handle = int(window.frame(), 16)
    for attribute, value in ((20, 1), (35, 0x44584C), (36, 0xD3DED8)):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(ctypes.c_int(value)), 4)
