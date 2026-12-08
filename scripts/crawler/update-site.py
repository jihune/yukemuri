#!/usr/bin/env python3
"""Resume the hosted queue and write observations without rebuilding the Site.

Supply {url, token} once on stdin. Token is sent ONLY to the approved Yukemuri
Site (source_safety.site_api), never to source websites.
"""
import argparse
import json
import sys
import time
import re
import uuid
import random
import hashlib
from pathlib import Path
from retry_policy import source_failure
from source_safety import SourceGuard,SourcePolicyDenied,policy_failure,check_source_body,site_api
import urllib.error
import urllib.parse
import urllib.request
from collect import canonical, now, source_request_url, provider_id, parse_source_page, parse_locale_names, json_hotels

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--max-pages',type=int,default=40)
parser.add_argument('--refresh-only',action='store_true',help='Recheck due completed/failed lists and details for changes')
parser.add_argument('--health-only',action='store_true',help='Read protected aggregate quality and queue diagnostics without collecting')
parser.add_argument('--prepare-only',action='store_true',help='Resume bounded search and collection-priority maintenance without source crawling')
parser.add_argument('--interval',type=float,default=8)
parser.add_argument('--jitter',type=float,default=4)
parser.add_argument('--gentle',action='store_true',help='Mix small discovery/detail/refresh batches under the same host guard')
parser.add_argument('--diagnostic-dir',help='Save public source bodies locally for offline diagnosis; never writes Site credentials')
parser.add_argument('--url',help='Recheck one queued, verified source URL')
parser.add_argument('--diagnose-source',action='store_true',help='Inspect one public source without following redirects or changing the queue')
parser.add_argument('--provider',choices=['jalan','trip'])
parser.add_argument('--kind',choices=['list','detail'])
parser.add_argument('--enrich-names',action='store_true',help='Revisit Trip.com detail pages missing multilingual names')
parser.add_argument('--enrich-baths',action='store_true',help='Revisit Jalan details missing bath/High Class metadata')
args=parser.parse_args()
if args.enrich_names:
 args.provider='trip';args.kind='detail'
if args.enrich_baths:
 args.provider='jalan';args.kind='detail'
if sys.stdin.isatty():
 import termios
 previous=termios.tcgetattr(sys.stdin);hidden=termios.tcgetattr(sys.stdin);hidden[3]&=~termios.ECHO;termios.tcsetattr(sys.stdin,termios.TCSANOW,hidden)
 print('Ready for private Site access JSON on stdin (input is hidden).',flush=True)
 try:access=json.loads(sys.stdin.readline())
 finally:termios.tcsetattr(sys.stdin,termios.TCSANOW,previous)
else:access=json.loads(sys.stdin.readline())
base,site_headers=site_api(access['url'],access['token'])
class NoSiteRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):
  raise RuntimeError('Private Site redirected; credential was not forwarded')
site_opener=urllib.request.build_opener(NoSiteRedirect())

# C11: an answer of the Site that is not JSON (12-07: the report of one page got a 200 whose body
# json.loads could not read, and the run ended) is a transient failure like a 5xx: the same claim or
# report is sent again, which the Worker takes (a claim by its token, a report by its claimToken).
# Three tries without JSON raise SiteResponseError, and the caller leaves that one claim or page to
# its lease; the run goes on. A report that was not saved keeps its page's lease, and the Worker gives a
# provider one live lease at a time (lib/crawl-queue.ts), so that provider gets no new page for up to
# the lease (180 s) while the other one goes on. site_not_json counts such answers in a row per method
# (a claim is a POST, the report of a page a PUT: the claims that succeed between failing reports must
# not hide them). site_open says what is still unresolved: the groups whose claim went unanswered (resolved when that
# group is answered in JSON with a page or with exhausted true) and whether a report went unanswered with no page reported
# since. A round that takes no page while something is open ends the run with an error instead of quietly with exit code 0.
class SiteResponseError(Exception):pass
site_not_json={}
site_open={'claims':set(),'report':False}
def api(path,payload=None,method=None):
 body=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None
 headers={**site_headers,'Content-Type':'application/json'}
 request=urllib.request.Request(base+path,data=body,headers=headers,method=method or ('PUT' if payload is not None else 'GET'))
 # Observation and acknowledgement writes are idempotent. Retry transient
 # network/service failures briefly; access failures stop the run.
 for attempt in range(3):
  try:
   with site_opener.open(request,timeout=90) as response:
    answer_body=response.read()
    try:answer=json.loads(answer_body)
    except ValueError:
     # JSONDecodeError and UnicodeDecodeError. What the Site answered, in printable ASCII, so the log shows it.
     print(json.dumps(dict(sourceDiagnostic=True,reason='site_response_not_json',stage='site_response',path=path,method=request.get_method(),attempt=attempt+1,httpStatus=response.status,contentType=response.headers.get('Content-Type',''),bodyBytes=len(answer_body),bodyHead=''.join(chr(b) if 32<=b<127 else '?' for b in answer_body[:80]))),flush=True)
     if attempt==2:raise SiteResponseError(path+' answered without JSON 3 times') from None
    else:
     site_not_json[request.get_method()]=0
     return answer
  except urllib.error.HTTPError as error:
   if error.code<500 or attempt==2:raise
  except (urllib.error.URLError,TimeoutError):
   if attempt==2:raise
  time.sleep(2**attempt*(0.5+random.random()/2))

