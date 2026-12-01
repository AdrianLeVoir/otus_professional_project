#!/usr/bin/env python3
"""Извлечение только обычных файлов/каталогов; никаких ссылок, devices, traversal."""
import pathlib,tarfile,sys,secrets,hashlib,json,os
root=pathlib.Path(sys.argv[1]).resolve()
assert root.parent==pathlib.Path('/var/tmp') and root.name.startswith('otus-restic-stack-')
os.umask(0o077)
def safe_extract(archive,target,allowed):
    with tarfile.open(archive,'r:gz') as t:
        members=t.getmembers()
        assert len(members)<100000 and sum(x.size for x in members)<8*1024**3
        seen=set()
        for m in members:
            p=pathlib.PurePosixPath(m.name)
            assert not p.is_absolute() and '..' not in p.parts and allowed(p), 'Unexpected archive member'
            assert m.isdir() or m.isfile(), 'Nonregular archive member'
            assert m.name not in seen,'Duplicate archive path'
            seen.add(m.name)
        t.extractall(target,filter='data')
safe_extract(root/'backup.tar.gz',root,lambda p:str(p) in {'pgaf-state.txt','strapi_prod.dump','anna_web_source_uploads.tar.gz'})
assert 'pg_is_in_recovery=t' in (root/'pgaf-state.txt').read_text().splitlines()
source=root/'source';source.mkdir(mode=0o700)
safe_extract(root/'anna_web_source_uploads.tar.gz',source,lambda p:bool(p.parts) and p.parts[0]=='anna_web')
for x in ['frontend/package.json','frontend/Dockerfile','strapi/package.json','strapi/Dockerfile','compose/docker-compose.yml']:
    assert (source/'anna_web'/x).is_file()
uploads=source/'anna_web/strapi/public/uploads'
files=sorted(p for p in uploads.rglob('*') if p.is_file())
assert files
manifest={str(p.relative_to(uploads)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
(root/'media.json').write_text(json.dumps(manifest,ensure_ascii=False))
print('RESTORED_SOURCE_FILES='+str(sum(p.is_file() for p in source.rglob('*'))))
print('RESTORED_MEDIA_FILES='+str(len(files)))
print('SOURCE_AND_UPLOADS_SHA256='+hashlib.sha256((root/'anna_web_source_uploads.tar.gz').read_bytes()).hexdigest())
print('PG_DUMP_SHA256='+hashlib.sha256((root/'strapi_prod.dump').read_bytes()).hexdigest())
pw=secrets.token_hex(24)
(root/'db.env').write_text('POSTGRES_USER=postgres\nPOSTGRES_DB=strapi_prod\nPOSTGRES_PASSWORD='+pw+'\n')
v=dict(NODE_ENV='production',HOST='0.0.0.0',PORT='1337',DATABASE_CLIENT='postgres',DATABASE_HOST='db',DATABASE_PORT='5432',DATABASE_NAME='strapi_prod',DATABASE_USERNAME='postgres',DATABASE_SSL='false',DATABASE_PASSWORD=pw,APP_KEYS=secrets.token_hex(24)+','+secrets.token_hex(24),FLAG_NPS='false',FLAG_PROMOTE_EE='false')
for k in ['API_TOKEN_SALT','ADMIN_JWT_SECRET','JWT_SECRET','TRANSFER_TOKEN_SALT','ENCRYPTION_KEY']:v[k]=secrets.token_hex(24)
(root/'api.env').write_text(''.join(f'{k}={val}\n' for k,val in v.items()))
