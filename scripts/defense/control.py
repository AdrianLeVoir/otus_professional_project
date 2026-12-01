#!/usr/bin/env python3
"""OTUS: изолированные отказы сервисов, без остановки хостов."""
import argparse, datetime, fcntl, json, os, pathlib, shlex, subprocess, sys, time, tempfile
ROOT=pathlib.Path(__file__).resolve().parent
STATE=ROOT/'Состояние'
LOG=ROOT/'Журналы'
for d in (STATE,LOG): d.mkdir(mode=0o700,exist_ok=True)
os.umask(0o077)
HOSTS={
 'methida':dict(containers=['anna-prod-calendar-bot-1','anna-prod-web-1','anna-prod-api-1','anna-prod-db-1'],
 timers=['anna-deploy','otus-anna-backup','otus-dr-uploads-sync'], services=[]),
 'nyx':dict(containers=['otus-anna-dr-web-1','otus-anna-dr-api-1','anna-standby-db-1'],
 timers=['otus-pgaf-archive-aletheia','otus-pgaf-monitor-restic-verify','otus-pgaf-monitor-startup-drill','otus-pgaf-pitr-periodic-drill','otus-pgaf-wal-partial-quarantine','otus-pgaf-wal-restic','otus-pgaf-wal-restore-verify','otus-vault-mirror'],services=[]),
 'rhea':dict(containers=[],timers=['otus-pgaf-encrypted-mirror-autopull','otus-pgaf-escrow-restore-drill','otus-pgaf-mirror-scrub'],services=['otus-anna-dr-forward.service']),
 'aletheia':dict(containers=[],timers=['anna-web-standby-backup','otus-aletheia-restore-verify','otus-pgaf-monitor-offsite','otus-pgaf-monitor-wal-sync'],services=['otus-pgaf-monitor-wal-receive.service','pgaf-monitor.service'])
}
DB={'methida':'anna-prod-db-1','nyx':'anna-standby-db-1'}
IP={'methida':'192.0.2.10','nyx':'192.0.2.20'}
MON='/var/lib/postgresql/monitor'
ANSIBLE=pathlib.Path(os.environ.get('ANSIBLE_PLAYBOOK') or __import__('shutil').which('ansible-playbook') or str(pathlib.Path.home()/'.local/bin/ansible-playbook'))
PLAYBOOKS=ROOT.parent.parent/'ansible/defense'
def play(name,h,d=None,phase=None,check=False):
 if not ANSIBLE.is_file(): raise RuntimeError('ansible-playbook не найден: '+str(ANSIBLE))
 env=dict(os.environ,ANSIBLE_CONFIG=str(PLAYBOOKS/'ansible.cfg'),ANSIBLE_NOCOLOR='1')
 args=[str(ANSIBLE),'-i',str(PLAYBOOKS/'inventory.yml'),str(PLAYBOOKS/name),'--limit',h]
 v={'otus_apply':not check}
 if d is not None: v['incident']=d
 if phase: v['recovery_phase']=phase
 with tempfile.NamedTemporaryFile(mode='w',prefix='otus-vars-',suffix='.json',dir=LOG) as f:
  json.dump(v,f);f.flush()
  args+=['-e','@'+f.name]
  if check: args+=['--check']
  info('ANSIBLE_PLAYBOOK',name,'LIMIT',h,'PHASE',phase or '-', 'CHECK',check)
  # rc=4: Ansible UNREACHABLE. Повторять только идемпотентные фазы/проверки.
  safe_retry=check or name in ('00-preflight.yml','02-восстановление.yml','05-validation.yml')
  for attempt in range(1,4 if safe_retry else 2):
   result=subprocess.run(args,cwd=PLAYBOOKS,env=env,stdin=subprocess.DEVNULL)
   if result.returncode==0:return
   if result.returncode!=4 or not safe_retry or attempt==3:result.check_returncode()
   info('ANSIBLE_TRANSPORT_RETRY',name,h,'PHASE',phase or '-', 'attempt',attempt+1)
   time.sleep(8*attempt)

def stamp(d,phase,**details):
 row={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'phase':phase,**details}
 d.setdefault('events',[]).append(row)
 save(STATE/(d['host']+'.json'),d)
 info('OTUS_EVENT',json.dumps(row,ensure_ascii=False))

