from __future__ import annotations
import queue
import threading
import shutil
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from .core import export, ROOT
from .__main__ import DEFAULT_TEMPLATE, resolve_connection
from .resolve_bridge import apply
from windows_file_drop import WindowsFileDrop
from .drx_native import WORKFLOW_LABELS
from .workflow import generate_drt


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Resolve Cut · Auto Balance + 9노드 · DRT')
        self.geometry('840x700')
        self.minsize(760, 560)
        self.events = queue.Queue()
        self.bundle = None
        self.busy = False
        self.source = tk.StringVar()
        self.output = tk.StringVar(value=str(ROOT / 'output/resolve_cuts'))
        self.threshold = tk.StringVar(value='.32')
        self.minimum = tk.StringVar(value='12')
        self.strength = tk.StringVar(value='.65')
        self.template = tk.StringVar(value=str(DEFAULT_TEMPLATE))
        frame = ttk.Frame(self, padding=22); frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Resolve Cut — 첫 단계', font=('Malgun Gothic', 18, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='MOV / MP4 → 컷 분석 → Auto Balance + RGB 계조 복원 + 작업 노드 7개', padding=(0, 8)).pack(anchor='w')
        ttk.Label(frame, text='MOV · MP4 파일을 이 창으로 드래그해서 넣으세요',
                  anchor='center', relief='solid', padding=(12, 12)).pack(fill='x', pady=(4, 10))
        self.row(frame, '원본 영상', self.source, lambda: self.pick(self.source, [('영상', '*.mov *.mp4')]))
        self.row(frame, '결과 폴더', self.output, lambda: self.pick(self.output))
        self.row(frame, '기본 DRX', self.template, lambda: self.pick(self.template, [('Resolve grade', '*.drx')]))
        options = ttk.Frame(frame); options.pack(fill='x', pady=12)
        for label, var in [('컷 임계값 (0~1)', self.threshold), ('최소 컷 (프레임)', self.minimum)]:
            ttk.Label(options, text=label).pack(side='left', padx=(0, 6))
            ttk.Entry(options, textvariable=var, width=6).pack(side='left', padx=(0, 16))
        ttk.Label(frame, text='SDR Rec.709 / CFR 전용. 낮은 임계값은 더 많은 컷을 감지합니다.\n'
                  '원본 파일은 유지하고 XML의 편집점으로 분할합니다. 디졸브·플래시는 수동 검토하세요.').pack(anchor='w')
        ttk.Label(frame, text='적용 대상: Resolve에서 현재 열린 프로젝트에 새 타임라인과 Gallery 스틸을 추가합니다.').pack(anchor='w',pady=(6,0))
        buttons = ttk.Frame(frame); buttons.pack(fill='x', pady=14)
        self.start = ttk.Button(buttons, text='컷 분석 + DRT 자동 만들기', command=self.begin); self.start.pack(side='left')
        self.copy = ttk.Button(buttons, text='Resolve 콘솔 명령 복사', command=self.console, state='disabled'); self.copy.pack(side='left', padx=10)
        self.apply_button = ttk.Button(buttons, text='9노드 DRT 만들기', command=self.apply_grade, state='disabled'); self.apply_button.pack(side='left')
        self.progress = ttk.Progressbar(frame, mode='indeterminate'); self.progress.pack(fill='x')
        self.log = tk.Text(frame, height=13, wrap='word', font=('Malgun Gothic', 10)); self.log.pack(fill='both', expand=True, pady=12)
        self.log.insert('end', '1번 Auto Balance → 2번 RGB 계조 복원 → 3~9번 이름만 있는 기본값 노드입니다.\n'
                        + '\n'.join(f'{i}. {label}' for i,label in enumerate(WORKFLOW_LABELS,1))
                        + '\n컷 분석 버튼 한 번으로 9노드 생성과 timeline.drt 저장까지 자동 진행합니다.\n'
                        + 'Resolve에서 대상 프로젝트를 먼저 열어주세요.\n'
                        + 'Resolve에서 실제 Cleanup Node Graph로 정리한 9노드 배치를 적용합니다.\n')
        self.after(150, self.poll)
        self.file_drop = WindowsFileDrop(self, self.handle_file_drop)
        if not self.file_drop.enabled:
            self.log.insert('end', '파일 드래그 등록 실패: ' + self.file_drop.error + '\n')

    def row(self, frame, label, var, action):
        row = ttk.Frame(frame); row.pack(fill='x', pady=5)
        ttk.Label(row, text=label, width=12).pack(side='left')
        ttk.Entry(row, textvariable=var).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='선택', command=action).pack(side='left', padx=(7, 0))

    def pick(self, var, types=None):
        value = filedialog.askopenfilename(filetypes=types) if types else filedialog.askdirectory()
        if value:
            if var is self.source:
                self.handle_file_drop([value])
            else:
                var.set(value)

    def handle_file_drop(self, paths, _x=None, _y=None):
        if self.busy:
            self.log.insert('end', '작업 중에는 원본을 변경할 수 없습니다. 완료 후 다시 넣어주세요.\n')
            return False
        if len(paths) != 1:
            self.log.insert('end', '영상 파일을 한 번에 하나씩 넣어주세요.\n')
            return False
        path = Path(paths[0])
        if not path.is_file() or path.suffix.lower() not in ('.mov', '.mp4'):
            self.log.insert('end', 'MOV 또는 MP4 영상 파일을 넣어주세요.\n')
            return False
        self.source.set(str(path.resolve()))
        self.bundle = None
        self.copy.config(state='disabled'); self.apply_button.config(state='disabled')
        self.log.insert('end', '원본 선택: ' + self.source.get() + '\n')
        self.log.see('end')
        return True

    def begin(self):
        try:
            args = (self.source.get(), self.output.get(), float(self.threshold.get()), int(self.minimum.get()), float(self.strength.get()))
            if not 0 < args[2] < 1 or args[3] < 1 or not 0 <= args[4] <= 1:
                raise ValueError('임계값 0~1, 최소 컷 1 이상, 강도 0~1 범위를 확인하세요.')
        except ValueError as exc:
            messagebox.showerror('설정 확인', str(exc)); return
        template=self.template.get()
        self.busy = True
        self.start.config(state='disabled'); self.copy.config(state='disabled'); self.apply_button.config(state='disabled'); self.progress.start()
        def work():
            try:
                _,report = generate_drt(resolve_connection(),*args,template=template,
                    log=lambda msg:self.events.put(('log',msg)),
                    on_prepared=lambda folder:self.events.put(('prepared',folder)))
                self.events.put(('applied', report['timeline_drt']))
            except Exception as exc:
                self.events.put(('error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == 'log':
                    self.log.insert('end', value + '\n'); self.log.see('end')
                elif kind == 'prepared':
                    self.bundle=value
                else:
                    self.busy = False
                    self.start.config(state='normal'); self.progress.stop()
                    if kind == 'done':
                        self.bundle = value; self.copy.config(state='normal'); self.apply_button.config(state='normal')
                    elif kind == 'applied':
                        self.copy.config(state='normal'); self.apply_button.config(state='normal')
                        self.log.insert('end', 'Resolve 적용 완료. 노드 포함 타임라인 파일:\n' + value + '\n')
                    else:
                        if self.bundle:
                            self.copy.config(state='normal'); self.apply_button.config(state='normal')
                        self.log.insert('end', '오류: ' + value + '\n')
                        messagebox.showerror('분석 실패', value)
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def apply_grade(self):
        bundle, template = self.bundle, self.template.get()
        self.busy = True
        self.start.config(state='disabled'); self.copy.config(state='disabled'); self.apply_button.config(state='disabled'); self.progress.start()
        def work():
            try:
                resolve=resolve_connection()
                name=resolve.GetProjectManager().GetCurrentProject().GetName()
                self.events.put(('log','적용 대상 프로젝트: '+name))
                report = apply(resolve, bundle, template)
                self.events.put(('applied', report['timeline_drt']))
            except Exception as exc:
                self.events.put(('error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def console(self):
        template = Path(self.template.get())
        if not template.is_file() or template.suffix.lower() != '.drx':
            messagebox.showerror('DRX 필요', '보정 없는 직렬 노드 2개의 DRX를 선택하세요.'); return
        # Onefile assets are temporary; console commands must survive closing the GUI.
        persistent_template = self.bundle / 'template.drx'
        try:
            if template.resolve() != persistent_template.resolve():
                shutil.copy2(template, persistent_template)
        except OSError as exc:
            messagebox.showerror('템플릿 저장 실패', str(exc)); return
        code = (f"import runpy; runpy.run_path({str(self.bundle / 'apply_in_resolve.py')!r})['apply']"
                f"(resolve, {str(self.bundle)!r}, {str(persistent_template.resolve())!r})")
        self.clipboard_clear(); self.clipboard_append(code)
        messagebox.showinfo('명령 복사', 'Resolve에서 대상 SDR 프로젝트를 열고 Workspace → Console → Python에서 붙여넣으세요.\n새 타임라인으로 임포트하고 보정을 적용합니다.')


if __name__ == '__main__':
    App().mainloop()
