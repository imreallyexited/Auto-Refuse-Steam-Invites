import queue
import re
import threading
import tkinter
from tkinter import ttk

import gevent

import config
import skin
import tray
from skin import px

requests = queue.SimpleQueue()
root = settings = None

def run(function, *args):
    """Tk only allows one thread, everything about the windows has to go through here."""
    requests.put((function, args))

def handle_requests():
    root.after(50, handle_requests)
    while not requests.empty():
        function, args = requests.get()
        function(*args)

def main():
    global root
    root = tkinter.Tk()
    root.withdraw()
    root.iconbitmap(default=tray.ICON)
    root.bind_class("TButton", "<Return>", lambda event: event.widget.invoke())
    skin.apply(root)
    handle_requests()
    root.mainloop()

def start():
    threading.Thread(target=main, daemon=True).start()

def scrolled(parent, kind, **options):
    """Puts a text or a list into a sunken frame, the scrollbar only shows up when it is needed."""
    frame = ttk.Frame(parent, style="Well.TFrame", padding=skin.edge)
    widget = kind(frame, **options)
    bar = ttk.Scrollbar(frame, command=widget.yview)
    def scroll(first, last):
        bar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            bar.pack_forget()
        else:
            bar.pack(side="right", fill="y", before=widget)
    widget.configure(yscrollcommand=scroll)
    widget.pack(side="left", fill="both", expand=True)
    return frame, widget

class Window:
    def __init__(self, title):
        self.top = tkinter.Toplevel(root, bg=skin.OLIVE)
        self.top.withdraw()
        self.top.title(f"{title} - {tray.TITLE}")
        self.top.resizable(False, False)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda event: self.close())
        self.body = ttk.Frame(self.top)
        self.body.pack(fill="both", expand=True, padx=px(16), pady=px(14))

    def show(self):
        if self.top.state() == "withdrawn":
            skin.title_bar(self.top)
            left = (self.top.winfo_screenwidth() - self.top.winfo_reqwidth()) // 2
            above = (self.top.winfo_screenheight() - self.top.winfo_reqheight()) // 3
            self.top.geometry(f"+{left}+{above}")
        self.top.deiconify()
        self.top.focus_force()

    def close(self):
        self.top.destroy()

class Login(Window):
    """The main thread asks and waits for answers, the window itself lives in its own thread."""

    def __init__(self, username):
        self.accounts, self.codes, self.closed = queue.SimpleQueue(), queue.SimpleQueue(), False
        run(self.build, username)

    def build(self, username):
        super().__init__("Log in")
        self.body.columnconfigure(0, minsize=px(330))
        self.page = None

        self.account = ttk.Frame(self.body)
        self.account.columnconfigure(1, weight=1)
        self.fields = [ttk.Entry(self.account), ttk.Entry(self.account, show="*")]
        for row, (text, field) in enumerate(zip(("Account name", "Password"), self.fields)):
            ttk.Label(self.account, text=text).grid(row=row, column=0, sticky="w", padx=(0, px(12)))
            field.grid(row=row, column=1, sticky="ew", pady=px(3))
        self.fields[0].insert(0, username)

        self.guard = ttk.Frame(self.body)
        self.instructions = ttk.Label(self.guard, wraplength=px(330))
        self.instructions.pack(anchor="w", pady=(0, px(8)))
        self.code = ttk.Entry(self.guard, width=12)

        self.note = ttk.Label(self.body, wraplength=px(330))
        self.note.grid(row=1, sticky="w", pady=(px(8), px(14)))
        buttons = ttk.Frame(self.body)
        buttons.grid(row=2, sticky="e")
        self.button = ttk.Button(buttons, text="Log in", command=self.submit)
        self.button.pack(side="left", padx=px(6))
        ttk.Button(buttons, text="Cancel", command=self.close).pack(side="left")
        for field in (*self.fields, self.code):
            field.bind("<Return>", lambda event: self.submit())

    def submit(self):
        fields = self.fields if self.page == self.account else [self.code]
        answer = [field.get() for field in fields]
        empty = next((field for field, text in zip(fields, answer) if not text.strip()), None)
        if empty:
            empty.focus()
        elif self.button.instate(["!disabled"]):
            fields[-1].delete(0, "end")
            self.button.state(["disabled"])
            self.note.configure(text="Asking Steam...", foreground=skin.TEXT)
            (self.accounts if self.page == self.account else self.codes).put(answer)

    def close(self):
        self.closed = True
        super().close()

    def turn_to(self, page, field, note="", problem="", can_answer=True):
        self.note.configure(text=problem or note, foreground=skin.BRASS if problem else skin.TEXT)
        self.button.state(["!disabled" if can_answer else "disabled"])
        if self.page not in (None, page):
            self.page.grid_remove()
        self.page = page
        page.grid(row=0, sticky="ew")
        self.show()
        field.focus()

    def change(self, function):
        run(lambda: self.closed or function())

    def ask_account(self, problem=""):
        self.change(lambda: self.turn_to(self.account, self.fields[1 if self.fields[0].get() else 0],
                                         "The password is sent to Steam and never saved.", problem))
        while not self.closed and self.accounts.empty():
            gevent.sleep(0.1)
        return None if self.closed else self.accounts.get()

    def ask_code(self, instructions, can_answer=True):
        while not self.codes.empty():
            self.codes.get()
        def change():
            self.instructions.configure(text=instructions)
            if can_answer:
                self.code.pack(anchor="w")
            self.turn_to(self.guard, self.code, can_answer=can_answer)
        self.change(change)

    def refuse_code(self, problem):
        self.change(lambda: self.turn_to(self.guard, self.code, problem=problem))

