import argparse
import os
from pathlib import Path
import queue
import sys

from .config import default_config_path, load_config, save_config
from .model import default_profiles


def main() -> int:
    parser = argparse.ArgumentParser(description="Play piano sheets using independent hotkey channels.")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="Path to the local JSON configuration")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Keyboard playback currently requires Windows and Python with Tk support.")

    import tkinter as tk
    from tkinter import messagebox

    from .gui import App
    from .keyboard import KeyEmitter
    from .scheduler import Scheduler
    from .windows import WindowsAPI, WindowsHotkeys, WindowsTransport

    root = tk.Tk()
    root.withdraw()
    scheduler = None
    hotkeys = None
    try:
        profiles = load_config(args.config)
        if profiles is None:
            profiles = default_profiles()
            save_config(args.config, profiles)
        api = WindowsAPI()
        messages = queue.SimpleQueue()
        hotkeys = WindowsHotkeys(api, lambda trigger, timestamp: messages.put(("trigger", trigger, timestamp)), lambda error: messages.put(("error", error)))
        output = KeyEmitter(WindowsTransport(api, blocked_process_id=os.getpid()), physical_keys=hotkeys.matcher.physical_keys)
        scheduler = Scheduler(output)
        app = App(root, profiles, args.config, scheduler, hotkeys, messages)
        hotkeys.start()
        root.deiconify()
        root.mainloop()
        return 0
    except Exception as error:
        messagebox.showerror("keys-router could not start", f"{error}\n\nConfiguration: {args.config}\nExisting configuration files are preserved. Use --config to choose another file.", parent=root)
        return 1
    finally:
        if hotkeys is not None:
            hotkeys.close()
        if scheduler is not None:
            scheduler.close()
        try:
            root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
