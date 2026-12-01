#!/usr/bin/env python3
"""Отдельный управляемый failover Anna Web. Только сервисный fencing, не fencing VPS."""
import argparse, datetime, fcntl, getpass, hashlib, json, os, pathlib, subprocess, sys, tempfile, time
import control as c
P=c.STATE/'failover.json'
COLD=['otus-anna-dr-web-1','otus-anna-dr-api-1']
MAIN=c.HOSTS['methida']['containers']
PRIMARY='192.0.2.10'
BACKUP='172.21.0.1'
def require(ok,msg):
 if not ok: raise RuntimeError(msg)
def event(d,name,**extra):
 row={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'phase':name,**extra}
 d.setdefault('events',[]).append(row);c.save(P,d);c.info('OTUS_EVENT',json.dumps(row,ensure_ascii=False))
def play(name,h,vars=None,check=False):
 env=dict(os.environ,ANSIBLE_CONFIG=str(c.PLAYBOOKS/'ansible.cfg'),ANSIBLE_NOCOLOR='1')
 args=[str(c.ANSIBLE),'-i',str(c.PLAYBOOKS/'inventory.yml'),str(c.PLAYBOOKS/name),'--limit',h]
 v={'otus_apply':not check,**(vars or {})}
 # Пароли только в приватном временном файле tmpfs; no_log на задачах NPM.
 with tempfile.NamedTemporaryFile(mode='w',prefix='otus-dr-vars-',suffix='.json',dir='/dev/shm') as f:
  json.dump(v,f);f.flush()
  args+=['-e','@'+f.name]
  if check: args+=['--check']
  c.info('ANSIBLE_PLAYBOOK',name,'LIMIT',h,'CHECK',check)
  subprocess.run(args,cwd=c.PLAYBOOKS,env=env,stdin=subprocess.DEVNULL,check=True)
def policies():
 return {n:c.root('methida','docker','inspect',n,'--format','{{.HostConfig.RestartPolicy.Name}} {{.HostConfig.RestartPolicy.MaximumRetryCount}}')[1] for n in MAIN}
def ids():
 return {n:c.root('methida','docker','inspect',n,'--format','{{.Id}}')[1] for n in MAIN}
def cold_running():
 cs=c.containers('nyx')
 return any(cs.get(n)=='running' for n in COLD)
def edge_state():
 # Только чтение SQLite. Изменения — исключительно через официальный NPM API.
 code="""import sqlite3,json,hashlib
c=sqlite3.connect('file:/home/otus-admin/npm/data/database.sqlite?mode=ro',uri=True);c.row_factory=sqlite3.Row
out=[]
for r in c.execute('select * from proxy_host where id in (30,40) and is_deleted=0 order by id'):
 d=dict(r);a=d['advanced_config'];n=a.count('http://192.0.2.10:1337');b=a.count('http://172.21.0.1:18991')
 d['advanced_config']=a.replace('http://172.21.0.1:18991','http://192.0.2.10:1337')
 for k in ('forward_host','forward_port','modified_on','meta'):d.pop(k,None)
 out.append(dict(id=r['id'],domains=json.loads(r['domain_names']),host=r['forward_host'],port=r['forward_port'],old_api=n,new_api=b,enabled=r['enabled'],scheme=r['forward_scheme'],locations=json.loads(r['locations'] or '[]'),fingerprint=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()))
print(json.dumps(out))
"""
 rows=json.loads(c.root('rhea','python3','-c',code)[1])
 require(len(rows)==2,'NPM: не найдены ровно два proxy host')
 for r,i,domain,p,b,n in zip(rows,[30,40],['anna.example.invalid','admin.anna.example.invalid'],[80,1337],[18990,18991],[8,0]):
  require(r['id']==i and r['domains']==[domain] and r['enabled']==1 and r['scheme']=='http' and r['locations']==[],'NPM: unexpected route')
  require((r['host']==PRIMARY and r['port']==p and r['old_api']==n and r['new_api']==0) or (r['host']==BACKUP and r['port']==b and r['new_api']==n and r['old_api']==0),'NPM: неожиданный upstream')
  conf=c.root('rhea','docker','exec','npm-app-1','cat','/data/nginx/proxy_host/'+str(i)+'.conf')[1]
  import re
  require(bool(re.search(r'set\s+\$server\s+"'+re.escape(r['host'])+r'";',conf)) and bool(re.search(r'set\s+\$port\s+'+str(r['port'])+r';',conf)),'NPM DB / nginx config расходятся')
  require(conf.count('http://192.0.2.10:1337')==r['old_api'] and conf.count('http://172.21.0.1:18991')==r['new_api'],'NPM API routes mismatch')
 return rows
