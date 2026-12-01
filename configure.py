#!/usr/bin/env python3
"""Создаёт локальный экземпляр конфигурации из обезличенных шаблонов."""
import argparse, ipaddress, json, os, pathlib, re, shutil, tempfile
ROOT=pathlib.Path(__file__).resolve().parent
def validate(c):
    required={'methida_ip','nyx_ip','rhea_ip','aletheia_ip','public_domain','admin_domain','ssh_user'}
    if set(c)!=required: raise ValueError('Ожидаются ключи: '+', '.join(sorted(required)))
    for k in ('methida_ip','nyx_ip','rhea_ip','aletheia_ip'):
        a=ipaddress.IPv4Address(c[k])
        if str(a).startswith('192.0.2.') or a.is_loopback or a.is_unspecified or a.is_multicast:
            raise ValueError('Укажите реальный IPv4 в '+k)
    if len({c[k] for k in ('methida_ip','nyx_ip','rhea_ip','aletheia_ip')})!=4: raise ValueError('Адреса узлов должны отличаться')
    for k in ('public_domain','admin_domain'):
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}',c[k]) or c[k].endswith('.invalid'):
            raise ValueError('Укажите реальный домен в '+k)
    if c['public_domain']==c['admin_domain']:raise ValueError('Домены должны различаться')
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',c['ssh_user']):raise ValueError('Недопустимый SSH user')
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('config',type=pathlib.Path)
    args=parser.parse_args()
    c=json.loads(args.config.read_text());validate(c)
    os.umask(0o077)
    target=ROOT/'.runtime'
    if target.exists(): raise SystemExit('.runtime уже существует; не перезаписываем активное окружение')
    stage=pathlib.Path(tempfile.mkdtemp(prefix='.runtime-build-',dir=ROOT))
    try:
        pairs={'192.0.2.10':c['methida_ip'],'192.0.2.20':c['nyx_ip'],'192.0.2.30':c['rhea_ip'],'192.0.2.40':c['aletheia_ip'],'admin.anna.example.invalid':c['admin_domain'],'anna.example.invalid':c['public_domain'],'otus-admin':c['ssh_user']}
        for directory in ('ansible/defense','scripts/defense'):
            for source in (ROOT/directory).rglob('*'):
                if not source.is_file() or source.suffix not in ('.sh','.py','.yml','.yaml','.cfg'):continue
                dst=stage/source.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True)
                text=source.read_text()
                # Одновременная замена не меняет уже подставленные значения.
                pattern=re.compile('|'.join(re.escape(k) for k in sorted(pairs,key=len,reverse=True)))
                dst.write_text(pattern.sub(lambda m:pairs[m.group(0)],text))
                dst.chmod(0o700 if source.suffix=='.sh' else 0o600)
        dst=stage/'scripts/otus-anna-image-parity.sh';dst.write_text((ROOT/'scripts/otus-anna-image-parity.sh').read_text());dst.chmod(0o700)
        (stage/'ansible/defense/.configured').touch(mode=0o600)
        (stage/'scripts/defense/Журналы').mkdir(mode=0o700)
        (stage/'scripts/defense/Состояние').mkdir(mode=0o700)
        stage.rename(target)
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True)
        raise
    print('Локальное окружение:',target)
if __name__=='__main__':main()
