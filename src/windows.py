import os
import queue
import re
import threading
import time
import tkinter
import unicodedata
from tkinter import ttk
from types import SimpleNamespace

import gevent

import config
import countries
import history
import skin
import tray
import updates
from skin import px

requests = queue.SimpleQueue()
root = login = main_window = settings = None
status = SimpleNamespace(text="Connecting...", connected=False, account="", newest="")
RESULTS = {"rejected": "Rejected", "blocked": "Blocked", "unblocked": "Unblocked", "declined": "Trade declined"}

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

def start(**functions):
    """The functions let the windows change something in the program."""
    global program
    program = SimpleNamespace(**functions)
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
    def __init__(self, title=""):
        self.top = tkinter.Toplevel(root, bg=skin.OLIVE)
        self.top.withdraw()
        self.top.title(f"{title} - {tray.TITLE}" if title else tray.TITLE)
        self.top.resizable(False, False)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda event: self.close())
        self.body = ttk.Frame(self.top)
        self.body.pack(fill="both", expand=True, padx=px(16), pady=px(14))
        self.placed = False

    def show(self, over=None):
        if not self.placed:
            self.placed = True
            skin.title_bar(self.top)
            width, height = self.top.winfo_reqwidth(), self.top.winfo_reqheight()
            left = (self.top.winfo_screenwidth() - width) // 2
            above = (self.top.winfo_screenheight() - height) // 3
            if over:
                left = over.winfo_rootx() + (over.winfo_width() - width) // 2
                above = over.winfo_rooty() + (over.winfo_height() - height) // 3
            # Without a size the scrollbar would make the main window wider.
            size = f"{width}x{height}" if self.top.resizable()[0] else ""
            self.top.geometry(f"{size}+{left}+{above}")
        self.top.deiconify()
        self.top.focus_force()

    def close(self):
        self.top.destroy()

class Login(Window):
    """The main thread asks and waits for answers, the window itself lives in its own thread."""

    def __init__(self, username):
        global login
        login = self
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

class Question(Window):
    """A short text over the main window, with a second button when there is something to decide."""

    def __init__(self, text, button=None, action=None):
        super().__init__()
        ttk.Label(self.body, text=text, wraplength=px(330)).pack(anchor="w", pady=(0, px(14)))
        first = ttk.Button(self.body, text="Cancel" if action else "OK", command=self.close)
        first.pack(side="right")
        if action:
            ttk.Button(self.body, text=button, command=lambda: (self.close(), action())).pack(side="right", padx=px(6))
        over = main_window.top if main_window and main_window.seen is not None else None
        if over:
            self.top.transient(over)
        self.show(over)
        self.top.grab_set()
        first.focus()

