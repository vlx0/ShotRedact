"""Dark Russian UI for opt-in watching and manual image review."""
from collections import deque
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from .detect import CATEGORIES, Mark
from .editor import dragged_box, fit_scale, make_view, render_tile
from .images import analyze, apply_marks, save_copy
from .instance import TITLE
from .watch import watch

BG, CARD, BTN, FG, MUTED = '#111111', '#1a1a1a', '#333333', '#ffffff', '#a1a1a1'
ACCENT = '#28517b'
OFF_RED = '#ff6868'
LANGUAGES = {'Русский + англ.': 'RU + EN', 'Русский': 'RU', 'Английский': 'EN'}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(TITLE)
        self.geometry('1080x780')
        self.minsize(860, 740)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.events = queue.SimpleQueue()
        self.watch_stop = None
        self.manual_stop = threading.Event()
        self.manual_busy = False
        self.closing = False
        self.paths = {}
        self.analysis = None
        self.image_path = None
        self.masks = []
        self.history = deque(maxlen=30)
        self.active_mask = None
        self.photo = None
        self.draw_id = None
        self.gesture = None
        self.draft = None
        self.pan_start = None
        self.display = None
        self.image_revision = 0
        self.blur_pending = False
        self.blur_result = None
        self.zoom = None
        self.center = None
        self.hand = tk.BooleanVar()
        self.zoom_caption = tk.StringVar(value='—')
        self.controls = []
        self.selected = {key: tk.BooleanVar(value=True) for key in CATEGORIES}
        self.mode = tk.StringVar(value='Сплошная заливка')
        self.language = tk.StringVar(value=next(iter(LANGUAGES)))
        self.output = tk.StringVar(value=str(Path.home() / 'ShotRedact_output'))
        self.monitor = tk.StringVar(value='● Выключена')
        self.review = tk.StringVar(value='Если программа пропустит участок, выделите его мышью.')

        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('Dark.TCombobox', fieldbackground='#252525', foreground=FG, background=BTN,
                        bordercolor=BTN, lightcolor=BTN, darkcolor=BTN, arrowcolor=FG)
        style.map('Dark.TCombobox', fieldbackground=[('readonly', BTN)], foreground=[('readonly', FG)],
                  selectbackground=[('readonly', BTN)])
        style.configure('Treeview', background=CARD, fieldbackground=CARD, foreground=FG,
                        rowheight=26, borderwidth=0, bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        style.configure('Treeview.Heading', background=BTN, foreground=FG, relief='flat')
        style.map('Treeview', background=[('selected', '#29445b')])
        self.style_scrollbar(style)
        self.option_add('*TCombobox*Listbox.background', CARD)
        self.option_add('*TCombobox*Listbox.foreground', FG)

        root = tk.Frame(self, bg=BG, padx=20, pady=15)
        root.pack(fill='both', expand=True)
        self.label(root, 'ShotRedact', size=22).pack(anchor='w')
        self.label(root, 'Скрытие личных данных на фото и скриншотах', MUTED).pack(anchor='w', pady=(2, 12))
        body = tk.Frame(root, bg=BG)
        body.pack(fill='both', expand=True)
        body.grid_columnconfigure(0, minsize=350)
        body.grid_columnconfigure(1, weight=1, minsize=430)
        body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=CARD, padx=12, pady=10)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 12))
        right = tk.Frame(body, bg=CARD, padx=12, pady=10)
        right.grid(row=0, column=1, sticky='nsew')

        monitor_header = tk.Frame(left, bg=CARD)
        monitor_header.pack(fill='x')
        self.label(monitor_header, 'Автопроверка', size=12).pack(side='left')
        self.monitor_label = tk.Label(monitor_header, textvariable=self.monitor, bg=CARD, fg=OFF_RED,
                                      anchor='w', font=('Segoe UI', 12, 'bold'))
        self.monitor_label.pack(side='right')
        self.label(left, 'Папки с новыми фото', size=10).pack(anchor='w', pady=(10, 4))
        self.folders = tk.Listbox(left, height=3, bg='#252525', fg=FG, selectbackground=ACCENT,
                                  relief='flat', highlightthickness=0, exportselection=False)
        self.folders.pack(fill='x')
        downloads = Path.home() / 'Downloads'
        if downloads.is_dir():
            self.folders.insert('end', str(downloads))
        self.folders.bind('<<ListboxSelect>>', lambda _: self.sync())
        folders_row = tk.Frame(left, bg=CARD)
        folders_row.pack(fill='x', pady=5)
        add_folder = self.button(folders_row, 'Добавить папку…', self.add_folder)
        add_folder.pack(side='left')
        self.remove_folder_button = self.button(folders_row, 'Убрать из списка', self.remove_folder)
        self.remove_folder_button.pack(side='right')
        self.controls.extend((add_folder, self.remove_folder_button))
        output_row = tk.Frame(left, bg=CARD)
        output_row.pack(fill='x', pady=(2, 4))
        self.label(output_row, 'Папка для PNG-копий', size=10).pack(side='left')
        self.controls.append(self.button(output_row, 'Изменить…', self.choose_output))
        self.controls[-1].pack(side='right')
        tk.Entry(left, textvariable=self.output, state='readonly', readonlybackground='#252525',
                 fg=FG, relief='flat').pack(fill='x', ipady=4)

        self.label(left, 'Что скрывать', size=10).pack(anchor='w', pady=(9, 3))
        options = tk.Frame(left, bg=CARD)
        options.pack(fill='x')
        for col in range(2):
            options.grid_columnconfigure(col, weight=1, uniform='options')
        for idx, (key, label) in enumerate(CATEGORIES.items()):
            widget = tk.Checkbutton(options, text=label, variable=self.selected[key], bg=CARD, fg=FG,
                                    selectcolor=BTN, activebackground=CARD, activeforeground=FG,
                                    highlightthickness=0, bd=0, command=self.categories_changed)
            widget.grid(row=idx // 2, column=idx % 2, sticky='w')
            self.controls.append(widget)
        option_row = (len(CATEGORIES) + 1) // 2
        self.label(options, 'Способ скрытия', MUTED, size=8).grid(row=option_row, column=0, sticky='w', pady=(6, 2))
        self.label(options, 'Язык надписей', MUTED, size=8).grid(row=option_row, column=1, sticky='w', pady=(6, 2))
        self.mode_box = self.combo(options, self.mode, ('Сплошная заливка', 'Размытие'))
        self.mode_box.grid(row=option_row + 1, column=0, sticky='ew', padx=(0, 8))
        self.mode_box.bind('<<ComboboxSelected>>', self.change_mode)
        self.language_box = self.combo(options, self.language, tuple(LANGUAGES))
        self.language_box.grid(row=option_row + 1, column=1, sticky='ew')
        self.mode_note = tk.StringVar(value='')
        self.mode_warning = self.variable_label(left, self.mode_note, '#fde68a', wrap=310, bg=CARD)

        self.watch_button = self.button(left, 'Начать проверку новых фото', self.toggle_watch, bg=ACCENT)
        self.watch_button.pack(fill='x', pady=(10, 0))
        self.label(left, 'Копия создаётся, когда найдено что скрыть.', MUTED, size=8).pack(anchor='w', pady=(3, 0))

        log_bar = tk.Frame(left, bg=CARD)
        log_bar.pack(fill='x', pady=(9, 0))
        self.label(log_bar, 'Результаты', size=10).pack(side='left')
        self.copy_button = self.button(log_bar, 'Открыть копию', self.open_copy)
        self.copy_button.pack(side='right')
        log_area = tk.Frame(left, bg=CARD)
        log_area.pack(fill='both', expand=True, pady=(4, 0))
        self.log = ttk.Treeview(log_area, columns=('file', 'status'), show='headings', height=2, selectmode='browse')
        self.log.heading('file', text='Файл', anchor='w')
        self.log.heading('status', text='Результат', anchor='w')
        self.log.column('file', width=105, minwidth=70)
        self.log.column('status', width=190, minwidth=110)
        gutter = tk.Frame(log_area, width=12, bg=CARD)
        gutter.pack(side='right', fill='y')
        scroll = ttk.Scrollbar(gutter, command=self.log.yview, style='ShotRedact.Vertical.TScrollbar')

        def update_scroll(first, last):
            scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                if not scroll.place_info():
                    scroll.place(relwidth=1, relheight=1)
            elif scroll.place_info():
                scroll.place_forget()

        self.log.configure(yscrollcommand=update_scroll)
        self.log.pack(side='left', fill='both', expand=True)
        self.empty_log = self.label(log_area, 'Пока нет проверенных фото', MUTED, size=8)
        self.empty_log.place(relx=.5, rely=.63, anchor='center')
        self.log.bind('<Double-1>', self.log_detail)
        self.log.bind('<<TreeviewSelect>>', lambda _: self.sync())

        actions = tk.Frame(right, bg=CARD)
        actions.pack(fill='x')
        self.label(actions, 'Ручная проверка фото', size=12).pack(side='left')
        self.open_button = self.button(actions, 'Открыть фото…', self.open_image, bg=ACCENT)
        self.open_button.pack(side='right')
        self.source_caption = tk.StringVar(value='Откройте файл, чтобы увидеть, что будет скрыто.')
        tk.Entry(right, textvariable=self.source_caption, state='readonly', readonlybackground=CARD,
                 fg=MUTED, bd=0, font=('Segoe UI', 9)).pack(fill='x', pady=(5, 0))

        zoom_bar = tk.Frame(right, bg=CARD)
        zoom_bar.pack(fill='x', pady=(5, 0))
        self.zoom_buttons = (
            self.button(zoom_bar, '−', lambda: self.zoom_by(1 / 1.4)),
            self.button(zoom_bar, '+', lambda: self.zoom_by(1.4)),
            self.button(zoom_bar, 'Вписать', self.fit),
        )
        self.zoom_buttons[0].pack(side='left')
        tk.Label(zoom_bar, textvariable=self.zoom_caption, width=7, bg=CARD, fg=FG,
                 font=('Segoe UI', 9)).pack(side='left')
        self.zoom_buttons[1].pack(side='left')
        self.zoom_buttons[2].pack(side='left', padx=6)
        self.hand_button = tk.Checkbutton(zoom_bar, text='Рука', variable=self.hand, command=self.set_cursor,
                                          bg=CARD, fg=FG, selectcolor=BTN, activebackground=CARD,
                                          activeforeground=FG, highlightthickness=0, bd=0)
        self.hand_button.pack(side='right')
        self.canvas = tk.Canvas(right, bg='#242424', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, pady=8)
        self.canvas.bind('<Configure>', lambda _: self.schedule_draw())
        self.canvas.bind('<ButtonPress-1>', self.drag_start)
        self.canvas.bind('<B1-Motion>', self.drag_update)
        self.canvas.bind('<ButtonRelease-1>', self.drag_end)
        self.canvas.bind('<ButtonPress-2>', self.start_pan)
        self.canvas.bind('<B2-Motion>', self.pan)
        self.canvas.bind('<ButtonRelease-2>', self.end_pan)
        self.canvas.bind('<MouseWheel>', self.wheel)
        self.canvas.bind('<Delete>', lambda _: self.delete_mask())
        self.canvas.bind('<Control-z>', lambda _: self.undo())
        preview_actions = tk.Frame(right, bg=CARD)
        preview_actions.pack(fill='x', pady=(0, 6))
        self.undo_button = self.button(preview_actions, 'Отменить', self.undo)
        self.undo_button.pack(side='left')
        self.delete_button = self.button(preview_actions, 'Удалить маску', self.delete_mask)
        self.delete_button.pack(side='left', padx=5)
        self.save_button = self.button(preview_actions, 'Сохранить PNG-копию', self.save_manual, bg=ACCENT)
        self.save_button.pack(side='right')
        self.review_label = self.variable_label(right, self.review, MUTED, bg=CARD, wrap=400)
        self.review_label.pack(fill='x')
        right.bind('<Configure>', lambda event: self.review_label.configure(wraplength=max(300, event.width - 24)))
        self.label(root, 'неделя 14 · день 92 · darkshade', MUTED, size=8).pack(anchor='e', pady=(8, 0))
        self.sync()
        self.poll_id = self.after(100, self.poll)

    def style_scrollbar(self, style):
        track = tk.PhotoImage(master=self, width=12, height=12)
        track.put(CARD, to=(0, 0, 12, 12))
        thumbs = []
        for color in ('#606060', '#818181', '#a0a0a0'):
            thumb = tk.PhotoImage(master=self, width=12, height=26)
            thumb.put(color, to=(2, 3, 10, 23))
            thumb.put(color, to=(3, 1, 9, 25))
            thumb.put(color, to=(4, 0, 8, 26))
            thumbs.append(thumb)
        self.scrollbar_images = (track, *thumbs)
        style.element_create('ShotRedact.Scrollbar.trough', 'image', track, sticky='nswe')
        style.element_create('ShotRedact.Scrollbar.thumb', 'image', thumbs[0],
                             ('pressed', thumbs[2]), ('active', thumbs[1]),
                             border=(0, 4, 0, 4), sticky='nswe')
        style.layout('ShotRedact.Vertical.TScrollbar', [
            ('ShotRedact.Scrollbar.trough', {'sticky': 'nswe', 'children': [
                ('ShotRedact.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'}),
            ]}),
        ])

    def label(self, parent, text, fg=FG, size=9):
        return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=fg, anchor='w', font=('Segoe UI', size))

    def variable_label(self, parent, variable, fg, wrap, bg=BG):
        return tk.Label(parent, textvariable=variable, bg=bg, fg=fg, anchor='w', justify='left',
                        wraplength=wrap, font=('Segoe UI', 8))

    def button(self, parent, text, command, bg=BTN):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=FG, activebackground='#444444',
                         activeforeground=FG, bd=0, relief='flat', padx=9, pady=5, font=('Segoe UI', 9))

    def combo(self, parent, variable, values):
        return ttk.Combobox(parent, textvariable=variable, values=values, style='Dark.TCombobox',
                            width=11, state='readonly')

    def settings(self):
        language = self.language.get()
        return frozenset(key for key, value in self.selected.items() if value.get()), LANGUAGES.get(language, language)

    def visible_marks(self):
        return [mark for _, mark in self.visible_items()]

    def visible_items(self):
        categories, _ = self.settings()
        return [(index, mark) for index, mark in enumerate(self.masks)
                if mark.category == 'manual' or mark.category in categories]

    def categories_changed(self):
        self.cancel_gesture()
        if self.active_mask not in dict(self.visible_items()):
            self.active_mask = None
        self.sync()
        self.schedule_draw()
        if self.analysis is not None:
            self.describe_analysis()

    def describe_analysis(self):
        self.review.set(f'В копии будет закрыто областей: {len(self.visible_marks())}. '
                        f'Клик по маске — выделить. Потяните за угол, чтобы изменить размер. {self.analysis.warning}')

    def sync(self):
        watching = self.watch_stop is not None
        settings_locked = watching or self.manual_busy or self.closing
        for control in self.controls:
            control.configure(state='disabled' if settings_locked else 'normal')
        self.mode_box.configure(state='disabled' if settings_locked else 'readonly')
        self.language_box.configure(state='disabled' if settings_locked else 'readonly')
        self.remove_folder_button.configure(state='normal' if not settings_locked and self.folders.curselection() else 'disabled')
        self.watch_button.configure(text='Остановить автопроверку' if watching else 'Начать проверку новых фото',
                                    bg=BTN if watching else ACCENT,
                                    state='disabled' if watching and self.watch_stop.is_set() else 'normal')
        self.open_button.configure(state='disabled' if self.manual_busy or self.closing else 'normal')
        can_save = not self.manual_busy and not self.closing and self.visible_marks()
        self.save_button.configure(state='normal' if can_save else 'disabled')
        editable = self.analysis is not None and not self.manual_busy and not self.closing
        self.undo_button.configure(state='normal' if editable and self.history else 'disabled')
        self.delete_button.configure(state='normal' if editable and self.active_mask is not None else 'disabled')
        for control in (*self.zoom_buttons, self.hand_button):
            control.configure(state='normal' if editable else 'disabled')
        row = self.log.selection()
        result = self.paths.get(row[0]) if row else None
        self.copy_button.configure(state='normal' if result and result[2] else 'disabled')

    def add_folder(self):
        path = filedialog.askdirectory(parent=self)
        if path and os.path.normcase(path) not in {os.path.normcase(p) for p in self.folders.get(0, 'end')}:
            self.folders.insert('end', path)

    def remove_folder(self):
        for index in reversed(self.folders.curselection()):
            self.folders.delete(index)
        self.sync()

    def choose_output(self):
        path = filedialog.askdirectory(parent=self)
        if path:
            self.output.set(path)

    def toggle_watch(self):
        if self.closing:
            return
        if self.watch_stop is not None:
            self.watch_stop.set()
            self.monitor.set('● Останавливается…')
            self.sync()
            return
        selected, language = self.settings()
        try:
            folders = tuple(dict.fromkeys(Path(value).resolve() for value in self.folders.get(0, 'end')))
            output = Path(self.output.get()).resolve()
        except OSError as error:
            messagebox.showerror('ShotRedact', str(error), parent=self)
            return
        if not folders or not selected:
            messagebox.showinfo('ShotRedact', 'Выберите хотя бы одну папку и одну категорию.', parent=self)
            return
        if output in folders:
            messagebox.showinfo('ShotRedact', 'Папка для копий должна отличаться от наблюдаемых папок.', parent=self)
            return
        stop = self.watch_stop = threading.Event()
        self.monitor.set('● Запускается…')
        self.monitor_label.configure(fg='#86efac')
        self.sync()
        events, mode = self.events, self.mode.get()

        def worker():
            try:
                watch(folders, output, selected, language, mode, stop,
                      lambda path, status, dest: events.put(('watch', (path, status, dest))))
            except Exception as error:
                events.put(('watch', (None, f'Ошибка наблюдения: {error}', None)))
            finally:
                events.put(('watch_done', None))

        threading.Thread(target=worker).start()

    def open_image(self, path=None):
        if self.manual_busy or self.closing:
            return
        if path is None:
            path = filedialog.askopenfilename(parent=self, filetypes=[
                ('Изображения', '*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tif *.tiff *.avif *.heic *.heif'),
                ('Все файлы', '*.*')])
        if not path:
            return
        self.analysis = None
        self.image_revision += 1
        self.blur_result = None
        self.masks.clear()
        self.history.clear()
        self.active_mask = None
        self.zoom = self.center = self.gesture = self.pan_start = None
        self.draft = None
        self.hand.set(False)
        self.set_cursor()
        self.image_path = Path(path)
        self.source_caption.set(self.image_path.name)
        self.review.set('Распознаю текст…')
        self.schedule_draw()
        _, language = self.settings()
        source, stop = self.image_path, self.manual_stop
        self.run_manual('analysis', lambda: analyze(source, frozenset(CATEGORIES), language, stop, manual=True))

    def run_manual(self, action, task):
        self.manual_busy = True
        self.sync()
        events = self.events

        def worker():
            try:
                events.put((action, task()))
            except Exception as error:
                events.put(('manual_error', str(error)))

        threading.Thread(target=worker).start()

    def save_manual(self):
        if self.manual_busy or not self.analysis:
            return
        image, source, folder = self.analysis.image, self.image_path, Path(self.output.get())
        if self.watch_stop is not None and folder.resolve() in {
            Path(path).resolve() for path in self.folders.get(0, 'end')
        }:
            messagebox.showinfo('ShotRedact', 'Выберите отдельную папку для копий.', parent=self)
            return
        marks = self.visible_marks()
        stop, mode = self.manual_stop, self.mode.get()
        self.review.set('Сохраняю копию…')
        self.run_manual('saved', lambda: save_copy(source, folder, image, marks, mode, stop))

    def undo(self):
        if self.manual_busy or self.closing or not self.history:
            return
        self.cancel_gesture()
        masks, selected = self.history.pop()
        self.masks = list(masks)
        self.active_mask = selected if selected in dict(self.visible_items()) else None
        self.mask_changed()

    def delete_mask(self):
        if self.manual_busy or self.closing or self.active_mask is None:
            return
        self.cancel_gesture()
        self.history.append((tuple(self.masks), self.active_mask))
        self.masks.pop(self.active_mask)
        self.active_mask = None
        self.mask_changed()

    def mask_changed(self):
        self.sync()
        self.describe_analysis()
        self.schedule_draw()

    def change_mode(self, _event=None):
        if self.mode.get() == 'Размытие':
            self.mode_note.set('Размытый текст иногда остаётся читаемым.')
            self.mode_warning.pack(fill='x', pady=(4, 0), before=self.watch_button)
        else:
            self.mode_warning.pack_forget()
            self.blur_result = None
        self.schedule_draw()

    def schedule_draw(self):
        if not self.closing and self.draw_id is None:
            self.draw_id = self.after(24, self.draw)

    def draw(self):
        self.draw_id = None
        self.canvas.delete('all')
        self.display = None
        if self.analysis is None:
            self.photo = None
            self.zoom_caption.set('—')
            title = 'Распознаю текст…' if self.manual_busy else 'Предпросмотр появится здесь'
            self.canvas.create_text(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                    text=title, fill=MUTED, font=('Segoe UI', 11))
            return
        image = self.analysis.image
        canvas_size = self.canvas.winfo_width(), self.canvas.winfo_height()
        if min(canvas_size) <= 12:
            return
        fitted = fit_scale(image.size, canvas_size)
        ratio = fitted if self.zoom is None else max(fitted, self.zoom)
        view = make_view(image.size, canvas_size, ratio, self.center)
        self.display = view
        self.zoom_caption.set(f'{round(ratio * 100)}%')
        marks = tuple(self.visible_marks())
        notice = ''
        if marks and self.mode.get() == 'Размытие':
            key = self.image_revision, marks
            if self.blur_result is None or self.blur_result[0] != key:
                self.blur_result = None
                self.start_blur(key, image, marks)
                notice = 'Рассчитываю размытие · пока показана заливка'
            else:
                _, blurred, error = self.blur_result
                if error:
                    notice = 'Размытие недоступно · показана заливка'
                else:
                    image, marks = blurred, ()
        else:
            self.blur_result = None
            thumb = self.analysis.preview
            if thumb is not None and ratio <= min(thumb.width / image.width, thumb.height / image.height):
                image = thumb
        tile, position = render_tile(image, view, marks)
        if tile is not None:
            self.photo = ImageTk.PhotoImage(tile, master=self)
            self.canvas.create_image(*position, image=self.photo, anchor='nw')
        self.draw_selection()
        self.draw_draft()
        if notice:
            self.canvas.create_text(canvas_size[0] / 2, 10, text=notice, anchor='n',
                                    width=max(100, canvas_size[0] - 24), justify='center',
                                    fill=FG, font=('Segoe UI', 9), tags='preview-notice')
            bounds = self.canvas.bbox('preview-notice')
            if bounds:
                a, b, c, d = bounds
                backdrop = self.canvas.create_rectangle(a - 6, b - 3, c + 6, d + 3,
                                                        fill=CARD, outline='', tags='preview-notice-bg')
                self.canvas.tag_lower(backdrop, 'preview-notice')

    def start_blur(self, key, image, marks):
        if self.blur_pending or self.closing:
            return
        self.blur_pending = True
        events = self.events

        def worker():
            try:
                blurred = apply_marks(image, marks, 'Размытие')
            except Exception as error:
                events.put(('blur', (key, None, str(error))))
            else:
                events.put(('blur', (key, blurred, '')))

        threading.Thread(target=worker, daemon=True).start()

    def drag_start(self, event):
        view = self.display
        if view is None or self.manual_busy or self.closing:
            return
        self.canvas.focus_set()
        if self.hand.get():
            self.start_pan(event)
            return
        if not view.contains(event.x, event.y):
            self.active_mask = None
            self.sync()
            self.draw_selection()
            return
        index = self.active_mask
        corner = self.hit_corner(event.x, event.y)
        if corner:
            operation = 'resize'
        else:
            x, y = view.point(event.x, event.y)
            index = next((idx for idx, mark in reversed(self.visible_items())
                          if mark.box[0] <= x < mark.box[2] and mark.box[1] <= y < mark.box[3]), None)
            operation = 'move' if index is not None else 'new'
        self.active_mask = index
        self.draft = None
        self.gesture = (operation, index, view.point(event.x, event.y), view,
                        self.masks[index].box if index is not None else None, corner, (event.x, event.y))
        self.sync()
        self.draw_selection()

    def drag_update(self, event):
        if self.pan_start is not None:
            self.pan(event)
        elif self.gesture is not None:
            self.draft = self.gesture_box(event)
            self.draw_draft()

    def drag_end(self, event):
        if self.pan_start is not None:
            self.end_pan(event)
            return
        if self.gesture is None:
            return
        candidate = self.gesture_box(event)
        _, index, _, _, original, _, _ = self.gesture
        self.cancel_gesture()
        if self.manual_busy or not candidate or candidate == original:
            return
        self.history.append((tuple(self.masks), self.active_mask))
        if index is None:
            self.active_mask = len(self.masks)
            self.masks.append(Mark('manual', candidate))
        else:
            self.masks[index] = Mark(self.masks[index].category, candidate)
        self.mask_changed()

    def gesture_box(self, event):
        operation, _, start, view, original, corner, origin = self.gesture
        if self.display != view or max(abs(event.x - origin[0]), abs(event.y - origin[1])) < 3:
            return None
        return dragged_box(operation, start, view.point(event.x, event.y), original, corner, view.image_size)

    def cancel_gesture(self):
        self.gesture = None
        self.draft = None
        self.canvas.delete('draft')

    def draw_draft(self):
        self.canvas.delete('draft')
        if self.gesture is not None and self.gesture[3] == self.display and self.draft is not None:
            self.canvas.create_rectangle(*self.display.screen_box(self.draft), outline='#93c5fd',
                                         width=2, dash=(4, 3), tags='draft')

    def mask_corners(self):
        if self.display is None or self.active_mask is None:
            return ()
        x1, y1, x2, y2 = self.display.screen_box(self.masks[self.active_mask].box)
        return (('wn', x1, y1), ('en', x2, y1), ('ws', x1, y2), ('es', x2, y2))

    def hit_corner(self, x, y):
        return next((side for side, a, b in self.mask_corners() if abs(x - a) <= 6 and abs(y - b) <= 6), None)

    def draw_selection(self):
        self.canvas.delete('selection')
        if self.display is None or self.active_mask is None:
            return
        box = self.display.screen_box(self.masks[self.active_mask].box)
        self.canvas.create_rectangle(*box, outline='#93c5fd', width=2, tags='selection')
        for _, x, y in self.mask_corners():
            self.canvas.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill='#93c5fd',
                                         outline='#243852', tags='selection')

    def fit(self):
        self.cancel_gesture()
        self.zoom = self.center = self.pan_start = None
        self.schedule_draw()

    def wheel(self, event):
        if event.delta:
            self.zoom_by(1.2 if event.delta > 0 else 1 / 1.2, (event.x, event.y))
        return 'break'

    def zoom_by(self, factor, anchor=None):
        view = self.display
        if view is None or self.manual_busy:
            return
        canvas_size = self.canvas.winfo_width(), self.canvas.winfo_height()
        cw, ch = canvas_size
        fitted = fit_scale(view.image_size, canvas_size)
        current_zoom = max(fitted, self.zoom if self.zoom is not None else fitted)
        if canvas_size != view.canvas_size:
            view = make_view(view.image_size, canvas_size, current_zoom, self.center)
        x, y = anchor if anchor is not None else (cw / 2, ch / 2)
        image_x, image_y = view.point(x, y)
        self.zoom = min(4.0, max(fitted, current_zoom * factor))
        self.center = (image_x - (x - cw / 2) / self.zoom, image_y - (y - ch / 2) / self.zoom)
        self.cancel_gesture()
        self.pan_start = None
        self.schedule_draw()

    def set_cursor(self):
        self.canvas.configure(cursor='fleur' if self.hand.get() else 'crosshair')

    def start_pan(self, event):
        if self.display is not None and not self.manual_busy:
            view = self.display
            cw, ch = view.canvas_size
            self.pan_start = event.x, event.y, view.point(cw / 2, ch / 2), view.scale

    def pan(self, event):
        if self.pan_start is not None:
            x, y, (cx, cy), (sx, sy) = self.pan_start
            self.center = cx - (event.x - x) / sx, cy - (event.y - y) / sy
            self.schedule_draw()

    def end_pan(self, event):
        self.pan(event)
        self.pan_start = None

    def open_copy(self):
        rows = self.log.selection()
        item = self.paths.get(rows[0]) if rows else None
        if item and item[2]:
            try:
                os.startfile(item[2])
            except OSError as error:
                messagebox.showerror('Не удалось открыть копию', str(error), parent=self)

    def log_detail(self, event):
        row = self.log.identify_row(event.y)
        if row in self.paths:
            path, status, dest = self.paths[row]
            text = f'{path}\n\n{status}'
            if dest:
                text += f'\n\nКопия: {dest}'
            messagebox.showinfo('ShotRedact', text, parent=self)

    def poll(self):
        self.poll_id = None
        for _ in range(60):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'watch':
                path, status, dest = value
                if path is None and self.watch_stop is not None and not self.watch_stop.is_set():
                    if status.startswith('Наблюдение включено'):
                        self.monitor.set('● ' + status.replace('Наблюдение включено', 'Включена', 1))
                    else:
                        self.monitor.set('● Ошибка')
                        self.add_log_row('Автопроверка', status, None, None)
                elif path is not None:
                    self.add_log_row(path.name, status, path, dest)
            elif kind == 'watch_done':
                self.watch_stop = None
                self.monitor.set('● Выключена')
                self.monitor_label.configure(fg=OFF_RED)
                self.sync()
            elif kind == 'blur':
                self.blur_pending = False
                key = self.image_revision, tuple(self.visible_marks())
                if not self.closing and self.mode.get() == 'Размытие' and value[0] == key:
                    self.blur_result = value
                self.schedule_draw()
            else:
                self.manual_busy = False
                if kind == 'analysis':
                    self.analysis = value
                    self.masks = list(value.marks)
                    self.describe_analysis()
                    self.schedule_draw()
                elif kind == 'saved':
                    self.review.set(f'Копия сохранена: {value}' if value else 'Копия не сохранена.')
                else:
                    self.review.set(f'Ошибка: {value}')
                self.sync()
        if self.closing and self.watch_stop is None and not self.manual_busy:
            self.destroy()
            return
        self.poll_id = self.after(100, self.poll)

    def add_log_row(self, label, status, path, dest):
        self.empty_log.place_forget()
        row = self.log.insert('', 0, values=(label, status))
        self.paths[row] = path or label, status, dest
        for old in self.log.get_children()[200:]:
            self.log.delete(old)
            self.paths.pop(old, None)

    def close(self):
        self.closing = True
        if self.watch_stop is not None:
            self.watch_stop.set()
        self.manual_stop.set()
        if self.draw_id is not None:
            self.after_cancel(self.draw_id)
            self.draw_id = None
        if self.watch_stop is not None or self.manual_busy:
            self.review.set('Завершаю работу…')
            self.sync()
            return
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
        self.destroy()