if args.health_only:
 print(json.dumps(api('/api/crawl?report=1'),ensure_ascii=False),flush=True)
 sys.exit(0)

def save_source_body(url,body,enc,headers):
 if not args.diagnostic_dir:return
 target=Path(args.diagnostic_dir);target.mkdir(parents=True,exist_ok=True)
 stem=hashlib.sha256(url.encode()).hexdigest()[:16]
 (target/(stem+'.body')).write_bytes(body)
 (target/(stem+'.json')).write_text(json.dumps(dict(url=url,charset=enc,bodyBytes=len(body),bodySha256=hashlib.sha256(body).hexdigest(),contentType=headers.get('Content-Type',''),contentEncoding=headers.get('Content-Encoding','identity'))))

if args.diagnose_source:
 if not args.url or canonical(args.url,args.url)!=args.url:raise ValueError('Expected one supported catalogue URL')
 provider=provider_id(args.url)[0] or ('jalan' if 'www.jalan.net' in args.url else 'trip')
 kind='detail' if provider_id(args.url)[1] else 'list'
 if args.kind and args.kind!=kind:raise ValueError('Diagnostic kind does not match the URL')
 if args.provider and args.provider!=provider:raise ValueError('Diagnostic provider does not match the URL')
 guard=SourceGuard(args.interval,args.jitter)
 stage='source_request'
 try:
  with guard.open(source_request_url(args.url,kind),follow_redirects=False) as response:
   body=response.read(8*1024*1024);enc=response.headers.get_content_charset() or 'utf-8'
   raw=body.decode('cp932' if enc.lower() in ['windows-31j','shift_jis','sjis'] else enc,errors='replace')
   save_source_body(args.url,body,enc,response.headers)
   stage='body_check'
   check_source_body(raw)
   stage='source_parse'
   observations,links,foreign,diagnostic=parse_source_page(raw,provider,args.url,now(),kind=kind)
   title=re.search(r'<title\b[^>]*>(.*?)</title>',raw,re.S|re.I)
   print(json.dumps(dict(sourceDiagnostic=True,url=args.url,kind=kind,httpStatus=response.status,bodyBytes=len(body),charset=enc,**diagnostic,diagnosticValid=not diagnostic['reviewReason'],reason='source_data_requires_review' if diagnostic['reviewReason'] else None,title=re.sub(r'\s+',' ',title[1])[:200] if title else '',queueChanged=False)),flush=True)
 except SourcePolicyDenied as error:
  print(json.dumps(dict(sourceDiagnostic=True,url=args.url,reason=error.reason,redirect=error.diagnostic,stage=stage,diagnosticValid=False,queueChanged=False)),flush=True)
 except (urllib.error.URLError,TimeoutError,ValueError,OSError) as error:
  print(json.dumps(dict(sourceDiagnostic=True,url=args.url,httpStatus=getattr(error,'code',None),error=type(error).__name__,stage=stage,diagnosticValid=False,queueChanged=False)),flush=True)
 sys.exit(0)

for batch in range(100):
 prepared=api('/api/crawl-prepare',method='POST')
 print(json.dumps(dict(preparationBatch=batch+1,**prepared),ensure_ascii=False),flush=True)
 if prepared['done']:break
