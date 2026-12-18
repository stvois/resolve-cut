"""LAN review authentication, local certificates, and a scoped firewall setup script."""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import time
from datetime import datetime,timedelta,timezone
from pathlib import Path

NETWORKS=tuple(ipaddress.ip_network(s) for s in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8'))


def private_address(value):
    try:
        address=ipaddress.ip_address(value)
        return any(address in network for network in NETWORKS)
    except ValueError:return False


def addresses():
    found=[]
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.connect(('192.0.2.1',9));found.append(sock.getsockname()[0])
    except OSError:pass
    try:found.extend(item[4][0] for item in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
    except OSError:pass
    return list(dict.fromkeys(a for a in found if private_address(a) and not a.startswith('127.')))


def init_schema(store):
    for sql in (
        'CREATE TABLE IF NOT EXISTS lan_settings(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER,port INTEGER)',
        'INSERT OR IGNORE INTO lan_settings VALUES(1,0,8971)',
        'CREATE TABLE IF NOT EXISTS lan_users(username TEXT PRIMARY KEY,password TEXT,role TEXT,projects TEXT,enabled INTEGER)',
        'CREATE TABLE IF NOT EXISTS lan_sessions(token TEXT PRIMARY KEY,username TEXT,csrf TEXT,expires REAL)',
        'CREATE TABLE IF NOT EXISTS approval_events(id INTEGER PRIMARY KEY,project_id TEXT,scene INTEGER,actor TEXT,approved INTEGER,asset_id TEXT,revision TEXT,created REAL)'):
        store.query(sql)


def password_hash(password,salt=None):
    salt=salt or secrets.token_bytes(24)
    derived=hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,600000)
    return base64.b64encode(salt+derived).decode('ascii')


def check_password(password,stored):
    try:
        raw=base64.b64decode(stored,validate=True)
        if len(raw)!=56:return False
        return hmac.compare_digest(password_hash(password,raw[:24]),stored)
    except (ValueError,TypeError):return False


def save_user(store,username,password,role,projects):
    username=str(username or '').strip().casefold()
    if not re.fullmatch(r'[\w.-]{2,40}',username):raise ValueError('아이디는 2~40자의 문자·숫자·점·밑줄·하이픈으로 입력하세요.')
    if role not in ('viewer','reviewer'):raise ValueError('보기 또는 컨펌 권한을 선택하세요.')
    valid={p['id'] for p in store.projects()}
    if not isinstance(projects,list) or not projects or any(p not in valid for p in projects):
        raise ValueError('공유할 프로젝트를 하나 이상 선택하세요.')
    generated=not password;password=password or secrets.token_urlsafe(18)
    if not isinstance(password,str) or not 12<=len(password)<=256:raise ValueError('비밀번호는 12~256자로 입력하세요.')
    encoded=password_hash(password)
    with store.lock:
        db=store.connect()
        try:
            with db:
                db.execute('INSERT OR REPLACE INTO lan_users VALUES(?,?,?,?,1)',(username,encoded,role,json.dumps(list(dict.fromkeys(projects)))))
                db.execute('DELETE FROM lan_sessions WHERE username=?',(username,))
        finally:db.close()
    return dict(username=username,password=password if generated else None)


def users(store):
    rows=store.query('SELECT username,role,projects,enabled FROM lan_users ORDER BY username')
    for row in rows:row['projects']=json.loads(row['projects'])
    return rows


def revoke(store,username):
    username=str(username or '').strip().casefold()
    with store.lock:
        store.query('UPDATE lan_users SET enabled=0 WHERE username=?',(username,))
        store.query('DELETE FROM lan_sessions WHERE username=?',(username,))


def login(store,username,password):
    username=str(username or '').strip().casefold()
    row=store.query('SELECT * FROM lan_users WHERE username=?',(username,),one=True)
    if not isinstance(password,str) or len(password)>256:password=''
    # Unknown and disabled users still perform the password derivation.
    dummy=base64.b64encode(b'0'*56).decode()
    matched=check_password(password,row['password'] if row else dummy)
    if not row or not row['enabled'] or not matched:return None
    token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24)
    with store.lock:
        db=store.connect()
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                current=db.execute('SELECT password,role,enabled FROM lan_users WHERE username=?',(username,)).fetchone()
                if not current or not current['enabled'] or current['password']!=row['password']:return None
                db.execute('DELETE FROM lan_sessions WHERE expires<?',(time.time(),))
                db.execute('INSERT INTO lan_sessions VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),username,csrf,time.time()+8*3600))
        finally:db.close()
    return dict(token=token,csrf=csrf,username=username,role=current['role'])


def session(store,token):
    if not token or len(token)>128:return None
    row=store.query('SELECT u.username,u.role,u.projects,s.csrf FROM lan_sessions s JOIN lan_users u '
                    'ON u.username=s.username WHERE s.token=? AND s.expires>? AND u.enabled=1',
                    (hashlib.sha256(token.encode()).hexdigest(),time.time()),one=True)
    if row:row['projects']=json.loads(row['projects'])
    return row


def logout(store,token):
    store.query('DELETE FROM lan_sessions WHERE token=?',(hashlib.sha256(token.encode()).hexdigest(),))


def certificate(directory,ips):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    cert_path=directory/'certificate.pem';key_path=directory/'private-key.pem'
    wanted=set(ips)|{'127.0.0.1'};now=datetime.now(timezone.utc)
    cert=None
    try:
        existing=x509.load_pem_x509_certificate(cert_path.read_bytes())
        actual={str(ip) for ip in existing.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
        if wanted<=actual and existing.not_valid_after_utc>now+timedelta(days=7) and key_path.exists():cert=existing
    except (OSError,ValueError,x509.ExtensionNotFound):pass
    if cert is None:
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Resolve Cut LAN Review')])
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
              .not_valid_after(now+timedelta(days=365)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(a)) for a in sorted(wanted)]),critical=False)
              .sign(key,hashes.SHA256()))
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        os.chmod(key_path,0o600)
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_path,key_path)
    return context,cert.fingerprint(hashes.SHA256()).hex(':')