class Main(Window):
    def __init__(self):
        super().__init__()
        self.top.resizable(True, True)
        self.top.unbind("<Escape>")
        self.seen = None

        line = ttk.Frame(self.body)
        line.pack(fill="x", pady=(0, px(8)))
        self.status = ttk.Label(line)
        self.status.pack(side="left")
        self.search = ttk.Entry(line, width=22)
        self.search.pack(side="right")
        self.search.bind("<KeyRelease>", self.search_changed)
        self.search.bind("<Escape>", lambda event: self.search.delete(0, "end"))
        self.top.bind("<Control-f>", lambda event: self.search.focus())
        ttk.Label(line, text="Search").pack(side="right", padx=px(6))

        line = ttk.Frame(self.body)
        line.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.totals = ttk.Label(line, style="Note.TLabel")
        self.totals.pack(side="left")
        self.get_update = ttk.Button(line, command=lambda: os.startfile(updates.PAGE))
        line = ttk.Frame(self.body)
        line.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.actions = [ttk.Button(line, width=12, command=command)
                        for command in (self.open_profile, self.allow, self.block, self.delete)]
        for button in self.actions:
            button.pack(side="left", padx=(0, px(6)))
        ttk.Button(line, text="Settings", command=open_settings).pack(side="right")

        columns = ("name", "Name", 230), ("country", "Country", 140), ("time", "Invited", 100), ("result", "Result", 110)
        frame, self.list = scrolled(self.body, ttk.Treeview, columns=[column for column, _, _ in columns],
                                    show="headings", selectmode="extended", height=12)
        frame.pack(fill="both", expand=True)
        # The Tab key goes on to the buttons from the list.
        line.lift()
        self.get_update.master.lift()
        for column, text, width in columns:
            self.list.heading(column, text=text, anchor="w")
            self.list.column(column, width=px(width), minwidth=px(60), stretch=column == "name")
        self.empty = ttk.Label(self.list, background=skin.MOSS)
        self.menu = tkinter.Menu(self.top, tearoff=False, **skin.MENU)

        self.list.bind("<<TreeviewSelect>>", lambda event: self.update_actions())
        self.list.bind("<Double-1>", lambda event: self.list.identify_row(event.y) and self.open_profile())
        self.list.bind("<Return>", lambda event: self.open_profile())
        self.list.bind("<Delete>", lambda event: self.delete())
        self.list.bind("<Control-a>", lambda event: self.list.selection_set(self.list.get_children()))
        self.list.bind("<Button-3>", self.show_menu)
        self.top.update_idletasks()
        self.top.minsize(self.top.winfo_reqwidth(), px(240))

    def show(self):
        super().show()
        if self.seen is None:
            self.list.focus_set()
            self.refresh()

    def close(self):
        """The program keeps running, its icon opens the window again."""
        self.top.after_cancel(self.next_refresh)
        self.seen = None
        self.top.withdraw()

    def refresh(self):
        self.next_refresh = self.top.after(500, self.refresh)
        try:
            state = os.stat(history.FILE)
            now = state.st_mtime_ns, state.st_size
        except OSError:
            now = 0, 0
        if now != self.seen:
            self.seen = now
            self.entries = history.read()
            self.blocked = history.blocked(self.entries)
            self.fill()
        self.show_status()

    def search_changed(self, event=None):
        if self.search.get() != self.searched:
            self.fill()

    def fill(self):
        """Shows the newest entries that fit the search."""
        selected, top = self.list.selection(), self.list.yview()[0]
        self.searched = self.search.get()
        words = simplify(self.searched).split()
        found = []
        for number, (when, result, who, country, name) in enumerate(self.entries):
            values = name, countries.NAMES.get(country, country), short_time(when), RESULTS.get(result, result)
            text = simplify(" ".join((*values, str(who))))
            if all(word in text for word in words):
                found.append((number, values))

        self.list.delete(*self.list.get_children())
        for number, values in found[-1000:]:
            # The numbers do not change when new invites are added to the end of the file.
            self.list.insert("", 0, iid=number, values=values)
        selected = [number for number in selected if self.list.exists(number)]
        self.list.selection_set(selected)
        # The arrow keys start from here.
        self.list.focus((selected or self.list.get_children() or ("",))[0])
        self.list.yview_moveto(top)

        results = [result for _, result, _, _, _ in self.entries]
        totals = f"{results.count('rejected')} rejected, {len(self.blocked)} blocked"
        trades = results.count("declined")
        if trades:
            totals += f", {trades} trade{'s' if trades > 1 else ''} declined"
        self.totals.configure(text=f"{len(found)} found" if words else totals)
        self.empty.configure(text="Nothing found." if self.entries else "Nobody has invited you yet.")
        if found:
            self.empty.place_forget()
        else:
            self.empty.place(x=px(5) + skin.edge, y=px(26))

    def show_status(self):
        self.status.configure(text=status.text, foreground=skin.BRASS if status.connected else skin.TEXT)
        if status.newest:
            self.get_update.configure(text=f"Get version {status.newest}")
            self.get_update.pack(side="right")
        self.update_actions()

    def person(self):
        """Returns the SteamID64, country and name in the selected line, nobody if there are several."""
        selected = self.list.selection()
        return self.entries[int(selected[0])][2:] if len(selected) == 1 else (None, "", "")

    def update_actions(self):
        who, _, _ = self.person()
        self.allowed = who and who in map(config.steam_id, config.load()["allowed"])
        texts = ("Open profile", "Reject again" if self.allowed else "Never reject",
                 "Unblock" if who in self.blocked else "Block", "Delete")
        for button, text, possible in zip(self.actions, texts, (who, who, who and status.connected,
                                                                self.list.selection())):
            button.configure(text=text)
            button.state(["!disabled" if possible else "disabled"])

    def show_menu(self, event):
        line = self.list.identify_row(event.y)
        if line:
            if line not in self.list.selection():
                self.list.selection_set(line)
            self.update_actions()
            self.menu.delete(0, "end")
            for button in self.actions:
                self.menu.add_command(label=button.cget("text"), command=button.invoke,
                                      state="disabled" if button.instate(["disabled"]) else "normal")
            self.menu.tk_popup(event.x_root, event.y_root)

    def open_profile(self):
        who, _, _ = self.person()
        if who:
            os.startfile(f"https://steamcommunity.com/profiles/{who}")

    def allow(self):
        who, _, name = self.person()
        people = [person for person in config.load()["allowed"] if config.steam_id(person) != who]
        if not self.allowed:
            people.append(" ".join(f"{who} {name}".replace(",", " ").split()))
        try:
            config.save(allowed=people)
        except OSError as e:
            show_problem(f"Could not write config.txt: {e.strerror}")
        program.save()
        self.update_actions()

    def block(self):
        who, country, name = self.person()
        program.set_blocked(who, country, name, who not in self.blocked)

    def delete(self):
        entries = [self.entries[int(number)] for number in self.list.selection()]
        if entries:
            text = "Delete this entry" if len(entries) == 1 else f"Delete these {len(entries)} entries"
            text += " from the list? This cannot be undone."
            if any(who in self.blocked for _, _, who, _, _ in entries):
                text += " Blocked people stay blocked on Steam."
            Question(text, "Delete", lambda: self.really_delete(entries))

    def really_delete(self, entries):
        try:
            history.delete(entries)
        except OSError as e:
            show_problem(f"Could not write invites.log: {e.strerror}")
        self.list.selection_set([])