else:
 raise RuntimeError('Preparation advanced 100 batches; safely resume in the next run before collecting')
if args.prepare_only:sys.exit(0)

completed=0;next_request={};next_claim={};first_written=None;blocked_hosts=set();redirect_counts={};first_detail_claims=set()
# C07: in a gentle run a group whose claim found no due page while its provider
# was free (the Worker says exhausted) is not asked again; an empty claim writes
# nothing, so the other groups' claims stay the same. Pages that become due in
# such a group during the run (a retry or refresh, or a detail page a list page
# found) wait for the next run. A claim that is empty because the provider waits
# or holds another claim, or a Worker that does not say, keeps the group.
empty_groups=set();rounds=0;claims=0
# C09 (user 2026-10-26): 503s in a row from one provider pause it for the rest of
# this run only (a 503 with Retry-After already stops it, with a provider wait).
# Nothing goes to the queue, so its pages stay due and the next run asks it
# again; the run's other pages go to the other provider.
# 10-25: two runs got 108 Jalan 503s in a row; the 41 other runs of 10-19 to 10-26
# got none (C09-20261026.md), so three keep a lone 503 from pausing a provider.
UNAVAILABLE_IN_A_ROW=3
unavailable={};paused=[]
# V01-1: a failure of the collector or of the Site contract (not the source's answer) is
# that one page's failure, not the run's. Three such pages in a row from one provider and
# kind are a bug rather than a page: the run reports the third and then fails, so the bug
# shows. Counted apart from the 503s above; any other result of that provider and kind
# starts it again (a gentle run mixes a provider's detail and list pages, so a bug in one
# kind's parser must not hide behind the other kind's pages).
UNEXPECTED_IN_A_ROW=3
unexpected={}
def site_answer_without_json(method,stage,url=None,group=None):
 # C11: one claim or one page report whose answer was not JSON in three tries (api() printed each). Nothing is
 # reported for it: a page keeps its claim until the lease ends and is claimed again, what the Site saved stays.
 # Three in a row of one method end the run, so a Site that keeps answering this way shows; a JSON answer of that
 # method starts its count again.
 site_not_json[method]=site_not_json.get(method,0)+1;site_open['claims'].add(group) if method=='POST' else site_open.update(report=True)
 print(json.dumps(dict(sourceDiagnostic=True,reason='site_response_not_json',stage=stage,method=method,inARow=site_not_json[method],**({'url':url} if url else {}))),flush=True)
 if site_not_json[method]>=UNEXPECTED_IN_A_ROW:raise RuntimeError(f'{site_not_json[method]} Site answers to {method} requests in a row without JSON; the run stops so the cause shows')
class QueueUrlUnsupported(Exception):pass
def contract_failure(name,attempts):
 # An ordinary retry (failed on the third attempt) with no provider wait. The name is no
 # HTTP status: the Worker and the status page read an http_ name as the source's answer.
 policy=source_failure(RuntimeError(name),attempts)
 return dict(status=policy['status'],error=name,retryAfterSeconds=policy['retryAfterSeconds'])
