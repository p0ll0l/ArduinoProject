"""Заглушка tkinter для проверки кода вкладок без экрана.

Ловит ошибки Python (опечатки в именах, неверная логика, исключения при обновлении), но не
проверяет, что настоящий Tk примет те или иные параметры виджетов. Поэтому окна нужно один
раз посмотреть глазами. Методы виджетов перечислены явно: неизвестный метод даёт
AttributeError, как и в настоящем Tk.
"""

import sys
import types


class TclError(Exception):
    pass


class Variable:
    def __init__(self, master=None, value=None, name=None):
        self._value = "" if value is None else value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


class Widget:
    _METHODS = {
        "pack", "grid", "place", "configure", "config", "bind", "columnconfigure", "rowconfigure",
        "after", "after_cancel", "winfo_width", "winfo_height", "destroy", "focus_set",
        "cget", "grid_columnconfigure", "grid_rowconfigure", "title", "geometry", "mainloop",
    }

    def __init__(self, master=None, **options):
        self.master = master
        self.options = dict(options)
        self.children = []
        self._after = []
        self._bindings = {}
        if master is not None and hasattr(master, "children"):
            master.children.append(self)

    # --- общие методы
    def pack(self, **kw): pass
    def grid(self, **kw): pass
    def place(self, **kw): pass
    def columnconfigure(self, index, **kw): pass
    def rowconfigure(self, index, **kw): pass
    grid_columnconfigure = columnconfigure
    grid_rowconfigure = rowconfigure
    def focus_set(self): pass
    def destroy(self): pass
    def title(self, text=None): pass
    def geometry(self, spec=None): pass
    def mainloop(self): pass

    def configure(self, **kw):
        self.options.update(kw)

    config = configure

    def cget(self, key):
        return self.options.get(key)

    def bind(self, sequence, func=None, add=None):
        self._bindings[sequence] = func

    def winfo_width(self):
        return 1000

    def winfo_height(self):
        return 300

    def after(self, ms, func=None, *args):
        self._after.append((ms, func, args))
        return f"after#{len(self._after)}"

    def after_cancel(self, ident):
        pass

    def run_after(self):
        """Выполнить отложенные вызовы (только для тестов)."""
        pending, self._after = self._after, []
        for _ms, func, args in pending:
            func(*args)


class Canvas(Widget):
    def __init__(self, master=None, **options):
        super().__init__(master, **options)
        self.items = []

    def delete(self, *tags): self.items = []
    def create_line(self, *coords, **kw): self.items.append(("line", coords, kw))
    def create_rectangle(self, *coords, **kw): self.items.append(("rect", coords, kw))
    def create_oval(self, *coords, **kw): self.items.append(("oval", coords, kw))
    def create_text(self, *coords, **kw): self.items.append(("text", coords, kw))


class Treeview(Widget):
    def __init__(self, master=None, **options):
        super().__init__(master, **options)
        self.rows = []

    def heading(self, column, **kw): pass
    def column(self, column, **kw): pass
    def yview(self, *a): pass
    def insert(self, parent, index, **kw): self.rows.append(kw.get("values")); return f"I{len(self.rows)}"
    def get_children(self, item=None): return [f"I{i + 1}" for i in range(len(self.rows))]
    def delete(self, *items): self.rows = []


class Listbox(Widget):
    def __init__(self, master=None, **options):
        super().__init__(master, **options)
        self.lines = []
        self.colors = {}

    def insert(self, index, text):
        self.lines.insert(0 if index == 0 else len(self.lines), text)
    def delete(self, index, last=None):
        if last == "end":
            del self.lines[index:]
        elif index == "end":
            self.lines.pop()
        else:
            del self.lines[index]
    def size(self): return len(self.lines)
    def yview(self, *a): pass
    def itemconfig(self, index, **kw): self.colors[index] = kw


class Combobox(Widget):
    pass


class Notebook(Widget):
    def __init__(self, master=None, **options):
        super().__init__(master, **options)
        self.tabs = []

    def add(self, child, **kw): self.tabs.append((len(self.tabs), kw.get("text")))
    def insert(self, position, child, **kw): self.tabs.insert(position, (position, kw.get("text")))
    def select(self, tab=None): pass


class Scrollbar(Widget):
    def set(self, *a): pass


def install():
    """Подставить заглушку вместо tkinter. Возвращает функцию отката."""
    saved = {name: sys.modules.get(name) for name in ("tkinter", "tkinter.ttk", "tkinter.messagebox")}
    tk = types.ModuleType("tkinter")
    ttk = types.ModuleType("tkinter.ttk")
    for name in ("Tk", "Frame", "Label", "Canvas", "Listbox", "Toplevel"):
        setattr(tk, name, {"Canvas": Canvas, "Listbox": Listbox}.get(name, Widget))
    tk.StringVar = tk.IntVar = tk.DoubleVar = tk.BooleanVar = Variable
    tk.TclError = TclError
    for name in ("Frame", "Label", "LabelFrame", "Button", "Radiobutton", "Entry"):
        setattr(ttk, name, Widget)
    ttk.Combobox, ttk.Scrollbar, ttk.Treeview, ttk.Notebook = Combobox, Scrollbar, Treeview, Notebook
    ttk.Spinbox = Widget
    tk.ttk = ttk
    sys.modules["tkinter"], sys.modules["tkinter.ttk"] = tk, ttk
    sys.modules["tkinter.messagebox"] = types.ModuleType("tkinter.messagebox")

    def restore():
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        sys.modules.pop("ui_arduino", None)
    return restore
