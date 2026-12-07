from wx_gui import WxCleanerApp
import ttkbootstrap as ttk

def main():
    # themename 可选: cosmo, flatly, journal, literal, lumen, minty, pulse, sandstone, united, yeti
    # 深色主题: cyborg, darkly, solar, superhero
    root = ttk.Window(themename="cosmo") 
    WxCleanerApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