guard=SourceGuard(args.interval,args.jitter)
# Each round gives both providers list discovery and detail enrichment.
# Jalan's Korean and English list pages (names only, D07) come last in each round.
groups=[('jalan','list'),('jalan','detail'),('jalan','baths'),('trip','list'),('trip','detail'),('trip','names'),('jalan','localnames')]
if args.gentle:groups=[('jalan','detail'),('jalan','baths'),('trip','detail'),('jalan','refresh'),('trip','refresh'),('jalan','list'),('trip','list'),('trip','names'),('jalan','localnames')]
groups=[('jalan','refresh'),('trip','refresh')] if args.refresh_only else [('jalan','baths')] if args.enrich_baths else [('trip','names')] if args.enrich_names else [g for g in groups if (not args.provider or g[0]==args.provider) and (not args.kind or ('detail' if g[1] in ['names','baths'] else g[1])==args.kind)]
while completed<args.max_pages:
 progress=False;rounds+=1
 for provider,phase in groups:
  kind='detail' if phase in ['names','baths'] else phase
  if provider in blocked_hosts or (provider,phase) in empty_groups:continue
  time.sleep(max(0,min(60,next_claim.get(provider,0)-time.time())))
  # Give each provider's due detail retries a slot in every gentle run. This
  # does not change page limits, source pacing or any saved restriction.
  first_detail=args.gentle and phase=='detail' and provider not in first_detail_claims
  if first_detail:first_detail_claims.add(provider)
  claim=dict(provider=provider,phase=phase,token=str(uuid.uuid4()),lane='national' if first_detail or completed%5==4 else 'priority')
  if args.refresh_only and args.kind:claim['kind']=args.kind
  if args.url:claim['url']=args.url
  try:answer=api('/api/crawl',claim,method='POST')
  except SiteResponseError:
   if first_detail:first_detail_claims.discard(provider)
   site_answer_without_json('POST','claim',group=(provider,phase));continue
  batch=answer['jobs'];claims+=1
  if batch or answer.get('exhausted') is True:site_open['claims'].discard((provider,phase))
  if args.gentle and not batch and answer.get('exhausted') is True:
   empty_groups.add((provider,phase))
   print(json.dumps(dict(emptyGroup=provider+'/'+phase,round=rounds)),flush=True)
  for job in batch:
   kind=job['kind']
   progress=True
   url=job['url'];unsupported=canonical(url,url)!=url
   host=None if unsupported else urllib.parse.urlsplit(url).hostname
   time.sleep(max(0,next_request.get(host,0)-time.time()))
   stage='source_request';diagnostic={};bug=False
   try:
    if unsupported:stage='queue_url';raise QueueUrlUnsupported('Queue contained an unsupported URL')
    # No Site credential, cookies, or API keys are attached to public sources.
    with guard.open(source_request_url(url,kind)) as response:
     body=response.read(8*1024*1024);enc=response.headers.get_content_charset() or 'utf-8'
     raw=body.decode('cp932' if enc.lower() in ['windows-31j','shift_jis','sjis'] else enc,errors='replace')
    save_source_body(url,body,enc,response.headers)
    stage='body_check';check_source_body(raw)
    if guard.redirects:print(json.dumps(dict(sourceDiagnostic=True,url=url,redirects=guard.redirects,approved=True)),flush=True)
    stage='source_parse'
    if kind=='names':
     names,links,diagnostic=parse_locale_names(raw,url);observations,foreign=[],False
     print(json.dumps(dict(sourceDiagnostic=True,url=url,**diagnostic)),flush=True)
    else:
     names=[];observations,links,foreign,diagnostic=parse_source_page(raw,provider,url,now(),job['prefecture'],kind)
    if provider=='trip':
     title=re.search(r'<title\b[^>]*>(.*?)</title>',raw,re.S|re.I)
     print(json.dumps(dict(sourceDiagnostic=True,url=url,bodyBytes=len(body),contentType=response.headers.get('Content-Type',''),contentEncoding=response.headers.get('Content-Encoding','identity'),title=re.sub(r'\s+',' ',title[1])[:200] if title else '',**diagnostic)),flush=True)
    if diagnostic['reviewReason']:raise SourcePolicyDenied('source_data_requires_review')
    payload=dict(url=url,status='skipped' if foreign else 'done',error='Explicit non-Japanese source country' if foreign else None,observations=observations,links=[dict(url=u,kind=k,prefecture=p if k!='names' else job['prefecture']) for u,(k,p) in links.items()],**({'localeNames':names} if kind=='names' else {}))
    city=re.search(r'/hotels/([a-z0-9-]+)-hotels-list-\d+/',url)
    if foreign and kind=='list' and city and all(str(d.get('url','')).startswith('https://www.trip.com/hotels/'+city[1]+'-hotel-detail-') for d in json_hotels(raw,url)):
     payload['excludedCity']=city[1]
   except Exception as error:
    # Any other exception is the collector's own (V01-1), not the source's: it is still this page's failure.
    bug=not isinstance(error,(urllib.error.URLError,TimeoutError,ValueError,OSError))
    if isinstance(error,SourcePolicyDenied):
     if error.reason=='source_redirect_page_review':redirect_counts[provider]=redirect_counts.get(provider,0)+1
     policy=policy_failure(error,redirect_counts.get(provider,1))
     if error.diagnostic:print(json.dumps(dict(sourceDiagnostic=True,url=url,reason=policy['error'],redirect=error.diagnostic)),flush=True)
    elif isinstance(error,QueueUrlUnsupported):policy=contract_failure('queue_url_unsupported',2)
    else:policy=source_failure(error,job['attempts'])
    if bug or isinstance(error,ValueError) and stage!='source_request':
     print(json.dumps(dict(sourceDiagnostic=True,url=url,reason=policy['error'],error=type(error).__name__,stage=stage,**diagnostic)),flush=True)
    cooldown=policy.pop('providerCooldownSeconds',0)
    payload=dict(url=url,observations=[],links=[],**policy)
    if isinstance(error,SourcePolicyDenied) and error.stop_run:blocked_hosts.add(provider)
    if cooldown:
     payload['providerCooldownSeconds']=cooldown
     blocked_hosts.add(provider)
   payload['claimToken']=job['lease_token']
   try:result=api('/api/crawl',payload)
   except urllib.error.HTTPError as error:
    # The Site refuses a page's data with 400 (contract) or 413 (too large) before it saves anything, so the
    # claim is still held: report this page failed. Access errors, an expired claim (409) and a refused
    # failure report still end the run.
    if error.code not in [400,413] or payload['status'] not in ['done','skipped']:raise
    bug=True;name=f'site_contract_{error.code}'
    print(json.dumps(dict(sourceDiagnostic=True,url=url,reason=name,httpStatus=error.code,stage='site_put',observations=len(payload['observations']),links=len(payload['links']))),flush=True)
    payload=dict(url=url,observations=[],links=[],claimToken=job['lease_token'],**contract_failure(name,job['attempts']))
    try:result=api('/api/crawl',payload)
    except SiteResponseError:result=None
   except SiteResponseError:result=None
   if result is None:
    # C11: no JSON answer to the report in three tries, or to the failure report after a refused one: this page stays
    # unreported (see site_answer_without_json).
    site_answer_without_json('PUT','site_report',url)
   else:
    site_open['report']=False
    if payload['status']=='done' and result['accepted'] and payload['observations'] and not first_written:first_written=result.get('readbackId') or payload['observations'][0]['id']
    print(json.dumps(dict(url=url,status=payload['status'],reason=payload.get('error'),providerCooldownSeconds=payload.get('providerCooldownSeconds',0),accepted=result['accepted'],records=result['coverage']['records'])),flush=True)
   unavailable[provider]=unavailable.get(provider,0)+1 if payload.get('error')=='http_503' else 0
   if unavailable[provider]>=UNAVAILABLE_IN_A_ROW and provider not in blocked_hosts:
    blocked_hosts.add(provider);paused.append(provider)
    print(json.dumps(dict(providerPaused=provider,reason='http_503',consecutive=unavailable[provider],at=now())),flush=True)
   streak=(provider,kind);unexpected[streak]=unexpected.get(streak,0)+1 if bug else 0
   if unexpected[streak]>=UNEXPECTED_IN_A_ROW:raise RuntimeError(f'{unexpected[streak]} {provider} {kind} pages in a row failed on collector or Site contract errors; the run stops so the cause shows')
   next_request[host]=time.time()+max(3,args.interval);next_claim[provider]=time.time()+max(3,args.interval);completed+=1
  if completed>=args.max_pages:break
 if not progress:
  # C11: no page this round while a claim is still unanswered (its group was not answered in JSON since) or a report went
  # unanswered and no page has been reported since: every provider is held by an unsaved report's lease, or the Site
  # answers no claim. That is a failure to show, not a run that ran out of pages (which every group's JSON answer shows).
  if site_open['claims'] or site_open['report']:raise RuntimeError('a claim or a page report got no JSON answer and nothing resolved it, and this round took no page; the run stops so the cause shows')
  break
if first_written:
 readback=api('/api/hotels/'+urllib.parse.quote(first_written))
 assert readback['id']==first_written
print(json.dumps(dict(rounds=rounds,claims=claims,**({'pausedProviders':paused} if paused else {}))),flush=True)
# C07 plan 2: no full count at the end of the run (about 90,000 rows read); the
# snapshot deploy after a gentle run stores it from its own build (record-coverage.mjs).
print(json.dumps(dict(processed=completed,readbackId=first_written)),flush=True)