def info(*x): print(*x,flush=True)
def ssh(h,cmd,timeout=40,check=True):
 args=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=8','-o','StrictHostKeyChecking=yes']
 if h in ('methida','rhea'): args+=['-J','nyx']
 p=subprocess.run(args+[h,cmd],text=True,capture_output=True,timeout=timeout)
 if p.returncode==255 or (p.returncode and check): raise RuntimeError(f'{h}: {cmd}: {p.stderr.strip()} {p.stdout.strip()}')
 return p.returncode,p.stdout.strip()
def root(h,*args,timeout=60,check=True):
 return ssh(h,'sudo -n '+shlex.join(args),timeout=timeout,check=check)
def active(h,u):
 return root(h,'systemctl','is-active',u,check=False)[1]=='active'
def containers(h):
 out=root(h,'docker','ps','-a','--format','{{.Names}} {{.State}}')[1]
 return dict(line.split(None,1) for line in out.splitlines() if line)
def pg(h):
 return root(h,'docker','exec','-u','postgres',DB[h],'psql','-U','postgres','-Atqc',"select pg_is_in_recovery(),current_setting('transaction_read_only');",'postgres',check=False)[1]
def roles():
 out=root('aletheia','-u','postgres','pg_autoctl','show','state','--pgdata',MON,'--json')[1]
 rows=json.loads(out)
 result={h:next(x for x in rows if x['nodehost']==ip) for h,ip in IP.items()}
 if len(rows)!=2: raise RuntimeError('Неожиданный состав PGAF.')
 return result
def role_ok(r,h,want):
 x=r[h]
 return x['current_group_state']==want and x['assigned_group_state']==want and x['health']==1
def topology():
 r=roles()
 if not(role_ok(r,'methida','primary') and role_ok(r,'nyx','secondary') and pg('methida')=='f|off' and pg('nyx')=='t|on'): raise RuntimeError('Не восстановлена исходная топология primary/secondary.')
 info('PGAF: Methida primary RW, Nyx secondary RO')
 return r
def wait_for(fn,label,seconds=180):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  try:
   if fn(): info(label,'OK');return
  except (RuntimeError,ValueError,StopIteration,subprocess.TimeoutExpired): pass
  time.sleep(5)
 raise RuntimeError(label+': таймаут. Не форсировать; повторить восстановление после диагностики.')
def health(h,n):
 return root(h,'docker','inspect',n,'--format','{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}',check=False)[1]
def save(path,data):
 tmp=path.with_suffix('.tmp')
 with tmp.open('w') as f: json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
 os.replace(tmp,path)
def snapshot(h):
 cfg=HOSTS[h]; cs=containers(h)
 required={'methida':['anna-prod-db-1','anna-prod-web-1','anna-prod-api-1','anna-prod-calendar-bot-1','anna-prod-alloy-1'],'nyx':['anna-standby-db-1'],'rhea':['npm-app-1','prometheus','grafana','loki','alertmanager'],'aletheia':[]}[h]
 if any(cs.get(n)!='running' for n in required): raise RuntimeError('Обязательные контейнеры не в running: '+str(required))
 if h=='nyx' and any(cs.get(n)=='running' for n in cfg['containers'][:2]): raise RuntimeError('Nyx уже обслуживает DR Web/API; учебный отказ запрещён.')
 timers=[t+'.timer' for t in cfg['timers'] if active(h,t+'.timer')]
 services=[u for u in cfg['services'] if active(h,u)]
 if h=='aletheia' and 'pgaf-monitor.service' not in services: raise RuntimeError('Monitor не активен.')
 if h=='rhea' and 'otus-anna-dr-forward.service' not in services: raise RuntimeError('DR tunnel не активен.')
 data={'host':h,'created':datetime.datetime.now(datetime.timezone.utc).isoformat(),'containers':[n for n in cfg['containers'] if cs.get(n)=='running'],'timers':timers,'services':services,'rules':[]}
 if h=='rhea':
  npmip=root(h,'docker','inspect','npm-app-1','--format','{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')[1]
  if npmip!='172.21.0.2': raise RuntimeError('NPM IP изменился, требуется актуализация.')
  for i,domain in [(30,'anna.example.invalid'),(40,'admin.anna.example.invalid')]:
   conf=root(h,'docker','exec','npm-app-1','cat',f'/data/nginx/proxy_host/{i}.conf')[1]
   if domain not in conf or IP['methida'] not in conf: raise RuntimeError('Маршруты NPM изменились.')
  for chain,dest,ports in [('DOCKER-USER',IP['methida'],'80,1337'),('INPUT','172.21.0.1','18990,18991')]:
   data['rules'].append([chain,'-s',npmip+'/32','-d',dest+'/32','-p','tcp','-m','multiport','--dports',ports,'-m','comment','--comment','OTUS-DEFENSE-ANNA-ONLY','-j','REJECT','--reject-with','tcp-reset'])
 for r in data['rules']:
  if root(h,'iptables','-w','-C',*r,check=False)[0]==0: raise RuntimeError('Правило теста уже существует; требуется ручная диагностика.')
 return data
