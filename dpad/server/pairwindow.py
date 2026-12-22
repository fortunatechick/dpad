"""Small window with the QR code and pairing code. Runs as its own process and reads JSON on stdin,
so the code never appears on a command line or in a log."""
import json
import sys
import tkinter as tk


def main() -> None:
    info = json.load(sys.stdin)
    import qrcode
    from PIL import ImageTk

    n = max(1, round(info["seconds"] / 60))
    minutes = f"{n} minute" + ("s" if n > 1 else "")
    root = tk.Tk()
    root.title("Pair a pad with DPAD")
    root.resizable(False, False)
    root.attributes("-topmost", True)
    photo = ImageTk.PhotoImage(qrcode.make(info["url"], box_size=8).get_image().convert("RGB"), master=root)
    tk.Label(root, image=photo).pack(padx=24, pady=(16, 4))
    tk.Label(root, text=info["url"], font=("Segoe UI", 13)).pack()
    if info.get("others"):
        tk.Label(root, text="If that does not open, try:\n" + "\n".join(info["others"]), font=("Segoe UI", 10)).pack()
    tk.Label(root, text=info["code"], font=("Consolas", 40, "bold")).pack(pady=(8, 0))
    tk.Label(root, font=("Segoe UI", 10), justify="left", text=(
        "1. Open the address in Safari on the iPad.\n2. Add it to the Home Screen.\n"
        "3. Open the icon, then enter this code.\nThe code works once and expires in " + minutes + ".\nThe iPad and this PC must be on the same network.")
    ).pack(padx=24, pady=(4, 16))
    root.after(int(info["seconds"] * 1000), root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