def edge_assert(d,target=None):
 rows=edge_state()
 require([r['fingerprint'] for r in rows]==d['edge_fingerprints'],'Настройки NPM изменились извне; требуется проверка')
 if target:require(all(r['host']==target for r in rows),'NPM: не все маршруты на целевом узле')
 return rows
def credentials():
 identity=input('Локальный логин NPM (не Identity): ').strip()
 secret=getpass.getpass('Локальный пароль NPM: ')
 require(bool(identity and secret),'Требуется локальная авторизация NPM')
 return {'npm_identity':identity,'npm_secret':secret}
def edge_switch(d,auth,target):
 edge_assert(d)
 play('09-edge-switch.yml','rhea',{**auth,'edge_action':target})
 edge_assert(d,BACKUP if target=='nyx' else PRIMARY)
def media(h):
 path='/var/lib/docker/volumes/anna-prod_uploads/_data' if h=='methida' else '/var/lib/otus-anna-dr/uploads'
 code="""import os,hashlib,json,sys,pathlib
p=pathlib.Path(sys.argv[1]);assert p.is_dir()
entries=[]
for f in sorted(p.rglob('*')):
 if f.is_symlink():raise RuntimeError('symlink not supported')
 if f.is_dir():continue
 assert f.is_file()
 h=hashlib.sha256()
 with f.open('rb') as s:
  for b in iter(lambda:s.read(1024*1024),b''):h.update(b)
 entries.append([str(f.relative_to(p)),h.hexdigest()])
assert entries
print(json.dumps({'count':len(entries),'sha256':hashlib.sha256(json.dumps(entries,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()}))
"""
 return json.loads(c.root(h,'python3','-c',code,path)[1])
def media_equal():
 a,b=media('methida'),media('nyx')
 c.info('UPLOADS_METHIDA',a,'UPLOADS_NYX',b)
 require(a==b,'Uploads расходятся. Не выполнять failback без согласования файлов; данные не удаляются.')
 return a
def nyx_writer():
 r=c.roles();m,n=r['methida'],r['nyx']
 return (m['assigned_group_state']=='demoted' and m['health']==0 and n['health']==1 and n['current_group_state'] in ['wait_primary','primary'] and n['assigned_group_state']==n['current_group_state'] and c.pg('nyx')=='f|off' and all(c.containers('methida').get(x)=='exited' for x in MAIN))