class Settings(Window):
    def __init__(self, account, on_save, on_log_out):
        super().__init__("Settings")
        self.on_save, self.on_log_out = on_save, on_log_out
        values = config.load()
        body, note = self.body, dict(style="Note.TLabel", wraplength=px(430))

        if account:
            line = ttk.Frame(body)
            line.pack(fill="x", pady=(0, px(14)))
            ttk.Label(line, text=f"Logged in as {account}").pack(side="left")
            ttk.Button(line, text="Log out", command=self.log_out).pack(side="right")

        ttk.Label(body, text="Message to people who invite you").pack(anchor="w")
        self.message = ttk.Entry(body, width=60)
        self.message.insert(0, values["message"])
        self.message.pack(fill="x", pady=(px(4), px(5)))
        ttk.Label(body, text="{name} becomes their name. Steam only delivers messages to friends, so people are accepted "
                  "for a moment and removed right after. Leave it empty to reject them without accepting.",
                  **note).pack(anchor="w", pady=(0, px(12)))

        line = ttk.Frame(body)
        line.pack(anchor="w")
        self.check(line, "Block someone after", "block", values["block_after"], self.switch_limit).pack(side="left")
        digits = root.register(lambda text: re.fullmatch(r"\d{0,3}", text) is not None)
        self.limit = ttk.Entry(line, width=3, validate="key", validatecommand=(digits, "%P"))
        self.limit.insert(0, values["block_after"] or 3)
        self.limit.pack(side="left", padx=px(6))
        ttk.Label(line, text="invites").pack(side="left")
        self.switch_limit()
        self.check(body, "Show me as online while the program is running", "online", values["online"]).pack(anchor="w")
        self.autostart = tray.starts_with_windows()
        self.check(body, "Start with Windows", "autostart", self.autostart).pack(anchor="w", pady=(px(2), px(14)))

        ttk.Label(body, text="Never reject these people").pack(anchor="w")
        frame, self.people = scrolled(body, tkinter.Text, width=1, height=5, wrap="none", undo=True,
                                      padx=px(5), pady=px(4), **skin.TEXT_BOX)
        self.people.insert("1.0", "\n".join(values["allowed"]))
        self.people.bind("<Tab>", self.leave_people)
        frame.pack(fill="x", pady=(px(4), px(5)))
        self.problem = ttk.Label(body, text="Write one SteamID64 or steamcommunity.com/profiles link on each line.",
                                 **note)
        self.problem.pack(anchor="w", pady=(0, px(14)))

        ttk.Button(body, text="Cancel", command=self.close).pack(side="right")
        ttk.Button(body, text="Save", command=self.save).pack(side="right", padx=px(6))
        self.show()

    def check(self, parent, text, name, value, command=""):
        root.setvar(name, bool(value))
        return ttk.Checkbutton(parent, text=text, variable=name, command=command)

    def checked(self, name):
        return root.getboolean(root.getvar(name))

    def switch_limit(self):
        self.limit.state(["!disabled" if self.checked("block") else "disabled"])

    def leave_people(self, event):
        event.widget.tk_focusNext().focus()
        return "break"

    def save(self):
        people = [" ".join(line.split()) for line in re.split("[,\n]", self.people.get("1.0", "end")) if line.strip()]
        wrong = next((person for person in people if not config.steam_id(person)), None)
        if wrong:
            self.problem.configure(text=f"'{wrong}' is not a SteamID64 or a steamcommunity.com/profiles link.",
                                   foreground=skin.BRASS)
            return
        try:
            config.save(message=self.message.get().strip(), allowed=people, online=self.checked("online"),
                        block_after=int(self.limit.get() or 0) if self.checked("block") else 0)
        except OSError as e:
            self.problem.configure(text=f"Could not write config.txt: {e.strerror}", foreground=skin.BRASS)
            return
        if self.checked("autostart") != self.autostart:
            tray.toggle_autostart()
        self.close()
        self.on_save()

    def log_out(self):
        self.close()
        self.on_log_out()

def open_settings(*args):
    global settings
    if settings and settings.top.winfo_exists():
        settings.show()
    else:
        settings = Settings(*args)
