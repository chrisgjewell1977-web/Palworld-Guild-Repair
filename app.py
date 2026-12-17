"""Windows desktop app for automatic repair of local Steam worlds."""
import ctypes
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import automatic
import codec
import worlds

VERSION = "1.0.0"
TITLE = "Palworld Guild Repair"
INK = "#142f34"
GREEN = "#11624f"
BG = "#f2f6f4"


class Window:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.timer = None
        self.results = []
        self.queue = queue.Queue()
        self.paths = []
        root.title(f"{TITLE}   {VERSION}")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.option_add("*Font", "{Segoe UI} 10")
        header = tk.Frame(root, bg=INK, padx=26, pady=18)
        header.pack(fill="x")
        tk.Label(header, text=TITLE, font=("Segoe UI", 18, "bold"), bg=INK,
                 fg="white").pack(anchor="w")
        tk.Label(header, text="Steam  /  Single player     •     Monitoring Stand work preferences",
                 bg=INK, fg="#bfe5d6").pack(anchor="w")
        body = tk.Frame(root, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)
        self.status = tk.Label(body, font=("Segoe UI", 12, "bold"), fg=INK, bg=BG,
                               text="Finding your Steam worlds…", anchor="w", justify="left",
                               wraplength=round(430 * root.winfo_fpixels("1p")))
        self.status.pack(fill="x")
        self.choice = ttk.Combobox(body, state="readonly", width=53)
        self.choice.bind("<<ComboboxSelected>>", self.selected)
        self.log = ScrolledText(body, width=68, height=12, wrap="word", font=("Segoe UI", 10),
                                padx=14, pady=12, bg="white", fg=INK, relief="flat", spacing3=4)
        self.log.pack(fill="both", expand=True, pady=12)
        self.progress = ttk.Progressbar(body, mode="indeterminate")
        self.progress.pack(fill="x")
        actions = tk.Frame(body, bg=BG)
        actions.pack(fill="x", pady=(14, 0))
        self.start = tk.Button(actions, text="Repair now", command=self.run, bg=GREEN,
                               fg="white", activebackground=INK, activeforeground="white",
                               disabledforeground="#c8dcd5", relief="flat", padx=17, pady=6,
                               font=("Segoe UI", 10, "bold"), state="disabled")
        self.start.pack(side="left")
        self.open_button = ttk.Button(actions, text="Open backups", command=self.open_backups,
                                      state="disabled")
        self.open_button.pack(side="left", padx=10, ipady=5)
        self.cancel = ttk.Button(actions, text="Cancel", command=self.close)
        self.cancel.pack(side="right", ipady=5)
        root.update_idletasks()
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
        root.after(100, self.discover)

    def display(self, text):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.config(state="disabled")

    def discover(self):
        try:
            self.groups = automatic.accounts()
        except Exception as exc:
            self.failure(str(exc))
            return
        if not self.groups:
            self.failure("No Steam worlds found. Run this app on the Windows account that plays "
                         f"Palworld.\n\nExpected folder\n{worlds.saves_folder()}")
        elif len(self.groups) == 1:
            self.paths = next(iter(self.groups.values()))
            self.countdown(6)
        else:
            self.status.config(text="Choose the Steam account to repair")
            self.ids = list(self.groups)
            self.choice.config(values=[f"Steam {uid}     •     {len(self.groups[uid])} world(s)"
                                       for uid in self.ids])
            self.choice.pack(fill="x", before=self.log, pady=(8, 0))
            self.display("Multiple Steam accounts have local worlds on this PC. "
                         "Choose your account above. Only that account’s worlds will be processed.")

    def selected(self, event=None):
        self.stop_timer()
        self.paths = self.groups[self.ids[self.choice.current()]]
        self.countdown(6)

    def stop_timer(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def countdown(self, left):
        self.timer = None
        if left == 0:
            self.run()
            return
        self.start.config(state="normal")
        self.status.config(text=f"Automatic repair starts in {left} seconds")
        self.display("If Work Preferences reset when you close the Monitoring Stand, "
                     "Pals may be missing from your guild’s list. This app restores those entries.\n\n"
                     f"Found {len(self.paths)} local world(s). Keep Palworld closed.\n\n"
                     "The app checks every Pal, backs up each affected world and verifies "
                     "the repair. Healthy saves stay unchanged.\n\n"
                     "First run downloads the verified PalEdit codec from GitHub. "
                     "Your saves stay on this PC.\n\nClick Cancel to stop before the countdown ends.")
        self.timer = self.root.after(1000, self.countdown, left - 1)

    def run(self):
        if self.busy or not self.paths:
            return
        self.stop_timer()
        self.busy = True
        self.choice.config(state="disabled")
        self.start.config(state="disabled")
        self.cancel.config(state="disabled")
        self.progress.start(15)
        self.status.config(text="Checking Palworld and the save codec…")
        self.display("Please keep the game closed. Leave this window open until verification finishes.")
        paths = tuple(self.paths)

        def work():
            try:
                worlds.game_closed()
                library = codec.load(download=True)
                result = automatic.process(paths, library, lambda text: self.queue.put(("update", text)))
                self.queue.put(("done", result))
            except Exception as exc:
                self.queue.put(("error", str(exc) or type(exc).__name__))

        threading.Thread(target=work, daemon=False).start()
        self.root.after(80, self.poll)

    def poll(self):
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except queue.Empty:
                self.root.after(80, self.poll)
                return
            if kind == "update":
                self.status.config(text=value)
                continue
            self.progress.stop()
            self.busy = False
            if kind == "error":
                self.failure(value)
            else:
                self.finish(value)
            return

    def failure(self, reason):
        self.status.config(text="Repair could not start")
        self.display(reason + "\n\nClose this window and relaunch after resolving the problem.")
        self.cancel.config(text="Close", state="normal")
        self.start.pack_forget()

    def finish(self, results):
        self.results = results
        self.start.pack_forget()
        self.cancel.config(text="Close", state="normal")
        if worlds.backup_root().is_dir():
            self.open_button.config(state="normal")
        good = [item for item in results if not item.error]
        checked = sum(item.total for item in good)
        added = sum(item.added for item in good)
        errors = len(results) - len(good)
        self.status.config(text=f"{checked:,} Pals verified    •    {added:,} links restored    •    {errors} issues")
        lines = []
        for item in results:
            lines.append(item.name)
            if item.error:
                lines.extend(["Needs attention. " + item.error, str(item.path)])
            elif item.added:
                lines.extend([f"{item.total:,} Pals listed. Restored {item.added:,} entries. Zero missing.",
                              f"Backup   {item.backup}"])
            else:
                lines.append(f"All {item.total:,} Pals already listed. No changes.")
            lines.append("")
        if good:
            lines.append("Check Work Preferences in the Monitoring Stand, close it and reopen it.")
        self.display("\n".join(lines))

    def open_backups(self):
        os.startfile(str(worlds.backup_root()))

    def close(self):
        if self.busy:
            messagebox.showinfo(TITLE, "Let the current operation finish before closing.")
        else:
            self.stop_timer()
            self.root.destroy()


def main():
    if os.name != "nt":
        raise SystemExit("Palworld Guild Repair requires Windows.")
    ctypes.windll.user32.SetProcessDPIAware()
    # Keep two launches in the same session from racing each other.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    create.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = create(None, False, r"Local\PalworldGuildRepair")
    already_open = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    if not handle:
        messagebox.showerror(TITLE, "Could not check for another running copy. No changes made.")
        return
    try:
        if already_open:
            messagebox.showinfo(TITLE, "Palworld Guild Repair is already open.")
            return
        root = tk.Tk()
        Window(root)
        root.mainloop()
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    main()
