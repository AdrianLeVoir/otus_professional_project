#!/usr/bin/env python3
"""Проверка восстановленного контента, медиа через Strapi и Next.js, изоляции."""
import subprocess,json,pathlib,sys,hashlib,urllib.parse
work=pathlib.Path(sys.argv[1]); project=sys.argv[2]
assert work.parent==pathlib.Path('/var/tmp') and work.name.startswith('otus-restic-stack-') and project.startswith('otus-restic-')
base=['docker','compose','-p',project,'-f',str(work/'compose.yml')]
def run(*a,stdin=None):
    return subprocess.run(base+list(a),input=stdin,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout
def sql(q):
    return run('exec','-T','-u','postgres','db','psql','-X','-v','ON_ERROR_STOP=1','-U','postgres','-d','strapi_prod','-Atq', '-c',q).decode().strip()
tables=int(sql("select count(*) from pg_tables where schemaname='public'"))
assert tables>=45
rows=sql("select count(*) from public.files")
assert int(rows)>0
media_rows=json.loads(sql("select coalesce(json_agg(json_build_object('url',url,'formats',formats) order by id),'[]') from public.files"))
urls=sorted({u for r in media_rows for u in [r['url']]+[v.get('url') for v in (r['formats'] or {}).values() if isinstance(v,dict)] if isinstance(u,str) and u.startswith('/uploads/')})
manifest=json.loads((work/'media.json').read_text())
checked=0
for url in urls:
    if not isinstance(url,str) or not url.startswith('/uploads/'):continue
    path=urllib.parse.unquote(url[len('/uploads/'):])
    assert path in manifest,'DB references media absent in backup'
    data=run('exec','-T','web','wget','-qO-','http://api:1337'+url)
    assert hashlib.sha256(data).hexdigest()==manifest[path],'Strapi media checksum mismatch'
    checked+=1
assert checked>0
# Проверить собственно Next.js, а не только контейнерную health-страницу.
page=run('exec','-T','web','wget','-qO-','http://127.0.0.1/')
assert b'<html' in page.lower() and len(page)>200
# Один контрольный файл через публичный маршрут Next.js /uploads.
url=next(x for x in urls if isinstance(x,str) and x.startswith('/uploads/'))
data=run('exec','-T','web','wget','-qO-','http://127.0.0.1'+url)
assert hashlib.sha256(data).hexdigest()==manifest[urllib.parse.unquote(url[len('/uploads/'):])]
# Проверка реального JSON API, используемого frontend, и контрольная запись с rollback.
site=json.loads(run('exec','-T','web','wget','-qO-','http://api:1337/api/site-setting'))
assert isinstance(site,dict) and site.get('data'), 'Strapi site-setting missing'
print('STRAPI_SITE_SETTING_API=PASS')
assert sql("BEGIN; CREATE TEMP TABLE otus_restore_probe(id int); INSERT INTO otus_restore_probe VALUES (42); SELECT id FROM otus_restore_probe; ROLLBACK;")=='42'
for service in ['db','api','web']:
    cid=run('ps','-q',service).decode().strip()
    x=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
    assert not x['HostConfig']['PortBindings']
    assert len(x['NetworkSettings']['Networks'])==1
    network=next(iter(x['NetworkSettings']['Networks']))
    assert json.loads(subprocess.check_output(['docker','network','inspect',network]))[0]['Internal'] is True
print('RESTORED_PUBLIC_TABLES='+str(tables))
print('RESTORED_DB_MEDIA_RECORDS='+rows)
print('HTTP_MEDIA_SHA256_MATCHES='+str(checked))
print('NEXTJS_HOME=HTTP_200')
print('NEXTJS_UPLOAD_SHA256=PASS')
print('STRAPI_MEDIA_HTTP=PASS')
print('POSTGRES_TRANSACTION=PASS')
print('NETWORK_ISOLATION=PASS')
print('FULLSTACK_RESTORE=PASS')