def baseline():
 c.topology()
 c.play('00-preflight.yml','otus_nodes',check=True)
 c.play('05-validation.yml','otus_nodes:localhost')
 require(not cold_running(),'Nyx DR уже запущен')
 require(c.active('rhea','otus-anna-dr-forward.service'),'DR transport не работает')
 subprocess.run(['bash',str(c.PLAYBOOKS.parent.parent/'scripts/otus-anna-image-parity.sh')],check=True)
 d=c.snapshot('methida')
 require(set(d['containers'])==set(MAIN),'Неполный основной стек')
 require(set(d['timers'])==set(x+'.timer' for x in c.HOSTS['methida']['timers']),'Таймеры не в исходном состоянии')
 p=policies();require(all(v in ['unless-stopped 0','always 0','no 0','on-failure 0'] for v in p.values()),'Неподдерживаемые restart policies')
 d['restart_policies']={n:v.split()[0] for n,v in p.items()}
 d['container_ids']=ids()
 rows=edge_state();require(all(r['host']==PRIMARY for r in rows),'NPM уже переключён')
 d['edge_fingerprints']=[r['fingerprint'] for r in rows]
 d['mode']='service-failover'
 c.info('Проверка медиа до финальной синхронизации: ',media('methida'),media('nyx'))
 s=c.root('nyx','python3','/var/lib/otus-anna-dr/otus-dr-control.py','status')[1]
 require(all(x in s for x in ['COMPOSE_EXISTS=True','SECRETS_MODE_0600=True','UPLOADS_PRESENT=True','POSTGRES_HEALTHY=True','COMPOSE_VALID=True']), 'Cold standby not ready')
 c.info('CHECK: topology, TLS, image parity, NPM DB/config, private tunnel, standby readiness — OK')
 return d
def failover(check,authcheck):
 require(not list(c.STATE.glob('*.json')),'Есть незавершённый инцидент. Сначала восстановить.')
 d=baseline()
 if check:
  play('07-service-fence.yml','methida',{'incident':d,'fence_action':'fence','restart_policies':d['restart_policies']},check=True)
  play('08-dr-application.yml','nyx',{'dr_action':'start'},check=True)
  if authcheck:play('09-edge-switch.yml','rhea',{**credentials(),'edge_action':'check'})
  c.info('CHECK ONLY: production не изменён. NPM auth '+('PASS' if authcheck else 'не проверялась; используйте --check --auth-check'))
  return
 auth=credentials()
 play('09-edge-switch.yml','rhea',{**auth,'edge_action':'check'})
 require(input('Подтвердите остановку основного стека. Введите FAILOVER-NYX: ')=='FAILOVER-NYX','Отменено')
 require(ids()==d['container_ids'] and policies()=={n:v+' 0' for n,v in d['restart_policies'].items()},'Контейнеры изменились')
 edge_assert(d,PRIMARY);c.topology()
 c.save(P,d);event(d,'fault_begin')
 play('07-service-fence.yml','methida',{'incident':d,'fence_action':'fence','restart_policies':d['restart_policies']})
 c.play('01-отказ.yml','methida',d)
 require(ids()==d['container_ids'] and all(v=='no 0' for v in policies().values()),'Service fencing не подтверждён')
 event(d,'service_fenced')
 play('10-final-upload-sync.yml','methida')
 d['uploads_baseline']=media_equal();event(d,'uploads_synced')
 c.wait_for(nyx_writer,'Nyx: единственный writer (PGAF wait_primary или primary)',240)
 event(d,'database_failover')
 d['dr_start_attempted']=True;event(d,'dr_start_begin')
 play('08-dr-application.yml','nyx',{'dr_action':'start'})
 event(d,'dr_app_ready')
 d['edge_attempted']=True;event(d,'edge_switch_begin')
 edge_switch(d,auth,'nyx')
 play('11-dr-validation.yml','nyx:rhea:localhost')
 require(nyx_writer(),'Fencing или роль БД изменились')
 c.verify_observability()
 event(d,'failover_complete')
 start=datetime.datetime.fromisoformat(d['events'][0]['utc'])
 end=datetime.datetime.fromisoformat(d['events'][-1]['utc'])
 c.info('FAILOVER=PASS; время от запуска отказа до полной проверки:',round((end-start).total_seconds(),2),'сек. Не точный RTO. Calendar Bot не резервируется.')
 c.info('Не изменяйте uploads в ходе демонстрации; failback блокируется при расхождении. Запустить 11-failback-methida.sh для возврата.')