def rule(h,r,add):
 exists=root(h,'iptables','-w','-C',*r,check=False)[0]==0
 if add and not exists: root(h,'iptables','-w','-I',r[0],'1',*r[1:])
 if not add and exists: root(h,'iptables','-w','-D',*r)
def stop(h,data):
 stamp(data,'fault_begin')
 play('01-отказ.yml',h,data)
 for n in data['containers']:
  if containers(h).get(n)=='running': raise RuntimeError(n+' всё ещё running')
 for u in data['services']+data['timers']:
  if active(h,u): raise RuntimeError(u+' всё ещё active')
 verify_observability()
 stamp(data,'fault_applied')
 info('FAULT APPLIED',h)
def verify_observability():
 for host,names in [('rhea',['npm-app-1','prometheus','grafana','loki','alertmanager','blackbox-exporter','node-exporter']),('methida',['anna-prod-alloy-1'])]:
  cs=containers(host)
  if any(cs.get(n)!='running' for n in names): raise RuntimeError('Observability: обязательный контейнер не running на '+host)
 info('OBSERVABILITY: контейнеры NPM, Grafana, Prometheus, Loki, Alertmanager, exporters, Alloy running')
 p=subprocess.run(['curl','-sS','--max-time','10','-o','/dev/null','-w','%{http_code}', 'https://anna.example.invalid/'],capture_output=True,text=True)
 info('PUBLIC_HTTP='+ (p.stdout.strip() or '000'))
def restore(h,d):
 stamp(d,'recovery_begin')
 play('02-восстановление.yml',h,d,'dependencies')
 if h=='methida':
  if not active('aletheia','pgaf-monitor.service'): raise RuntimeError('PGAF monitor недоступен.')
  if DB[h] in d['containers']:
   play('02-восстановление.yml',h,d,'database')
   wait_for(lambda:pg(h) in ('t|on','f|off'), 'PostgreSQL Methida отвечает',180)
   def stable():
    r=roles()
    return (role_ok(r,'methida','primary') and role_ok(r,'nyx','secondary') and pg('methida')=='f|off' and pg('nyx')=='t|on') or (role_ok(r,'nyx','primary') and role_ok(r,'methida','secondary') and pg('nyx')=='f|off' and pg('methida')=='t|on')
   wait_for(stable,'Стабильная топология после rejoin',240)
   stamp(d,'database_rejoin')
   r=roles()
   if role_ok(r,'nyx','primary'):
    if r['methida']['reported_lsn']!=r['nyx']['reported_lsn'] or r['methida']['reported_tli']!=r['nyx']['reported_tli']: raise RuntimeError('LSN/TLI не совпадают; повторить после синхронизации.')
    info('Управляемый PGAF switchover обратно на Methida')
    play('03-switchover.yml','aletheia',d)
   wait_for(lambda: bool(topology()),'Исходная топология',240)
  stamp(d,'database_topology_restored')
  play('02-восстановление.yml',h,d,'application')
 elif h=='nyx':
  play('02-восстановление.yml',h,d,'database')
  wait_for(lambda:bool(topology()),'Репликация восстановлена',240)
  stamp(d,'database_topology_restored')
  play('02-восстановление.yml',h,d,'application')
 elif h=='aletheia':
  wait_for(lambda:bool(topology()),'PGAF monitor и репликация',240)
  stamp(d,'database_topology_restored')
 play('02-восстановление.yml',h,d,'finish')
 for u in d['timers']+d['services']:
  if not active(h,u): raise RuntimeError(u+' не active')
 for spec in d['rules']:
  rc,_=root(h,'iptables','-w','-C',*spec,check=False)
  if rc!=1: raise RuntimeError('Правило аварии осталось или проверка iptables не удалась')
 topology()
 verify_observability()
 def public_ok():
  p=subprocess.run(['curl','-fsS','--max-time','12','-o','/dev/null','-w','%{http_code} %{ssl_verify_result}', 'https://anna.example.invalid/'],capture_output=True,text=True)
  return not p.returncode and p.stdout.strip()=='200 0'
 wait_for(public_ok,'Публичный HTTPS 200 / TLS OK',120)
 play('05-validation.yml','otus_nodes:localhost')
 stamp(d,'recovery_complete')
 events=d['events']
 parse=lambda t:datetime.datetime.fromisoformat(t)
 begin=next((x for x in events if x['phase']=='fault_begin'),None)
 recovered=events[-1]
 report={'node':h,'result':'PASS','events':events,'elapsed_fault_to_recovery_confirmation_s':round((parse(recovered['utc'])-parse(begin['utc'])).total_seconds(),3) if begin else None,'rpo':'NOT_MEASURED','note':'Включает время демонстрации и ожидание оператора; не является точным RTO приложения.'}
 save(LOG/('report-'+h+'-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json'),report)
 info('RECOVERY COMPLETE',h)
