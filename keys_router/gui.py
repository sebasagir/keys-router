"""Tk channel editor. Worker threads communicate only through a queue."""

from dataclasses import replace
from pathlib import Path
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .config import save_channels
from .hotkeys import build_bindings, channel_bindings, parse_play_key
from .model import Channel
from .scheduler import Scheduler
from .windows import WindowsHotkeys


class App:
    def __init__(self, root: tk.Tk, channels: list[Channel], config_path: Path, scheduler: Scheduler, hotkeys: WindowsHotkeys, messages: queue.SimpleQueue):
        self.root = root
        self.channels = channels
        self.config_path = config_path
        self.scheduler = scheduler
        self.hotkeys = hotkeys
        self.messages = messages
        self.selected: str | None = None
        self.states: dict[str, str] = {}
        self._loading = False
        self._dirty = False
        self._closed = False
        self.name = tk.StringVar()
        self.shortcut = tk.StringVar()
        self.mute_shortcut = tk.StringVar()
        self.pause_shortcut = tk.StringVar()
        self.bpm = tk.StringVar()
        self.enabled = tk.BooleanVar(value=True)
        self.armed = tk.BooleanVar(value=True)
        self.editor_title = tk.StringVar(value="Channel editor")
        self.status = tk.StringVar(value="Focus your piano app, then release a channel shortcut to play.")
        self.playback = tk.StringVar(value="Ready")
        self.muted = tk.BooleanVar(value=False)
        self.paused = tk.BooleanVar(value=False)
        self._build()
        for variable in (self.name, self.shortcut, self.mute_shortcut, self.pause_shortcut, self.bpm, self.enabled):
            variable.trace_add("write", self._mark_dirty)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", lambda _: self.stop_all())
        self.root.bind("<Control-s>", lambda _: self.save_selected())
        self._refresh_list()
        if channels:
            self._select(channels[0].id)
        else:
            self._set_editor_enabled(False)
        self._configure_hotkeys()
        self._poll_id = self.root.after(20, self._poll)

    def _build(self) -> None:
        self.root.title("keys-router")
        self.root.geometry("1080x790")
        self.root.minsize(880, 700)
        self.root.configure(background="#f4f5f7")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background="#f4f5f7", foreground="#202a3b")
        style.configure("TButton", padding=(12, 7))
        style.configure("Accent.TButton", background="#315ee7", foreground="white")
        style.map("Accent.TButton", background=[("active", "#244dcc"), ("disabled", "#bcc5df")])
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"))
        style.configure("Heading.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Muted.TLabel", foreground="#626c7e")
        style.configure("Treeview", rowheight=34, fieldbackground="white", background="white", borderwidth=0)
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), padding=(8, 8))
        style.map("Treeview", background=[("selected", "#e0e8ff")], foreground=[("selected", "#173177")])
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = ttk.Frame(self.root, padding=(24, 18, 24, 16))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="keys-router", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, text="Your sheets. Your shortcuts. A tempo for every channel.", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(5, 0))
        ttk.Checkbutton(header, text="Shortcuts armed", variable=self.armed, command=self._toggle_armed).grid(row=0, column=1, padx=(12, 16))
        ttk.Button(header, text="Stop all  ·  Esc", command=self.stop_all).grid(row=0, column=2)

        body = ttk.Frame(self.root, padding=(24, 0, 24, 12))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=2, minsize=360)
        body.columnconfigure(1, weight=3, minsize=420)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, padding=(0, 0, 20, 0))
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        ttk.Label(left, text="Channels", style="Heading.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 12))
        self.tree = ttk.Treeview(left, columns=("shortcut", "bpm", "state"), selectmode="browse")
        self.tree.heading("#0", text="Channel", anchor="w")
        self.tree.column("#0", width=115, minwidth=85)
        for column, label, width in (("shortcut", "Shortcut", 90), ("bpm", "BPM", 52), ("state", "State", 84)):
            self.tree.heading(column, text=label, anchor="w")
            self.tree.column(column, width=width, minwidth=45, stretch=column != "bpm")
        self.tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        actions = ttk.Frame(left, padding=(0, 12, 0, 0))
        actions.grid(row=2, column=0, sticky="ew")
        ttk.Button(actions, text="+ Add channel", command=self.add_channel).pack(side="left")
        self.remove_button = ttk.Button(actions, text="Remove", command=self.remove_channel)
        self.remove_button.pack(side="right")
        ttk.Label(left, text="Each channel keeps its own BPM.\nPlay key: start/stop · Shift: mute · Ctrl: pause", style="Muted.TLabel", wraplength=340).grid(row=3, column=0, sticky="w", pady=(16, 0))

        editor = ttk.Frame(body)
        editor.grid(row=0, column=1, sticky="nsew")
        editor.columnconfigure(0, weight=1)
        editor.rowconfigure(4, weight=1)
        ttk.Label(editor, textvariable=self.editor_title, style="Heading.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 12))
        form = ttk.Frame(editor)
        form.grid(row=1, column=0, sticky="ew")
        for column in range(3):
            form.columnconfigure(column, weight=1)
        self.editor_controls = []
        for column, label, variable in ((0, "Name", self.name), (1, "Play key (0–9, a–z)", self.shortcut), (2, "Tempo (BPM)", self.bpm)):
            ttk.Label(form, text=label, style="Muted.TLabel").grid(row=0, column=column, sticky="w")
            entry = ttk.Entry(form, textvariable=variable, width=12)
            entry.grid(row=1, column=column, sticky="ew", padx=(0, 10 if column < 2 else 0), pady=(5, 10))
            self.editor_controls.append(entry)
        for column, label, variable in ((0, "Mute shortcut (optional)", self.mute_shortcut), (1, "Pause shortcut (optional)", self.pause_shortcut)):
            ttk.Label(form, text=label, style="Muted.TLabel").grid(row=2, column=column, sticky="w")
            entry = ttk.Entry(form, textvariable=variable, width=12)
            entry.grid(row=3, column=column, sticky="ew", padx=(0, 10), pady=(5, 8))
            self.editor_controls.append(entry)
        ttk.Label(form, text="Blank = Shift + play key to mute, Ctrl + play key to pause.\nControl bindings also use digits or lowercase letters.", style="Muted.TLabel", wraplength=450).grid(row=4, column=0, columnspan=3, sticky="w", pady=(0, 8))
        toggle = ttk.Checkbutton(editor, text="Channel enabled", variable=self.enabled, command=self._toggle_channel_enabled)
        toggle.grid(row=2, column=0, sticky="w", pady=(0, 12))
        self.editor_controls.append(toggle)
        sheet_header = ttk.Frame(editor)
        sheet_header.grid(row=3, column=0, sticky="ew", pady=(0, 7))
        ttk.Label(sheet_header, text="Piano sheet", style="Heading.TLabel").pack(side="left")
        load_button = ttk.Button(sheet_header, text="Open text file…", command=self.open_sheet)
        load_button.pack(side="right")
        self.editor_controls.append(load_button)
        sheet_frame = ttk.Frame(editor)
        sheet_frame.grid(row=4, column=0, sticky="nsew")
        sheet_frame.columnconfigure(0, weight=1)
        sheet_frame.rowconfigure(0, weight=1)
        self.sheet = tk.Text(sheet_frame, wrap="word", undo=True, font=("Consolas", 12), background="white", foreground="#202a3b", insertbackground="#315ee7", relief="flat", borderwidth=0, padx=14, pady=14, width=40, height=12)
        self.sheet.grid(row=0, column=0, sticky="nsew")
        sheet_scroll = ttk.Scrollbar(sheet_frame, orient="vertical", command=self.sheet.yview)
        sheet_scroll.grid(row=0, column=1, sticky="ns")
        self.sheet.configure(yscrollcommand=sheet_scroll.set)
        self.sheet.bind("<<Modified>>", self._sheet_modified)
        ttk.Label(editor, text="[3a] = chord   ·   space/newline = 1 beat   ·   adjacent notes = ½ beat", style="Muted.TLabel", wraplength=450).grid(row=5, column=0, sticky="w", pady=(9, 12))
        buttons = ttk.Frame(editor)
        buttons.grid(row=6, column=0, sticky="ew")
        save_button = ttk.Button(buttons, text="Save channel", style="Accent.TButton", command=self.save_selected)
        save_button.pack(side="left")
        play_button = ttk.Button(buttons, text="Play in 3 seconds", command=self.play_selected)
        play_button.pack(side="left", padx=8)
        stop_button = ttk.Button(buttons, text="Stop", command=self.stop_selected)
        stop_button.pack(side="left")
        self.editor_controls.extend((save_button, play_button, stop_button))
        controls = ttk.Frame(editor)
        controls.grid(row=7, column=0, sticky="ew", pady=(10, 0))
        self.mute_button = ttk.Checkbutton(controls, text="Muted · keep time", variable=self.muted, command=self._set_muted, state="disabled")
        self.mute_button.pack(side="left")
        self.pause_button = ttk.Checkbutton(controls, text="Paused · freeze time", variable=self.paused, command=self._set_paused, state="disabled")
        self.pause_button.pack(side="left", padx=(18, 0))
        ttk.Label(editor, textvariable=self.playback, style="Muted.TLabel", wraplength=480).grid(row=8, column=0, sticky="w", pady=(10, 0))

        footer = ttk.Frame(self.root, padding=(24, 8, 24, 16))
        footer.grid(row=2, column=0, sticky="ew")
        ttk.Label(footer, textvariable=self.status, style="Muted.TLabel", wraplength=1000).pack(anchor="w")

    def _mark_dirty(self, *_args) -> None:
        if not self._loading and self.selected:
            self._dirty = True
            self.editor_title.set("Channel editor · unsaved")

    def _sheet_modified(self, _event=None) -> None:
        if self.sheet.edit_modified():
            self._mark_dirty()
            self.sheet.edit_modified(False)

    def _set_editor_enabled(self, enabled: bool) -> None:
        for control in self.editor_controls + [self.remove_button]:
            control.configure(state="normal" if enabled else "disabled")
        self.sheet.configure(state="normal" if enabled else "disabled")

    def _refresh_list(self) -> None:
        for channel in self.channels:
            state = self.states.get(channel.id, "Ready") if channel.enabled else "Disabled"
            if state.startswith("Error:"):
                state = "Error"
            values = (channel.shortcut, f"{channel.bpm:g}", state)
            if self.tree.exists(channel.id):
                self.tree.item(channel.id, text=channel.name, values=values)
            else:
                self.tree.insert("", "end", iid=channel.id, text=channel.name, values=values)

    def _select(self, channel_id: str) -> None:
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        self._loading = True
        self.selected = channel_id
        self._set_editor_enabled(True)
        self.name.set(channel.name)
        self.shortcut.set(channel.shortcut)
        self.mute_shortcut.set(channel.mute_shortcut or "")
        self.pause_shortcut.set(channel.pause_shortcut or "")
        self.bpm.set(f"{channel.bpm:g}")
        self.enabled.set(channel.enabled)
        self.sheet.delete("1.0", "end")
        self.sheet.insert("1.0", channel.sheet)
        self.sheet.edit_reset()
        self.sheet.edit_modified(False)
        self.tree.selection_set(channel_id)
        self.tree.see(channel_id)
        self._loading = False
        self._dirty = False
        self.editor_title.set("Channel editor")
        self.playback.set(self.states.get(channel_id, "Ready"))
        self._sync_playback_controls()

    def _selection_changed(self, _event=None) -> None:
        selection = self.tree.selection()
        if self._loading or not selection or selection[0] == self.selected:
            return
        if not self.save_selected(quiet=True):
            if self.selected:
                self.tree.selection_set(self.selected)
            return
        self._select(selection[0])

    def _persist(self, channels: list[Channel]) -> bool:
        try:
            save_channels(self.config_path, channels)
        except (OSError, ValueError) as error:
            messagebox.showerror("Could not save channels", str(error), parent=self.root)
            return False
        return True

    def save_selected(self, *, quiet: bool = False) -> bool:
        if not self.selected or not self._dirty:
            return True
        index = next(index for index, channel in enumerate(self.channels) if channel.id == self.selected)
        try:
            tempo = float(self.bpm.get())
            self.scheduler.policy.schedule((), tempo)
            parse_play_key(self.shortcut.get())
            updated = replace(self.channels[index], name=self.name.get().strip() or "Untitled channel", shortcut=self.shortcut.get().strip(), bpm=tempo, sheet=self.sheet.get("1.0", "end-1c"), enabled=self.enabled.get(), mute_shortcut=self.mute_shortcut.get().strip() or None, pause_shortcut=self.pause_shortcut.get().strip() or None)
            channel_bindings(updated)
            channels = self.channels.copy()
            channels[index] = updated
            try:
                build_bindings(self.channels)
            except ValueError:
                pass  # Allow an old configuration to be repaired one channel at a time.
            else:
                build_bindings(channels)
        except ValueError as error:
            messagebox.showerror("Check channel settings", str(error), parent=self.root)
            return False
        if not self._persist(channels):
            return False
        self.scheduler.stop(self.selected)
        self.channels = channels
        self._dirty = False
        self.editor_title.set("Channel editor")
        configured = self._configure_hotkeys()
        self._refresh_list()
        self._sync_playback_controls()
        if not quiet and configured:
            self.status.set(f"Saved {updated.name} at {updated.bpm:g} BPM. Focus the target app and release {updated.shortcut} to play.")
        return True

    def _configure_hotkeys(self) -> bool:
        try:
            bindings = build_bindings(self.channels)
        except ValueError as error:
            # Existing configs remain editable if new derived controls collide.
            self.armed.set(False)
            self.hotkeys.configure({}, armed=False)
            self.scheduler.stop_all()
            self.status.set(f"Shortcuts disarmed: {error}")
            return False
        self.hotkeys.configure(bindings, armed=self.armed.get())
        return True

    def _toggle_armed(self) -> None:
        if not self.armed.get():
            self.scheduler.stop_all()
        if not self.save_selected(quiet=True):
            self.armed.set(False)
            self.scheduler.stop_all()
        if self._configure_hotkeys():
            self.status.set("Shortcuts armed. Focus the target app to play." if self.armed.get() else "Shortcuts disarmed. All channels stopped.")

    def _toggle_channel_enabled(self) -> None:
        if not self.save_selected() and self.selected:
            channel = next(channel for channel in self.channels if channel.id == self.selected)
            self.enabled.set(channel.enabled)

    def add_channel(self) -> None:
        if not self.save_selected(quiet=True):
            return
        channel = Channel(name=f"Channel {len(self.channels) + 1}", enabled=False)
        for key in "1234567890abcdefghijklmnopqrstuvwxyz":
            candidate = replace(channel, shortcut=key, enabled=True)
            try:
                build_bindings(self.channels + [candidate])
            except ValueError:
                continue
            channel = candidate
            break
        channels = self.channels + [channel]
        if self._persist(channels):
            self.channels = channels
            self._refresh_list()
            self._select(channel.id)
            self._configure_hotkeys()

    def remove_channel(self) -> None:
        if not self.selected:
            return
        channels = [channel for channel in self.channels if channel.id != self.selected]
        if not self._persist(channels):
            return
        self.scheduler.stop(self.selected)
        self.tree.delete(self.selected)
        self.states.pop(self.selected, None)
        self.channels = channels
        self.selected = None
        self._dirty = False
        if channels:
            self._select(channels[0].id)
        else:
            self._loading = True
            self.sheet.delete("1.0", "end")
            self.name.set("")
            self.shortcut.set("")
            self.mute_shortcut.set("")
            self.pause_shortcut.set("")
            self.bpm.set("")
            self._loading = False
            self._set_editor_enabled(False)
            self.editor_title.set("Add a channel to begin")
            self.playback.set("Ready")
            self._sync_playback_controls()
        self._configure_hotkeys()
        self.status.set("Channel removed.")

    def open_sheet(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Open piano sheet", filetypes=[("Text files", "*.txt"), ("All files", "*")])
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Could not open sheet", str(error), parent=self.root)
            return
        self.sheet.delete("1.0", "end")
        self.sheet.insert("1.0", text)
        self._mark_dirty()

    def play_selected(self) -> None:
        if not self.save_selected() or not self.selected:
            return
        channel = next(channel for channel in self.channels if channel.id == self.selected)
        if not channel.enabled:
            self.status.set("Enable this channel before playing it.")
            return
        if not self.armed.get():
            self.armed.set(True)
            if not self._configure_hotkeys():
                return
        self.scheduler.start_many([channel], at=time.monotonic() + 3)
        self.status.set(f"Starting {channel.name} in 3 seconds. Focus your piano app now.")

    def stop_selected(self) -> None:
        if self.selected:
            self.scheduler.stop(self.selected)

    def stop_all(self) -> None:
        self.scheduler.stop_all()
        self.status.set("All channels stopped.")

    def _sync_playback_controls(self) -> None:
        snapshot = self.scheduler.snapshot(self.selected) if self.selected else None
        self.muted.set(snapshot.muted if snapshot else False)
        self.paused.set(snapshot.paused if snapshot else False)
        for button in (self.mute_button, self.pause_button):
            button.configure(state="normal" if snapshot else "disabled")

    def _set_muted(self) -> None:
        if self.selected:
            self.scheduler.set_muted(self.selected, self.muted.get())
        self._sync_playback_controls()

    def _set_paused(self) -> None:
        if self.selected:
            self.scheduler.set_paused(self.selected, self.paused.get())
        self._sync_playback_controls()

    def _poll(self) -> None:
        while not self.messages.empty():
            kind, *values = self.messages.get()
            if kind == "trigger":
                trigger, timestamp = values
                if trigger.stop_all:
                    self.stop_all()
                elif self.armed.get():
                    if trigger.action == "mute":
                        self.scheduler.toggle_mute_many(trigger.channel_ids)
                    elif trigger.action == "pause":
                        self.scheduler.toggle_pause_many(trigger.channel_ids)
                    else:
                        channels = [channel for channel in self.channels if channel.id in trigger.channel_ids]
                        self.scheduler.toggle_many(channels, at=timestamp)
            elif kind == "state":
                channel_id, state = values
                self.states[channel_id] = state
                if channel_id == self.selected:
                    self.playback.set(state)
                    self._sync_playback_controls()
                if state.startswith("Error:"):
                    self.status.set(state)
                self._refresh_list()
            elif kind == "error":
                self.armed.set(False)
                self._configure_hotkeys()
                self.scheduler.stop_all()
                self.status.set(f"Keyboard hook stopped: {values[0]}")
        if not self._closed:
            self._poll_id = self.root.after(20, self._poll)

    def close(self) -> None:
        self.scheduler.stop_all()
        if not self.save_selected(quiet=True):
            return
        self._closed = True
        self.root.after_cancel(self._poll_id)
        self.hotkeys.close()
        self.scheduler.close()
        self.root.destroy()
