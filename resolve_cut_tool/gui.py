from __future__ import annotations
import queue
import threading
import shutil
import subprocess
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from .core import export, ROOT, parse_threshold
from .__main__ import DEFAULT_TEMPLATE, resolve_connection, run_sources
from .resolve_bridge import apply
from windows_file_drop import WindowsFileDrop
from .drx_native import WORKFLOW_LABELS
from .workflow import generate_drt
from .processing import LABELS,require_level
from .session import remember_source
from . import gui_theme,recovery_options


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Resolve Cut · Auto Balance · DRT')
        self.geometry('840x790')
        self.minsize(760, 560)
        self.theme=gui_theme.preference()
        self.theme_style=ttk.Style(self)
        gui_theme.apply(self,self.theme_style,self.theme)
        self.events = queue.Queue()
        self.bundle = None
        self.busy = False
        self.source = tk.StringVar()
        self.sources = []
        self.output = tk.StringVar()
        self.threshold = tk.StringVar(value='auto')
        self.minimum = tk.StringVar(value='12')
        self.strength = tk.StringVar(value='.65')
        self.processing_level=tk.StringVar(value=LABELS[1])
        self.recovery_choice=tk.StringVar(value=recovery_options.LABELS[recovery_options.DEFAULT])
        self.template = tk.StringVar(value=str(DEFAULT_TEMPLATE))
        self.project_name = tk.StringVar()
        self.use_current_project = tk.BooleanVar(value=False)
        frame = ttk.Frame(self, padding=22); frame.pack(fill='both', expand=True)
        heading=ttk.Frame(frame);heading.pack(fill='x')
        ttk.Label(heading, text='Resolve Cut — 처리 단계 선택', font=('Malgun Gothic', 18, 'bold')).pack(side='left')
        self.light_mode=tk.BooleanVar(value=self.theme=='light')
        ttk.Checkbutton(heading,text='라이트 모드',variable=self.light_mode,command=self.toggle_theme).pack(side='right')
        ttk.Label(frame, text='MOV / MP4 → 컷 분석 → Auto Balance + RGB 계조·스킨톤 Hue + 작업 노드 7개', padding=(0, 8)).pack(anchor='w')
        ttk.Label(frame, text='MOV · MP4 파일을 여러 개 드래그하면 영상별 새 프로젝트를 만듭니다',
                  anchor='center', relief='solid', padding=(12, 12)).pack(fill='x', pady=(4, 10))
        self.row(frame, '원본 영상', self.source, lambda: self.pick(self.source, [('영상', '*.mov *.mp4')]))
        self.row(frame, '결과 폴더', self.output, lambda: self.pick(self.output))
        ttk.Label(frame, text='결과 폴더를 비우면 각 원본 영상 폴더의 drt에 저장합니다.').pack(anchor='w')
        project_row = ttk.Frame(frame); project_row.pack(fill='x', pady=5)
        ttk.Label(project_row, text='프로젝트 이름 (선택)', width=18).pack(side='left')
        ttk.Entry(project_row, textvariable=self.project_name).pack(side='left', fill='x', expand=True)
        ttk.Checkbutton(frame, text='현재 열린 프로젝트에 적용 (명시적으로 선택할 때만)',
                        variable=self.use_current_project).pack(anchor='w')
        self.row(frame, '기본 DRX', self.template, lambda: self.pick(self.template, [('Resolve grade', '*.drx')]))
        finish_row=ttk.Frame(frame);finish_row.pack(fill='x',pady=4)
        self.finish_label=tk.StringVar()
        ttk.Label(finish_row,textvariable=self.finish_label).pack(side='left',fill='x',expand=True)
        ttk.Button(finish_row,text='타임라인 DRX 등록',command=self.pick_timeline_grade).pack(side='left')
        ttk.Button(finish_row,text='해제',command=self.clear_timeline_grade).pack(side='left',padx=5)
        self.refresh_timeline_grade()
        lut_row=ttk.Frame(frame);lut_row.pack(fill='x',pady=4)
        ttk.Label(lut_row,text='타임라인 LUT',width=18).pack(side='left')
        self.lut_choice=tk.StringVar(value='기본 LUT');self.lut_paths={'기본 LUT':'default'}
        self.lut_menu=ttk.Combobox(lut_row,textvariable=self.lut_choice,values=('기본 LUT','개인 등록 DRX'),state='readonly',width=38)
        self.lut_menu.pack(side='left',fill='x',expand=True)
        ttk.Button(lut_row,text='프로젝트 lut 새로고침',command=self.refresh_luts).pack(side='left',padx=5)
        recovery_row=ttk.Frame(frame);recovery_row.pack(fill='x',pady=4)
        ttk.Label(recovery_row,text='계산방식',width=18).pack(side='left')
        self.recovery_menu=ttk.Combobox(recovery_row,textvariable=self.recovery_choice,values=tuple(recovery_options.LABELS.values()),state='readonly',width=25)
        self.recovery_menu.pack(side='left')
        level_row=ttk.Frame(frame);level_row.pack(fill='x',pady=6)
        ttk.Label(level_row,text='처리 단계 (기본 1)',width=18).pack(side='left')
        self.level_choice=ttk.Combobox(level_row,textvariable=self.processing_level,values=tuple(LABELS.values()),state='readonly',width=22)
        self.level_choice.pack(side='left')
        ttk.Label(frame,text='1 얼굴 중심 · 2 손·팔 후보 추가 · 3 작은 피부색 내부 후보까지 검사').pack(anchor='w')
        options = ttk.Frame(frame); options.pack(fill='x', pady=12)
        ttk.Label(options, text='컷 분할: Resolve 장면 컷 감지 · 공식 API').pack(side='left')
        ttk.Label(frame, text='SDR Rec.709 / CFR 전용. Resolve가 감지한 편집점을 그대로 사용합니다.\n'
                  '원본 파일은 유지합니다. 짧은 컷·디졸브·플래시는 수동 검토하세요.').pack(anchor='w')
        ttk.Label(frame, text='기본: 영상명_ResolveCut 프로젝트를 영상마다 생성합니다. 중복 시 _2, _3을 붙입니다.').pack(anchor='w',pady=(6,0))
        buttons = ttk.Frame(frame); buttons.pack(fill='x', pady=14)
        self.start = ttk.Button(buttons, text='내 컴퓨터로 시작 · DRT 만들기', command=self.begin); self.start.pack(side='left')
        self.copy = ttk.Button(buttons, text='Resolve 콘솔 명령 복사', command=self.console, state='disabled'); self.copy.pack(side='left', padx=10)
        self.apply_button = ttk.Button(buttons, text='노드 DRT 만들기', command=self.apply_grade, state='disabled'); self.apply_button.pack(side='left')
        ttk.Button(frame,text='웹앱 열기 · 프로젝트 / 씬 / 4K 컨펌',command=self.open_web).pack(anchor='w',pady=(0,8))
        ttk.Button(frame,text='사용 매뉴얼 · 폴더 구조 / 보정 / 공유 / 컨펌',command=self.open_manual).pack(anchor='w',pady=(0,8))
        self.bind('<F1>',lambda event:self.open_manual())
        self.progress = ttk.Progressbar(frame, mode='indeterminate'); self.progress.pack(fill='x')
        self.log = tk.Text(frame, height=13, wrap='word', font=('Malgun Gothic', 10)); self.log.pack(fill='both', expand=True, pady=12)
        gui_theme.apply(self,self.theme_style,self.theme,self.log)
        self.log.insert('end', '버전1은 9노드, 기본 버전2는 강도·계조·명암비를 조정하는 10노드입니다.\n'
                        + '\n'.join(f'{i}. {label}' for i,label in enumerate(WORKFLOW_LABELS,1))
                        + '\n컷 분석 버튼 한 번으로 노드 생성과 timeline.drt 저장까지 진행합니다.\n'
                        + '이름을 비우면 영상별 새 프로젝트를 자동 생성합니다. 전환 전 현재 프로젝트를 저장합니다.\n'
                        + '버전1은 9노드, 버전2는 명암비·균형 노드를 추가한 10노드입니다.\n')
        self.after(150, self.poll)
        self.file_drop = WindowsFileDrop(self, self.handle_file_drop)
        if not self.file_drop.enabled:
            self.log.insert('end', '파일 드래그 등록 실패: ' + self.file_drop.error + '\n')

    def open_manual(self):
        from .manual_document import local_copy
        try:path=local_copy()
        except (OSError,ValueError):
            messagebox.showerror('사용 매뉴얼','매뉴얼을 준비하지 못했습니다. 설치본과 임시 폴더 쓰기 권한을 확인하세요.');return
        if not webbrowser.open(path.resolve().as_uri()):messagebox.showinfo('사용 매뉴얼',str(path))

    def toggle_theme(self):
        self.theme='light' if self.light_mode.get() else 'dark'
        gui_theme.apply(self,self.theme_style,self.theme,self.log)
        try:gui_theme.remember(self.theme)
        except (OSError,ValueError) as exc:messagebox.showwarning('테마 저장',str(exc))

    def refresh_luts(self):
        if self.busy:return
        try:
            from . import session,lut_profiles,scene_ids
            source=Path(self.source.get())
            parent=next((p for p in source.parents if scene_ids.folder(p.name) is not None),None)
            root=parent.parent if parent else session.load().get('active_root')
            options=lut_profiles.catalog(root)['options'] if root else []
            self.lut_paths={'기본 LUT':'default',**{o['label']:str(Path(root)/'lut'/o['label']) for o in options if o['id']!='default'}}
            self.lut_menu['values']=tuple(self.lut_paths)+('개인 등록 DRX',)
        except Exception as exc:messagebox.showerror('LUT 목록 확인',str(exc))

    def selected_lut_profile(self):
        from . import lut_profiles,timeline_grade
        choice=self.lut_choice.get()
        if choice=='개인 등록 DRX':
            info=timeline_grade.validate_config()
            if not info:raise ValueError('타임라인 DRX를 먼저 등록하세요.')
            return lut_profiles.for_path(info['file'])
        if choice not in self.lut_paths:raise ValueError('LUT를 다시 선택하세요.')
        return lut_profiles.for_path(self.lut_paths[choice])

    def refresh_timeline_grade(self):
        from .timeline_grade import status
        try:
            info=status()['profile']
            self.finish_label.set(('마무리: '+info['label']+' · '+str(info['node_count'])+'노드 · OFF') if info else '타임라인 마무리 DRX: 미등록')
        except Exception as exc:self.finish_label.set('타임라인 DRX 확인 필요: '+str(exc))

    def pick_timeline_grade(self):
        if self.busy:return
        path=filedialog.askopenfilename(filetypes=[('타임라인 노드가 포함된 DRX','*.drx')])
        if path:
            try:
                from .timeline_grade import configure
                configure(path)
                self.refresh_timeline_grade()
            except Exception as exc:messagebox.showerror('타임라인 DRX 등록 실패',str(exc))

    def clear_timeline_grade(self):
        if self.busy:return
        from .timeline_grade import configure
        configure()
        self.refresh_timeline_grade()

    def open_web(self):
        from .web_jobs import command_prefix
        from .web_catalog import data_directory
        folder=data_directory();folder.mkdir(parents=True,exist_ok=True)
        path=folder/'launch.log'
        with path.open('ab') as stream:
            subprocess.Popen([*command_prefix(),'web','--open'],stdout=stream,stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.log.insert('end','웹앱 시작 요청: http://127.0.0.1:8970 / 실행 로그: '+str(path)+'\n')

    def row(self, frame, label, var, action):
        row = ttk.Frame(frame); row.pack(fill='x', pady=5)
        ttk.Label(row, text=label, width=12).pack(side='left')
        ttk.Entry(row, textvariable=var).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='선택', command=action).pack(side='left', padx=(7, 0))

    def pick(self, var, types=None):
        if var is self.source:
            values = filedialog.askopenfilenames(filetypes=types)
            if values:self.handle_file_drop(values)
            return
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
        if not paths:
            return False
        selected = list(dict.fromkeys(Path(p).resolve() for p in paths))
        if any(not path.is_file() or path.suffix.lower() not in ('.mov', '.mp4') for path in selected):
            self.log.insert('end', 'MOV 또는 MP4 영상 파일을 넣어주세요.\n')
            return False
        self.sources = selected
        self.source.set(' | '.join(str(p) for p in selected))
        self.bundle = None
        self.copy.config(state='disabled'); self.apply_button.config(state='disabled')
        self.log.insert('end', '원본 선택: ' + self.source.get() + '\n')
        self.log.see('end')
        return True

    def begin(self):
        try:
            level=self.selected_level()
            method=self.selected_recovery()
            profile=self.selected_lut_profile()
            target = self.target_options()
            values = self.sources if self.source.get() == ' | '.join(str(p) for p in self.sources) else [self.source.get()]
            sources = run_sources(values)
            if len(sources)>1 and target['project_name'] is not None:
                raise ValueError('여러 영상은 프로젝트 이름을 비워두세요. 영상별 이름으로 자동 생성합니다.')
            args = (self.source.get(), self.output.get(), parse_threshold(self.threshold.get()), int(self.minimum.get()), float(self.strength.get()))
            if (args[2] is not None and not 0 < args[2] < 1) or args[3] < 1 or not 0 <= args[4] <= 1:
                raise ValueError('임계값 auto/0~1, 최소 컷 1 이상, 강도 0~1 범위를 확인하세요.')
        except ValueError as exc:
            messagebox.showerror('설정 확인', str(exc)); return
        template=self.template.get()
        self.busy = True
        self.level_choice.config(state='disabled'); self.recovery_menu.config(state='disabled')
        self.start.config(state='disabled'); self.copy.config(state='disabled'); self.apply_button.config(state='disabled'); self.progress.start()
        def work():
            try:
                resolve=resolve_connection(require_project=target['use_current_project'])
                current_id=resolve.GetProjectManager().GetCurrentProject().GetUniqueId() if target['use_current_project'] else None
                for source in sources:
                    if current_id:
                        current=resolve.GetProjectManager().GetCurrentProject()
                        if not current or current.GetUniqueId()!=current_id:
                            raise RuntimeError('일괄 처리 중 대상 프로젝트가 바뀌어 중단했습니다.')
                    _,report = generate_drt(resolve,source,*args[1:],template=template,**target,
                        processing_level=level,timeline_profile=profile,recovery_method=method,
                        log=lambda msg:self.events.put(('log',msg)),
                        on_prepared=lambda folder:self.events.put(('prepared',folder)))
                    self.events.put(('log','DRT 저장: '+report['timeline_drt']))
                    remember_source(source)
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
                    self.level_choice.config(state='readonly'); self.recovery_menu.config(state='readonly')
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
        try:
            level=self.selected_level()
            method=self.selected_recovery()
            target = self.target_options()
        except ValueError as exc:
            messagebox.showerror('대상 확인', str(exc)); return
        bundle, template = self.bundle, self.template.get()
        self.busy = True
        self.level_choice.config(state='disabled'); self.recovery_menu.config(state='disabled')
        self.start.config(state='disabled'); self.copy.config(state='disabled'); self.apply_button.config(state='disabled'); self.progress.start()
        def work():
            try:
                resolve=resolve_connection(require_project=target['use_current_project'])
                report = apply(resolve, bundle, template, **target,processing_level=level,recovery_method=method)
                self.events.put(('log','적용 대상 프로젝트: '+report['project']))
                self.events.put(('applied', report['timeline_drt']))
            except Exception as exc:
                self.events.put(('error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def console(self):
        try:
            level=self.selected_level()
            method=self.selected_recovery()
            target = self.target_options()
        except ValueError as exc:
            messagebox.showerror('대상 확인', str(exc)); return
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
                f"(resolve, {str(self.bundle)!r}, {str(persistent_template.resolve())!r}, "
                f"project_name={target['project_name']!r}, use_current_project={target['use_current_project']!r}, processing_level={level!r}, recovery_method={method!r})")
        self.clipboard_clear(); self.clipboard_append(code)
        messagebox.showinfo('명령 복사', '명령에 선택한 프로젝트 모드가 포함되어 있습니다.\n이름이 비어 있으면 원본 영상명을 토대로 새 프로젝트를 만듭니다.')

    def target_options(self):
        current = self.use_current_project.get()
        name = self.project_name.get().strip()
        return dict(project_name=None if current or not name else name, use_current_project=current)

    def selected_recovery(self):
        return next((key for key,label in recovery_options.LABELS.items() if label==self.recovery_choice.get()),recovery_options.DEFAULT)

    def selected_level(self):
        value=self.processing_level.get()
        if not value:return 1
        return require_level(next((n for n,label in LABELS.items() if value==label),'invalid'))


if __name__ == '__main__':
    App().mainloop()