def failback(check):
 require(P.is_file(),'Активный failover не найден')
 d=json.loads(P.read_text())
 require(d.get('mode')=='service-failover' and d['host']=='methida','Неверное состояние')
 require(ids()==d['container_ids'],'Основные контейнеры были пересозданы; нужна ручная диагностика')
 edge_assert(d)
 if check:
  c.info('CHECK ONLY: состояние сохранено, NPM fingerprint совпадает; failback не выполнялся')
  if d.get('dr_start_attempted'):media_equal()
  return
 auth=credentials() if d.get('edge_attempted') else None
 if auth:play('09-edge-switch.yml','rhea',{**auth,'edge_action':'check'})
 if d.get('dr_start_attempted'):media_equal()
 require(input('Подтвердите обратное переключение. Введите FAILBACK-METHIDA: ')=='FAILBACK-METHIDA','Отменено')
 event(d,'failback_begin')
 if d.get('dr_start_attempted'):
  play('08-dr-application.yml','nyx',{'dr_action':'stop'})
  require(not cold_running(),'DR Web/API всё ещё запущены')
  media_equal();event(d,'dr_app_stopped')
 c.play('02-восстановление.yml','methida',d,'database')
 c.wait_for(lambda:c.pg('methida') in ['f|off','t|on'],'Methida PostgreSQL отвечает',180)
 def stable():
  r=c.roles()
  return ((c.role_ok(r,'methida','primary') and c.role_ok(r,'nyx','secondary') and c.pg('methida')=='f|off' and c.pg('nyx')=='t|on') or (c.role_ok(r,'nyx','primary') and c.role_ok(r,'methida','secondary') and c.pg('nyx')=='f|off' and c.pg('methida')=='t|on'))
 c.wait_for(stable,'PGAF rejoin',300)
 r=c.roles()
 if c.role_ok(r,'nyx','primary'):
  def aligned():
   r=c.roles();return c.role_ok(r,'nyx','primary') and c.role_ok(r,'methida','secondary') and r['methida']['reported_lsn']==r['nyx']['reported_lsn'] and r['methida']['reported_tli']==r['nyx']['reported_tli']
  c.wait_for(aligned,'LSN и timeline совпадают',180)
  c.play('03-switchover.yml','aletheia',d)
 c.wait_for(lambda:bool(c.topology()),'Исходная топология',300)
 event(d,'database_failback')
 c.play('02-восстановление.yml','methida',d,'application')
 if auth:edge_switch(d,auth,'methida')
 else:edge_assert(d,PRIMARY)
 play('07-service-fence.yml','methida',{'incident':d,'fence_action':'unfence','restart_policies':d['restart_policies']})
 c.play('02-восстановление.yml','methida',d,'finish')
 c.play('05-validation.yml','otus_nodes:localhost')
 c.topology();c.verify_observability()
 require(not cold_running(),'DR stack не остановлен')
 require(all(c.active('methida',u) for u in d['timers']),'Таймеры не восстановлены')
 require(policies()=={n:v+' 0' for n,v in d['restart_policies'].items()},'Restart policy не восстановлены')
 event(d,'failback_complete')
 c.save(c.LOG/('failover-report-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json'),d)
 P.unlink();c.info('FAILBACK=PASS')
def main():
 require(PRIMARY!='192.0.2.'+'10' and c.IP['nyx']!='192.0.2.'+'20','Сначала настройте локальный экземпляр через configure.py')
 p=argparse.ArgumentParser();p.add_argument('action',choices=['failover','failback']);p.add_argument('--check',action='store_true');p.add_argument('--auth-check',action='store_true');a=p.parse_args()
 require(not a.auth_check or (a.check and a.action=='failover'),'--auth-check только с failover --check')
 with (c.STATE/'lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  if a.action=='failover':failover(a.check,a.auth_check)
  else:failback(a.check)
if __name__=='__main__':
 try:main()
 except (Exception,KeyboardInterrupt) as e:
  c.info('STOP/ERROR:',str(e));c.info('Состояние инцидента (если создано) сохранено. Не запускать другой сценарий до failback.');sys.exit(1)
