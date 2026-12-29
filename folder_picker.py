"""A modal native Windows folder chooser invoked by the Figma panel."""
import sys
import tkinter as tk
from tkinter import filedialog

def choose():
    root=tk.Tk()
    root.withdraw()
    root.attributes('-topmost',True)
    try:
        return filedialog.askdirectory(parent=root,mustexist=True,
            title='CrackRefine · 选择数据集根目录（包含 images 和 masks）')
    finally:
        root.destroy()

if __name__=='__main__':
    sys.stdout.buffer.write(choose().encode('utf-8'))
