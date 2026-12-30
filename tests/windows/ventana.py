"""Una ventana cualquiera, para ponerla delante del video: python ventana.py "Título"."""
import ctypes
import sys
import tkinter

ventana = tkinter.Tk()
ventana.title(sys.argv[1])
ventana.geometry("700x500+200+150")


def adelante():
    user32 = ctypes.windll.user32
    user32.keybd_event(0x12, 0, 0, 0)  # con ALT apretado, Windows deja ponerse adelante
    user32.SetForegroundWindow(ctypes.c_void_p(int(ventana.frame(), 16)))
    user32.keybd_event(0x12, 0, 2, 0)


ventana.after(300, adelante)
ventana.after(60000, ventana.destroy)
ventana.mainloop()