def reconcile(h,d):
 if d.get('host')!=h:raise RuntimeError('Неверное состояние инцидента')
 if h!='rhea':raise RuntimeError('Reconcile предусмотрен для Rhea; остальные сценарии через штатное восстановление')
 if d.get('containers'):raise RuntimeError('Неожиданные контейнеры в состоянии Rhea')
 # Validate the state against the same allowlist as the mutation playbooks.
 for phase in ('dependencies','finish'):
  play('02-восстановление.yml',h,d,phase,check=True)
 for u in d['timers']+d['services']:
  if not active(h,u):raise RuntimeError(u+' не active; требуется штатный recovery')
 for spec in d['rules']:
  rc,_=root(h,'iptables','-w','-C',*spec,check=False)
  if rc!=1:raise RuntimeError('Правило ещё установлено или iptables недоступен')
 for chain in ('DOCKER-USER','INPUT'):
  if 'OTUS-DEFENSE-ANNA-ONLY' in root(h,'iptables','-w','-S',chain)[1]:
   raise RuntimeError('Остались правила аварии в '+chain)
 for port in (18990,18991):
  if not root(h,'ss','-H','-ltn','sport','=',':'+str(port))[1]:raise RuntimeError('DR listener absent: '+str(port))
 topology()
 verify_observability()
 play('05-validation.yml','otus_nodes:localhost')
 stamp(d,'recovery_verified_after_transport_error')
 report={'node':h,'result':'PASS','mode':'read_only_reconciliation','events':d['events'],'rpo':'NOT_MEASURED','note':'Сервисы уже восстановлены до проверки; фактическое время RTO не измерено.'}
 save(LOG/('report-'+h+'-reconciled-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json'),report)
 info('RECOVERY VERIFIED',h)
def main():
 if IP['methida']=='192.0.2.'+'10' or IP['nyx']=='192.0.2.'+'20':raise RuntimeError('Сначала настройте локальный экземпляр через configure.py')
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stop','restore','reconcile']);p.add_argument('host',choices=HOSTS);p.add_argument('--check',action='store_true');args=p.parse_args()
 h=args.host;path=STATE/(h+'.json')
 with (STATE/'lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  if args.action=='stop':
   if list(STATE.glob('*.json')): raise RuntimeError('Есть незавершённый сценарий. Сначала восстановить его.')
   topology();play('00-preflight.yml','otus_nodes',check=True);d=snapshot(h);info(json.dumps(d,ensure_ascii=False,indent=2))
   if args.check: play('01-отказ.yml',h,d,check=True); info('CHECK ONLY: без изменений');return
   if input('Остановить указанные сервисы? Введите '+h.upper()+'-STOP: ')!=h.upper()+'-STOP': raise RuntimeError('Отменено')
   save(path,d);stop(h,d)
  else:
   if not path.exists(): raise RuntimeError('Нет сохранённого состояния отказа для '+h)
   d=json.loads(path.read_text())
   if d['host']!=h: raise RuntimeError('Неверное состояние')
   if args.action=='reconcile':
    if args.check:raise RuntimeError('reconcile сам проверяет инфраструктуру без изменений сервисов')
    reconcile(h,d)
    path.rename(LOG/('incident-'+h+'-reconciled-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json'))
    return
   info(json.dumps(d,ensure_ascii=False,indent=2))
   if args.check:
    for phase in ('dependencies','database','application','finish'): play('02-восстановление.yml',h,d,phase,check=True)
    info('CHECK ONLY: без изменений');return
   if input('Восстановить? Введите '+h.upper()+'-RESTORE: ')!=h.upper()+'-RESTORE': raise RuntimeError('Отменено')
   restore(h,d);path.unlink()
if __name__=='__main__':
 try: main()
 except (Exception,KeyboardInterrupt) as e:
  info('STOP/ERROR:',str(e));sys.exit(1)
