"""Colours and ttk styles of the program: a dark theme with warm colours and a light theme, switchable while the program runs.

Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

`apply(root, name)` sets the styles of all ttk widgets and returns the palette (a dict) for the few widgets that are not ttk
(the log, the printer strip, menus). The names of the styles are the ones used by app.py:
TButton, Green.TButton, Red.TButton, Tool.TButton (a small button that looks like a text link), Dim.TLabel, Link.TLabel (a clickable web address), Status.TLabel, Panel.TFrame.
"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

DEFAULT_THEME = "dark"

PALETTES = {
    "dark": dict(bg="#292420", panel="#322c26", field="#1d1916", fg="#e8dfd3", dim="#a3978a", border="#4b423a",
                 button="#3c342d", hover="#4a4037", press="#2f2924", accent="#e0914a", select="#5b4128",
                 green="#4a9a5a", green_hover="#5bb06b", red="#c2513f", red_hover="#d4644f",
                 paper="#f2e9cc", paper_fg="#2b2a24", paper_border="#6b5f45", log_fg="#e2d8ca"),
    "light": dict(bg="#e9dfcd", panel="#f2ead9", field="#fbf6ea", fg="#2f2822", dim="#7d6f60", border="#cbbca3",
                  button="#e0d3bb", hover="#d6c7ac", press="#cbbb9d", accent="#c0701f", select="#eccb9c",
                  green="#3f8f50", green_hover="#4ea661", red="#b84a38", red_hover="#c85c49",
                  paper="#fbf3d6", paper_fg="#2b2a24", paper_border="#cdbf98", log_fg="#2f2822"),
}

current = dict(PALETTES[DEFAULT_THEME])      # the palette in use (for the tooltips)


def theme_name(value):
    """`value` if it names a theme, else the default."""
    return value if value in PALETTES else DEFAULT_THEME


def apply(root, name):
    """Sets the ttk styles of `root` for the theme `name` and returns the palette. Can be called again to switch the theme."""
    c = PALETTES[theme_name(name)]
    current.clear()
    current.update(c)
    for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkFixedFont"):
        tkfont.nametofont(font_name).configure(size=10)
    root.configure(background=c["bg"])
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", background=c["bg"], foreground=c["fg"], bordercolor=c["border"], lightcolor=c["bg"],
                    darkcolor=c["bg"], troughcolor=c["field"], focuscolor=c["accent"], insertcolor=c["fg"])
    style.configure("TFrame", background=c["bg"])
    style.configure("Panel.TFrame", background=c["panel"])
    style.configure("TLabel", background=c["bg"], foreground=c["fg"])
    style.map("TLabel", background=[("disabled", c["bg"])], foreground=[("disabled", c["dim"])])
    style.configure("Dim.TLabel", foreground=c["dim"])
    style.configure("Link.TLabel", foreground=c["accent"])
    style.configure("Status.TLabel", background=c["panel"], foreground=c["dim"])
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"], lightcolor=c["border"],
                    darkcolor=c["border"], relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["dim"])

    def flat_button(style_name, normal, hover, press, foreground, padding=(10, 3)):
        # width=0: the clam theme would force a minimum of 11 characters for every button
        style.configure(style_name, background=normal, foreground=foreground, bordercolor=normal, lightcolor=normal,
                        darkcolor=normal, relief="flat", padding=padding, focusthickness=0, width=0)
        style.map(style_name, background=[("disabled", c["panel"]), ("pressed", press), ("active", hover)],
                  foreground=[("disabled", c["dim"])], bordercolor=[("disabled", c["panel"]), ("active", hover)],
                  lightcolor=[("pressed", press), ("active", hover)], darkcolor=[("pressed", press), ("active", hover)])

    flat_button("TButton", c["button"], c["hover"], c["press"], c["fg"])
    flat_button("Tool.TButton", c["bg"], c["hover"], c["press"], c["dim"], padding=(7, 1))
    flat_button("Green.TButton", c["green"], c["green_hover"], c["green"], "#ffffff")
    flat_button("Red.TButton", c["red"], c["red_hover"], c["red"], "#ffffff")
    style.configure("TMenubutton", background=c["button"], foreground=c["fg"], bordercolor=c["button"],
                    arrowcolor=c["fg"], padding=(10, 3), relief="flat", width=0)
    style.map("TMenubutton", background=[("active", c["hover"])])
    style.configure("TCombobox", fieldbackground=c["field"], background=c["button"], foreground=c["fg"],
                    arrowcolor=c["fg"], bordercolor=c["border"], lightcolor=c["field"], darkcolor=c["field"],
                    selectbackground=c["field"], selectforeground=c["fg"], padding=(4, 3))
    style.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["fg"])],
              selectbackground=[("readonly", c["field"])], selectforeground=[("readonly", c["fg"])],
              bordercolor=[("focus", c["accent"])])
    style.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"], bordercolor=c["border"],
                    lightcolor=c["field"], darkcolor=c["field"], padding=(4, 3))
    style.map("TEntry", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["dim"])])
    style.configure("TCheckbutton", background=c["bg"], foreground=c["fg"], indicatorbackground=c["field"],
                    indicatorforeground=c["accent"])
    style.configure("TScrollbar", background=c["button"], troughcolor=c["bg"], bordercolor=c["bg"],
                    lightcolor=c["button"], darkcolor=c["button"], arrowcolor=c["dim"], gripcount=0)
    style.map("TScrollbar", background=[("active", c["hover"])])
    style.configure("TPanedwindow", background=c["bg"])
    style.configure("Sash", sashthickness=8, gripcount=0, background=c["bg"], lightcolor=c["bg"], darkcolor=c["bg"],
                    bordercolor=c["bg"])
    style.configure("TSeparator", background=c["border"])
    # Widgets that are created later and are not ttk widgets (windows, the lists of combo boxes, menus, the list of Tk's file dialog)
    for pattern, value in (("*Toplevel.background", c["bg"]), ("*Listbox.background", c["field"]),
                           ("*Listbox.foreground", c["fg"]), ("*Listbox.selectBackground", c["select"]),
                           ("*Listbox.selectForeground", c["fg"]), ("*Menu.background", c["panel"]),
                           ("*Menu.foreground", c["fg"]), ("*Menu.activeBackground", c["select"]),
                           ("*Menu.activeForeground", c["fg"]), ("*Menu.selectColor", c["accent"]),
                           ("*TCombobox*Listbox.background", c["field"]), ("*TCombobox*Listbox.foreground", c["fg"]),
                           ("*TCombobox*Listbox.selectBackground", c["select"]),
                           ("*TCombobox*Listbox.selectForeground", c["fg"])):
        root.option_add(pattern, value)
    return c


def recolor_menu(menu, c):
    """Colours of a menu that already exists (the option database only reaches new ones)."""
    menu.configure(background=c["panel"], foreground=c["fg"], activebackground=c["select"], activeforeground=c["fg"],
                   selectcolor=c["accent"], borderwidth=1, relief="flat")


def recolor_text(widget, c, paper=False):
    """Colours of a Text widget: the log (paper=False) or the paper strip of the printer."""
    if paper:
        widget.configure(background=c["paper"], foreground=c["paper_fg"], insertbackground=c["paper_fg"],
                         highlightbackground=c["paper_border"], highlightcolor=c["paper_border"])
    else:
        widget.configure(background=c["field"], foreground=c["log_fg"], insertbackground=c["fg"], selectbackground=c["select"],
                         selectforeground=c["fg"], highlightbackground=c["border"], highlightcolor=c["accent"])


def recolor_comboboxes(widget, c):
    """The drop-down lists of the combo boxes below `widget` keep their colours from the time they were created; set them again."""
    for child in widget.winfo_children():
        if child.winfo_class() == "TCombobox":
            try:
                popdown = child.tk.call("ttk::combobox::PopdownWindow", str(child))
                child.tk.call(f"{popdown}.f.l", "configure", "-background", c["field"], "-foreground", c["fg"],
                              "-selectbackground", c["select"], "-selectforeground", c["fg"])
            except tk.TclError:
                pass
        recolor_comboboxes(child, c)


class Tooltip:
    """A small hint that appears when the mouse rests on a widget."""

    def __init__(self, widget, text, delay=600):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.window = None
        self.after_id = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def schedule(self, _event=None):
        self.hide()
        self.after_id = self.widget.after(self.delay, self.show)

    def show(self):
        self.after_id = None
        if self.window is not None or not self.widget.winfo_exists():
            return
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        self.window.configure(background=current["border"])
        tk.Label(self.window, text=self.text, background=current["panel"], foreground=current["fg"], padx=8, pady=4,
                 borderwidth=0).pack(padx=1, pady=1)
        self.window.wm_geometry(f"+{self.widget.winfo_rootx() + 8}+{self.widget.winfo_rooty() + self.widget.winfo_height() + 6}")

    def hide(self, _event=None):
        if self.after_id is not None:
            self.widget.after_cancel(self.after_id)
            self.after_id = None
        if self.window is not None:
            self.window.destroy()
            self.window = None
