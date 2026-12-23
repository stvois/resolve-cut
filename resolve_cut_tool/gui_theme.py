"""Native GUI colours and a local preference; importing never creates a window."""
from . import session

PALETTES={
    'dark':dict(bg='#101317',panel='#191e24',text='#e7ebee',muted='#929da9',edge='#3d4855',
                field='#14191e',accent='#eeb574',accent_text='#21180e',selected='#34566d'),
    'light':dict(bg='#f4f6f8',panel='#ffffff',text='#202a35',muted='#586777',edge='#bdc8d2',
                 field='#ffffff',accent='#925015',accent_text='#ffffff',selected='#cce3f4'),
}


def preference():
    return 'light' if session.load().get('gui_theme')=='light' else 'dark'


def remember(value):
    if value not in PALETTES:raise ValueError('테마를 확인하세요.')
    config=session.load();config['gui_theme']=value;session.save(config)


def apply(root,style,value,log=None):
    c=PALETTES[value];root.configure(background=c['bg'])
    style.theme_use('clam')
    style.configure('.',background=c['bg'],foreground=c['text'],bordercolor=c['edge'],
                    lightcolor=c['edge'],darkcolor=c['edge'],focuscolor=c['accent'])
    style.configure('TButton',background=c['panel'],padding=5)
    style.map('TButton',background=[('active',c['selected']),('disabled',c['bg'])],foreground=[('disabled',c['muted'])])
    for name in ('TEntry','TCombobox'):
        style.configure(name,fieldbackground=c['field'],background=c['panel'],foreground=c['text'],
                        insertcolor=c['text'],selectbackground=c['selected'],selectforeground=c['text'],arrowcolor=c['text'])
        style.map(name,fieldbackground=[('readonly',c['field']),('disabled',c['bg'])],
                  foreground=[('disabled',c['muted']),('readonly',c['text'])])
    style.map('TCheckbutton',background=[('active',c['bg'])],foreground=[('disabled',c['muted'])])
    style.configure('TProgressbar',background=c['accent'],troughcolor=c['field'])
    style.configure('TScrollbar',background=c['panel'],troughcolor=c['bg'],arrowcolor=c['text'])
    for option,key in (('background','field'),('foreground','text'),('selectBackground','selected'),('selectForeground','text')):
        root.option_add('*TCombobox*Listbox.'+option,c[key])
    if log is not None:log.configure(background=c['field'],foreground=c['text'],insertbackground=c['text'],
                                   selectbackground=c['selected'],selectforeground=c['text'],highlightbackground=c['edge'])