def firewall_script(directory,program,port):
    quoted="'"+str(Path(program).resolve()).replace("'","''")+"'"
    script='''# ResolveCut managed LAN review rule; run in Administrator PowerShell.
$ErrorActionPreference = 'Stop'
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator PowerShell is required.' }
$taskName = 'ResolveCut-LAN-Review'
$taskGroup = 'ResolveCut LAN Review'
$taskProgram = __PROGRAM__
$taskPort = __PORT__
$taskExisting = Get-NetFirewallRule -Name $taskName -ErrorAction SilentlyContinue
if ($taskExisting -and $taskExisting.Group -ne $taskGroup) { throw 'An unrelated firewall rule has the same name. No change made.' }
if ($taskExisting) {
  Set-NetFirewallRule -Name $taskName -Enabled True -Direction Inbound -Action Allow -Protocol TCP -LocalPort $taskPort -RemoteAddress LocalSubnet -Profile Private -Program $taskProgram -EdgeTraversalPolicy Block
} else {
  New-NetFirewallRule -Name $taskName -DisplayName 'Resolve Cut LAN review (Private / LocalSubnet)' -Group $taskGroup -Enabled True -Direction Inbound -Action Allow -Protocol TCP -LocalPort $taskPort -RemoteAddress LocalSubnet -Profile Private -Program $taskProgram -EdgeTraversalPolicy Block
}
Get-NetFirewallRule -Name $taskName | Select-Object Name,Enabled,Profile,Direction,Action
'''.replace('__PROGRAM__',quoted).replace('__PORT__',str(int(port)))
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    target=directory/'Enable-LAN-Firewall.ps1';target.write_text(script,encoding='utf-8-sig')
    return target