class Settings(Window):
    def __init__(self):
        super().__init__("Settings")
        self.values = config.load()
        self.note = dict(style="Note.TLabel", wraplength=px(430))
        self.tabs = ttk.Notebook(self.body)
        self.tabs.pack(fill="both", expand=True)
        for title, build in (("General", self.build_general), ("Who to reject", self.build_rejections),
                             ("Trades", self.build_trades)):
            page = ttk.Frame(self.tabs, padding=px(14))
            self.tabs.add(page, text=title)
            build(page)

        line = ttk.Frame(self.body)
        line.pack(fill="x", pady=(px(12), 0))
        ttk.Button(line, text="Cancel", command=self.close).pack(side="right")
        ttk.Button(line, text="Save", command=self.save).pack(side="right", padx=px(6))
        ttk.Label(line, text=f"Version {updates.VERSION}", style="Note.TLabel").pack(side="left")
        self.show()

    def build_general(self, page):
        if status.account:
            line = ttk.Frame(page)
            line.pack(fill="x", pady=(0, px(14)))
            ttk.Label(line, text=f"Logged in as {status.account}").pack(side="left")
            ttk.Button(line, text="Log out", command=self.log_out).pack(side="right")

        ttk.Label(page, text="Message to people who invite you").pack(anchor="w")
        self.message = ttk.Entry(page, width=60)
        self.message.insert(0, self.values["message"])
        self.message.pack(fill="x", pady=(px(4), px(5)))
        ttk.Label(page, text="{name} becomes their name. Steam only delivers messages to friends, so people are "
                  "accepted for a moment and removed right after. Leave it empty to reject them without accepting.",
                  **self.note).pack(anchor="w", pady=(0, px(12)))

        line = ttk.Frame(page)
        line.pack(anchor="w")
        self.check(line, "Block someone after", "block", self.values["block_after"], self.switch_limit).pack(side="left")
        self.limit = self.number(line, self.values["block_after"] or 3)
        self.limit.pack(side="left", padx=px(6))
        ttk.Label(line, text="invites").pack(side="left")
        self.switch_limit()
        self.check(page, "Show me as online while the program is running", "online",
                   self.values["online"]).pack(anchor="w")
        self.check(page, "Show a notification when someone is rejected", "notify",
                   self.values["notify"]).pack(anchor="w", pady=(px(2), 0))
        self.check(page, "Tell me when a new version is out", "updates",
                   self.values["updates"]).pack(anchor="w", pady=(px(2), 0))
        self.autostart = tray.starts_with_windows()
        self.check(page, "Start with Windows", "autostart", self.autostart).pack(anchor="w", pady=(px(2), px(14)))

        ttk.Label(page, text="Never reject these people").pack(anchor="w")
        frame, self.people = scrolled(page, tkinter.Text, width=1, height=5, wrap="none", undo=True,
                                      padx=px(5), pady=px(4), **skin.TEXT_BOX)
        self.people.insert("1.0", "\n".join(self.values["allowed"]))
        self.people.bind("<Tab>", self.leave_people)
        frame.pack(fill="x", pady=(px(4), px(5)))
        self.problem = ttk.Label(page, text="Write one SteamID64 or steamcommunity.com/profiles link on each line.",
                                 **self.note)
        self.problem.pack(anchor="w")

    def build_rejections(self, page):
        self.chosen, _ = countries.parse(self.values["countries"])
        root.setvar("reject_from", self.values["reject_from"])
        ttk.Label(page, text="Reject invites from").pack(anchor="w", pady=(0, px(2)))
        for value, text in (("everyone", "Everyone"), ("chosen", "Only the accounts and countries ticked below"),
                            ("others", "Everyone except the countries ticked below")):
            ttk.Radiobutton(page, text=text, value=value, variable="reject_from",
                            command=self.show_rejections).pack(anchor="w")

        ttk.Label(page, text="Accounts").pack(anchor="w", pady=(px(10), px(2)))
        line = ttk.Frame(page)
        line.pack(anchor="w")
        self.accounts = [self.check(line, text, kind, kind in self.values["accounts"]) for kind, text in (
            ("vac", "Banned by VAC"), ("private", "Private profile"))]
        level = ttk.Frame(line)
        self.accounts.append(self.check(level, "Steam level below", "level", self.values["min_level"],
                                        self.show_rejections))
        self.accounts[-1].pack(side="left")
        self.level = self.number(level, self.values["min_level"] or 5)
        self.level.pack(side="left", padx=px(6))
        for place, widget in enumerate((*self.accounts[:-1], level)):
            widget.grid(row=place // 2, column=place % 2, sticky="w", padx=(0, px(20)))

        ttk.Label(page, text="Countries").pack(anchor="w", pady=(px(8), 0))
        frame, self.tree = scrolled(page, ttk.Treeview, show="tree", selectmode="browse", height=1)
        frame.pack(fill="both", expand=True, pady=(px(4), px(5)))
        for region, names in countries.REGIONS.items():
            some = 0 < len(self.chosen & names.keys()) < len(names)
            self.tree.insert("", "end", iid=region, text=region, open=some)
            for code, name in names.items():
                self.tree.insert(region, "end", iid=code, text=name)
        self.tree.bind("<Button-1>", self.click_country)
        self.tree.bind("<Double-1>", self.double_click_country)
        self.tree.bind("<space>", lambda event: self.tick(self.tree.focus()))
        self.hint = ttk.Label(page, text="Ticked accounts are rejected from every country. Once a country is ticked, "
                              "people who do not show theirs on Steam are rejected too.", **self.note)
        self.hint.pack(anchor="w")
        self.show_rejections()

    def build_trades(self, page):
        root.setvar("decline_trades", self.values["decline_trades"])
        ttk.Label(page, text="Decline trade offers and trade invites from").pack(anchor="w", pady=(0, px(2)))
        for value, text in (("nobody", "Nobody"), ("strangers", "People who are not my friends"),
                            ("everyone", "Everyone")):
            ttk.Radiobutton(page, text=text, value=value, variable="decline_trades").pack(anchor="w")
        ttk.Label(page, text="The program can only decline trades, it never accepts one. People you never reject are "
                  "left alone here too.", **self.note).pack(anchor="w", pady=(px(8), 0))

    def show_rejections(self):
        possible = root.getvar("reject_from") != "everyone"
        for widget in (*self.accounts, self.tree):
            widget.state(["!disabled" if possible else "disabled"])
        self.level.state(["!disabled" if possible and self.checked("level") else "disabled"])
        none, some, all_of_them = skin.boxes[possible]
        for region, names in countries.REGIONS.items():
            ticked = self.chosen & names.keys()
            self.tree.item(region, image=all_of_them if len(ticked) == len(names) else some if ticked else none)
            for code in names:
                self.tree.item(code, image=all_of_them if code in ticked else none)

    def click_country(self, event):
        on_box = self.tree.identify_element(event.x, event.y).endswith("image")
        if on_box:
            self.tick(self.tree.identify_row(event.y))
        return on_box

    def double_click_country(self, event):
        line = self.tree.identify_row(event.y)
        if self.click_country(event):
            # Tk would also open the region.
            return "break"
        if line not in countries.REGIONS:
            self.tick(line)
        return None

    def tick(self, line):
        if line and self.tree.instate(["!disabled"]):
            codes = set(countries.REGIONS.get(line, (line,)))
            self.chosen = self.chosen - codes if codes <= self.chosen else self.chosen | codes
            self.show_rejections()

    def check(self, parent, text, name, value, command=""):
        root.setvar(name, bool(value))
        return ttk.Checkbutton(parent, text=text, variable=name, command=command)

    def checked(self, name):
        return root.getboolean(root.getvar(name))

    def number(self, parent, value):
        digits = root.register(lambda text: re.fullmatch(r"\d{0,3}", text) is not None)
        field = ttk.Entry(parent, width=3, validate="key", validatecommand=(digits, "%P"))
        field.insert(0, value)
        return field

    def switch_limit(self):
        self.limit.state(["!disabled" if self.checked("block") else "disabled"])

    def leave_people(self, event):
        event.widget.tk_focusNext().focus()
        return "break"

    def complain(self, tab, label, text):
        self.tabs.select(tab)
        label.configure(text=text, foreground=skin.BRASS)

    def save(self):
        people = [" ".join(line.split()) for line in re.split("[,\n]", self.people.get("1.0", "end")) if line.strip()]
        wrong = next((person for person in people if not config.steam_id(person)), None)
        reject_from = root.getvar("reject_from")
        if wrong:
            self.complain(0, self.problem, f"'{wrong}' is not a SteamID64 or a steamcommunity.com/profiles link.")
            return
        accounts = [kind for kind in config.ACCOUNTS if self.checked(kind)]
        min_level = int(self.level.get() or 0) if self.checked("level") else 0
        if reject_from == "others" and not self.chosen:
            self.complain(1, self.hint, "Tick at least one country or region.")
            return
        if reject_from == "chosen" and not (self.chosen or accounts or min_level):
            self.complain(1, self.hint, "Tick at least one account or country.")
            return

        new = dict(message=self.message.get().strip(), allowed=people, online=self.checked("online"),
                   notify=self.checked("notify"), updates=self.checked("updates"),
                   decline_trades=root.getvar("decline_trades"),
                   block_after=int(self.limit.get() or 0) if self.checked("block") else 0,
                   reject_from=reject_from, countries=countries.shorten(self.chosen), accounts=accounts,
                   min_level=min_level)
        try:
            # The list may have been changed in the main window meanwhile.
            config.save(**{name: value for name, value in new.items() if value != self.values[name]})
        except OSError as e:
            self.complain(0, self.problem, f"Could not write config.txt: {e.strerror}")
            return
        if self.checked("autostart") != self.autostart:
            tray.toggle_autostart()
        self.close()
        program.save()

    def log_out(self):
        self.close()
        program.log_out()

def simplify(text):
    """Lets a search find names without typing their accents, the Turkish i without a dot counts as i."""
    text = unicodedata.normalize("NFKD", text.replace("\u0131", "i"))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()

def short_time(text):
    try:
        when = time.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text
    return time.strftime("%d %b %H:%M" if when.tm_year == time.localtime().tm_year else "%d %b %Y", when)

def open_main():
    global main_window
    if login and not login.closed:
        login.show()
        return
    main_window = main_window or Main()
    main_window.show()

def open_settings():
    global settings
    if settings and settings.top.winfo_exists():
        settings.show()
    else:
        settings = Settings()

def show_status(text, connected, account):
    status.text, status.connected, status.account = text, connected, account
    if main_window and main_window.seen is not None:
        main_window.show_status()

def show_update(version):
    status.newest = version
    if main_window and main_window.seen is not None:
        main_window.show_status()

def show_problem(text):
    Question(text)
