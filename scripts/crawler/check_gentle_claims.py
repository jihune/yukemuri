"""Claims of a gentle run (C07): a group whose claim returned no page is not asked again; no network."""
import contextlib
import io
import json
import runpy
import unittest
import http.client
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).parent
SECRET='gentle-claims-test-secret'
GENTLE=[('jalan','detail'),('jalan','baths'),('trip','detail'),('jalan','refresh'),('trip','refresh'),('jalan','list'),('trip','list'),('trip','names'),('jalan','localnames')]

class Response:
 status=200
 def __init__(self,value):
  self.body=value if isinstance(value,bytes) else (value if isinstance(value,str) else json.dumps(value)).encode();self.headers=Message();self.headers['Content-Type']='text/html; charset=utf-8'
 def __enter__(self):return self
 def __exit__(self,*args):pass
 def read(self,*args):return self.body

def pages(provider,count,first=900000):
 return [f'https://www.jalan.net/yad{first+i}/' if provider=='jalan' else f'https://www.trip.com/hotels/tokyo-hotel-detail-{first+i}/qa-hotel/' for i in range(count)]

class CollectorRun(unittest.TestCase):
 def run_collector(self,queue,argv,later=None,busy=None,says=True,unavailable=(),parse_fails=None,refuse=None,refuse_report=(),attempts=None,catch=False,not_json=None,holds_provider=True):
  """queue: (provider, phase) -> page URLs. later: (provider, phase) -> (claims sent before it is due, URL).
  busy: provider -> claims sent before it is free (an active claim or a wait: empty, not exhausted).
  says: the Worker tells whether an empty claim was exhausted (False: a Worker from before C07).
  unavailable: (URL, Retry-After or None[, HTTP status, 503 when left out]) the source answers with an
  error, in the order asked.
  parse_fails: URL -> the exception the parser raises on that page. refuse: URL -> the HTTP status the Site
  answers to that page's data PUT (done or skipped); refuse_report: URLs whose failure PUT (retry or failed)
  it refuses with 400 too. attempts: URL -> attempts the queue row already has. catch: keep the exception
  that ends the run in self.stopped (None: the run ended normally) instead of raising it. not_json: ('POST',
  (provider, phase)) or ('PUT', URL) -> the bodies (str or bytes, a 200 each) the Site answers, in order, before
  it answers normally: the answers that are not JSON (C11); a claim so answered leases nothing, a report so
  answered is not saved. A ('PUT', URL) answers the report of a page (done or skipped), a ('PUTFAIL', URL) the failure
  report of a page (retry or failed, also the one that follows a refused report). holds_provider: a report answered so keeps its page's lease, and the Worker gives a provider one
  live lease at a time (lib/crawl-queue.ts), so that provider's claims come back empty (not exhausted) until a report of
  its is saved; False leaves that rule out, to see the counting alone. Also kept: self.puts (every report body the Site got).
  Returns the claims sent ((provider, phase, lane, url or None)), the saved URLs and the printed lines;
  the saved results themselves are in self.sent. Also kept: self.requests (every claim and PUT the Site
  got, a refused PUT too, as (method, URL, status, error)), self.tokens (URL -> its claim token) and
  self.opened (what the source was asked for)."""
  queue={group:list(urls) for group,urls in queue.items()};claims=[];saved=[];sent=self.sent=[];errors=list(unavailable)
  requests=self.requests=[];tokens=self.tokens={};opened=self.opened=[];puts=self.puts=[];self.stopped=None
  not_json={key:list(bodies) for key,bodies in (not_json or {}).items()};held={}
  owner=lambda url:'jalan' if 'jalan.net' in url else 'trip'
  class Site:
   def open(self,request,timeout):
    path=request.full_url.split('.workers.dev',1)[1]
    if path=='/api/crawl-prepare':return Response({'done':True})
    if path=='/api/crawl' and request.method=='POST':
     claim=json.loads(request.data);group=(claim['provider'],claim['phase'])
     if not_json.get(('POST',group)):requests.append(('POST',None,None,'not_json'));return Response(not_json[('POST',group)].pop(0))
     if held.get(claim['provider']):requests.append(('POST',None,None,'held'));return Response({'jobs':[],'leaseSeconds':180,'exhausted':False})
     for due in [g for g,(after,_) in (later or {}).items() if len(claims)>=after]:queue.setdefault(due,[]).append(later.pop(due)[1])
     waiting=len(claims)<(busy or {}).get(claim['provider'],0)
     url=queue[group].pop(0) if queue.get(group) and not waiting else None
     claims.append((*group,claim['lane'],url));requests.append(('POST',url,None,None))
     if url:tokens[url]=claim['token']
     answer={'jobs':[{'url':url,'kind':'detail' if claim['phase'] in ['detail','baths','names','refresh'] else 'list','prefecture':'pref-tokyo','attempts':(attempts or {}).get(url,0),'lease_token':claim['token']}] if url else [],'leaseSeconds':180}
     if says and not url:answer['exhausted']=not waiting
     return Response(answer)
    if path=='/api/crawl' and request.method=='PUT':
     body=json.loads(request.data);requests.append(('PUT',body['url'],body['status'],body.get('error')));puts.append(body)
     answer=('PUT' if body['status'] in ['done','skipped'] else 'PUTFAIL',body['url'])
     if not_json.get(answer):
      if holds_provider:held[owner(body['url'])]=body['url']
      return Response(not_json[answer].pop(0))
     code=(refuse or {}).get(body['url']) if body['status'] in ['done','skipped'] else 400 if body['url'] in refuse_report else None
     if code:raise urllib.error.HTTPError(request.full_url,code,'Refused',Message(),None)
     held.pop(owner(body['url']),None);sent.append(body);saved.append(body['url']);return Response({'accepted':0,'coverage':{'records':1}})
    return Response({'coverage':{'records':1,'pending':0}})
  class Guard:
   def __init__(self,*args):self.redirects=[]
   def open(self,url,*args,**kwargs):
    opened.append(str(url))
    if errors and errors[0][0] in str(url):
     _,wait,*code=errors.pop(0);headers=Message()
     if wait:headers['Retry-After']=wait
     raise urllib.error.HTTPError(str(url),code[0] if code else 503,'Source error',headers,None)
    return Response('<html></html>')
  def parse(raw,provider,url,*args,**kwargs):
   if url in (parse_fails or {}):raise parse_fails[url]
   # A page the Site will refuse carries data, so a failure report is seen to leave it out.
   if url in (refuse or {}):return [{'id':'jalan-1'}],{'https://www.jalan.net/yad1/':('detail','pref-tokyo')},False,{'reviewReason':None}
   return [],{},False,{'reviewReason':None}
  output=io.StringIO()
  with patch('sys.argv',['update-site.py',*argv]),patch('sys.stdin',io.StringIO(json.dumps({'url':'https://yukemuri.example-account.workers.dev','token':SECRET})+'\n')),\
       patch('urllib.request.build_opener',return_value=Site()),patch('source_safety.SourceGuard',Guard),patch('source_safety.check_source_body'),\
       patch('collect.parse_source_page',side_effect=parse),patch('time.sleep'),contextlib.redirect_stdout(output):
   try:runpy.run_path(str(ROOT/'update-site.py'),run_name='__main__')
   except Exception as error:
    if not catch:raise
    self.stopped=error
  self.assertNotIn(SECRET,output.getvalue())
  return claims,saved,[json.loads(line) for line in output.getvalue().splitlines()],queue

class GentleClaimChecks(CollectorRun):

 def test_empty_group_is_asked_once_and_the_pages_keep_their_order(self):
  jd,jb,td=pages('jalan',6),pages('jalan',2,800000),pages('trip',3)
  claims,saved,lines,_=self.run_collector({('jalan','detail'):jd,('jalan','baths'):jb,('trip','detail'):td},['--gentle','--max-pages','8'])
  # Round 1 asks every group; later rounds only the groups that gave a page.
  # Lanes follow the pages done, as before: the first detail claim of each
  # provider and every fifth page use the national lane.
  self.assertEqual(claims,[('jalan','detail','national',jd[0]),('jalan','baths','priority',jb[0]),('trip','detail','national',td[0]),
                           *[(*group,'priority',None) for group in GENTLE[3:]],
                           ('jalan','detail','priority',jd[1]),('jalan','baths','national',jb[1]),('trip','detail','priority',td[1]),
                           ('jalan','detail','priority',jd[2]),('jalan','baths','priority',None),('trip','detail','priority',td[2])])
  # The pages are the ones a run asking every group in every round takes (21 claims).
  self.assertEqual(saved,[jd[0],jb[0],td[0],jd[1],jb[1],td[1],jd[2],td[2]])
  for i,(provider,phase,_,url) in enumerate(claims):
   if url is None:self.assertNotIn((provider,phase),[c[:2] for c in claims[i+1:]],f'{provider}/{phase} was asked again after it was empty')
  self.assertEqual([line for line in lines if 'emptyGroup' in line],[*[{'emptyGroup':p+'/'+q,'round':1} for p,q in GENTLE[3:]],{'emptyGroup':'jalan/baths','round':3}])
  self.assertIn({'rounds':3,'claims':15},lines)
  self.assertEqual(lines[-1]['processed'],8)

 def test_run_ends_once_every_group_is_empty(self):
  jd=pages('jalan',2)
  claims,saved,lines,_=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'])
  self.assertEqual(saved,jd)
  self.assertEqual(claims,[('jalan','detail','national',jd[0]),('jalan','baths','priority',None),('trip','detail','national',None),
                           *[(*group,'priority',None) for group in GENTLE[3:]],('jalan','detail','priority',jd[1]),('jalan','detail','priority',None)])
  self.assertIn({'rounds':3,'claims':11},lines)

 def test_page_due_after_its_group_was_empty_waits_for_the_next_run(self):
  jd,due=pages('jalan',3),'https://www.trip.com/hotels/osaka-hotel-detail-777/due-later/'
  claims,saved,lines,queue=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','10'],later={('trip','refresh'):(9,due)})
  self.assertEqual(saved,jd)
  self.assertEqual([c for c in claims if c[:2]==('trip','refresh')],[('trip','refresh','priority',None)])
  self.assertEqual(queue[('trip','refresh')],[due],'the page stays queued for the next run')
  self.assertIn({'emptyGroup':'trip/refresh','round':1},lines)

 def test_busy_provider_keeps_its_groups(self):
  # Jalan holds an active claim or waits through round 1 (Codex review of a511969):
  # its empty claims there are not exhausted, so its groups are asked again.
  jd,td=pages('jalan',3),pages('trip',3)
  claims,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','6'],busy={'jalan':9})
  self.assertEqual(saved,[td[0],jd[0],td[1],jd[1],td[2],jd[2]])
  self.assertEqual([line for line in lines if 'emptyGroup' in line],[{'emptyGroup':'trip/'+q,'round':1} for q in ['refresh','list','names']]+[{'emptyGroup':'jalan/'+q,'round':2} for q in ['baths','refresh','list','localnames']])
  self.assertEqual(len([c for c in claims if c[:2]==('jalan','baths')]),2)

 def test_worker_that_does_not_say_keeps_every_group(self):
  jd=pages('jalan',2)
  claims,saved,lines,_=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','5'],says=False)
  self.assertEqual(saved,jd)
  self.assertEqual([c[:2] for c in claims],GENTLE*3)
  self.assertFalse([line for line in lines if 'emptyGroup' in line])

 def test_other_modes_still_ask_every_group_in_every_round(self):
  jd=pages('jalan',2)
  claims,saved,lines,_=self.run_collector({('jalan','detail'):jd},['--provider','jalan','--kind','detail','--max-pages','5'])
  self.assertEqual(saved,jd)
  self.assertEqual([c[:2] for c in claims],[('jalan','detail'),('jalan','baths')]*3)
  self.assertFalse([line for line in lines if 'emptyGroup' in line])
  self.assertIn({'rounds':3,'claims':6},lines)

class UnavailableProviderChecks(CollectorRun):
 """C09 (user 2026-10-26): Retry-After-less 503s in a row pause a provider for this run only."""
 def jalan_out(self,count,**more):
  jd,td=pages('jalan',6),pages('trip',3)
  claims,saved,lines,queue=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(u,None) for u in jd[:count]],**more)
  return jd,td,claims,saved,lines,queue

 def test_three_503s_in_a_row_pause_the_provider_for_the_rest_of_the_run(self):
  jd,td,claims,saved,lines,queue=self.jalan_out(6)
  self.assertEqual(saved,[jd[0],td[0],jd[1],td[1],jd[2],td[2]],'the third 503 is the last Jalan page asked; Trip.com goes on')
  self.assertEqual([r['error'] for r in self.sent if r['url'] in jd],['http_503']*3)
  self.assertTrue(all('providerCooldownSeconds' not in r for r in self.sent),'no provider wait goes to the queue')
  self.assertFalse([c for c in claims[[c[3] for c in claims].index(jd[2])+1:] if c[0]=='jalan'],'no Jalan claim after the pause')
  self.assertEqual(queue[('jalan','detail')],jd[3:],'the other Jalan pages stay queued for the next run')
  paused=[line for line in lines if 'providerPaused' in line]
  self.assertEqual([{k:v for k,v in line.items() if k!='at'} for line in paused],[{'providerPaused':'jalan','reason':'http_503','consecutive':3}])
  self.assertRegex(paused[0]['at'],r'^\d{4}-\d\d-\d\dT')
  self.assertEqual([line['pausedProviders'] for line in lines if 'rounds' in line],[['jalan']])

 def test_two_503s_in_a_row_do_not_pause(self):
  jd,td,claims,saved,lines,queue=self.jalan_out(2)
  self.assertEqual(sorted(saved),sorted(jd+td))
  self.assertFalse([line for line in lines if 'providerPaused' in line])
  self.assertNotIn('pausedProviders',next(line for line in lines if 'rounds' in line))

 def test_another_result_starts_the_count_again(self):
  jd,td=pages('jalan',6),pages('trip',1)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(jd[0],None),(jd[1],None),(jd[3],None),(jd[4],None)])
  self.assertEqual(sorted(saved),sorted(jd+td),'503, 503, done, 503, 503 is never three in a row')
  self.assertFalse([line for line in lines if 'providerPaused' in line])

 def test_another_error_starts_the_count_again(self):
  jd,td=pages('jalan',6),pages('trip',1)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(jd[0],None),(jd[1],None),(jd[2],None,404),(jd[3],None),(jd[4],None)])
  self.assertEqual([r['error'] for r in self.sent if r['url'] in jd[:5]],['http_503','http_503','http_404','http_503','http_503'])
  self.assertEqual(sorted(saved),sorted(jd+td),'503, 503, 404, 503, 503 is never three 503s in a row')
  self.assertFalse([line for line in lines if 'providerPaused' in line])

 def test_other_errors_in_a_row_do_not_pause(self):
  # Normal runs get 404s and redirects for review now and then (C09 measurement); only 503s count.
  jd,td=pages('jalan',6),pages('trip',1)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(u,None,404) for u in jd[:4]])
  self.assertEqual([r['error'] for r in self.sent if r['url'] in jd[:4]],['http_404']*4)
  self.assertEqual(sorted(saved),sorted(jd+td))
  self.assertFalse([line for line in lines if 'providerPaused' in line])

 def test_other_retry_errors_in_a_row_do_not_pause(self):
  # #285 Claude review P3: a 500 stays a retry like a 503, so only counting 503s tells them apart.
  jd,td=pages('jalan',6),pages('trip',1)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(u,None,500) for u in jd[:4]])
  self.assertEqual([(r['status'],r['error']) for r in self.sent if r['url'] in jd[:4]],[('retry','http_500')]*4)
  self.assertEqual(sorted(saved),sorted(jd+td))
  self.assertFalse([line for line in lines if 'providerPaused' in line])

 def test_retry_after_still_waits_as_before(self):
  jd,td=pages('jalan',3),pages('trip',2)
  claims,saved,lines,queue=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],unavailable=[(jd[0],'900')])
  first=next(r for r in self.sent if r['url']==jd[0])
  self.assertEqual((first['error'],first['providerCooldownSeconds']),('http_503',900),'a provider wait of the Retry-After goes to the queue')
  self.assertEqual(queue[('jalan','detail')],jd[1:])
  self.assertFalse([line for line in lines if 'providerPaused' in line])

 def test_the_next_run_asks_the_paused_provider_again(self):
  jd,td,_,_,_,queue=self.jalan_out(6)
  _,saved,lines,_=self.run_collector({('jalan','detail'):queue[('jalan','detail')]},['--gentle','--max-pages','20'])
  self.assertEqual(saved,jd[3:])
  self.assertFalse([line for line in lines if 'providerPaused' in line])

class PageFailureChecks(CollectorRun):
 """V01-1: what is not the source's answer fails that one page, not the run. Three such pages in a row
 from one provider and kind end the run, after their failures are reported."""
 def failure(self,url):
  return next(r for r in self.sent if r['url']==url)

 def reported_by_the_collector(self,url):
  report=self.failure(url)
  self.assertEqual(report.get('claimToken'),self.tokens[url],f'{url} is reported with the claim it holds')
  self.assertEqual((report['observations'],report['links']),([],[]),'a failed page reports no data')
  self.assertFalse({'providerCooldownSeconds','providerWaitReason'}&set(report),'the collector\'s own failure puts no wait on the provider')
  return report

 def test_exception_of_the_parser_fails_that_page_only(self):
  for error in [AttributeError("'list' object has no attribute 'get'"),TypeError('argument of type NoneType is not iterable'),LookupError('unknown encoding: x-unknown'),http.client.IncompleteRead(b'ab')]:
   with self.subTest(error=type(error).__name__):
    jd,td=pages('jalan',4),pages('trip',2)
    _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],parse_fails={jd[1]:error},catch=True)
    self.assertIsNone(self.stopped,'a page the parser cannot read fails that page, not the run')
    report=self.reported_by_the_collector(jd[1])
    self.assertEqual((report['status'],report['error']),('retry',type(error).__name__))
    self.assertGreaterEqual(report['retryAfterSeconds'],60)
    self.assertEqual(sorted(saved),sorted(jd+td),'the other pages are read and saved')
    diagnostic=[line for line in lines if line.get('url')==jd[1] and line.get('sourceDiagnostic')]
    self.assertEqual([(line['error'],line['stage']) for line in diagnostic],[(type(error).__name__,'source_parse')],'the log names the exception and the stage')

 def test_third_attempt_of_such_a_page_is_failed(self):
  jd=pages('jalan',3)
  self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],parse_fails={jd[1]:AttributeError('x')},attempts={jd[1]:2},catch=True)
  self.assertEqual((self.failure(jd[1])['status'],self.failure(jd[1])['error']),('failed','AttributeError'))

 def test_data_the_site_refuses_fails_that_page_with_the_same_claim(self):
  for code,tries,status in [(400,0,'retry'),(413,2,'failed')]:
   with self.subTest(code=code):
    jd,td=pages('jalan',4),pages('trip',2)
    _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],refuse={jd[1]:code},attempts={jd[1]:tries},catch=True)
    self.assertIsNone(self.stopped,'a page the Site refuses fails that page, not the run')
    refused=self.requests.index(('PUT',jd[1],'done',None))
    self.assertEqual(self.requests[refused+1],('PUT',jd[1],status,f'site_contract_{code}'),'the very next request reports that page failed under the same address')
    self.reported_by_the_collector(jd[1])
    self.assertEqual(sorted(saved),sorted(jd+td),'the other pages are read and saved')
    self.assertIn({'sourceDiagnostic':True,'url':jd[1],'reason':f'site_contract_{code}','httpStatus':code,'stage':'site_put','observations':1,'links':1},lines)

 def test_three_such_pages_in_a_row_from_one_provider_end_the_run(self):
  jd,td=pages('jalan',6),pages('trip',3)
  for cause,more,name in [('the Site refuses the data',dict(refuse={u:400 for u in jd[:3]}),'site_contract_400'),('the parser raises',dict(parse_fails={u:AttributeError('x') for u in jd[:3]}),'AttributeError')]:
   with self.subTest(cause=cause):
    _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],catch=True,**more)
    self.assertIsInstance(self.stopped,RuntimeError,'the third page ends the run')
    self.assertIn('3 jalan detail pages in a row',str(self.stopped))
    self.assertEqual(saved,[jd[0],td[0],jd[1],td[1],jd[2]],'the three pages are reported, the Trip.com pages between them are saved, and nothing is asked after')
    self.assertEqual([r['error'] for r in self.sent if r['url'] in jd],[name]*3,'the three pages are reported before the run ends')
    self.assertFalse([line for line in lines if 'rounds' in line],'a stopped run prints no summary')

 def test_unsupported_queue_address_fails_that_page_and_counts_too(self):
  bad=['https://WWW.JALAN.NET/yad90000'+str(i)+'/' for i in range(3)]
  jd=pages('jalan',2)
  _,saved,_,_=self.run_collector({('jalan','detail'):[bad[0],*jd]},['--gentle','--max-pages','20'],catch=True)
  self.assertIsNone(self.stopped,'one unsupported address does not end the run')
  report=self.reported_by_the_collector(bad[0])
  self.assertEqual((report['status'],report['error']),('failed','queue_url_unsupported'),'it cannot become supported, so no retries')
  self.assertEqual(saved,[bad[0],*jd])
  self.assertFalse([u for u in self.opened if 'WWW' in u],'the source is not asked for an address the collector does not support')
  self.run_collector({('jalan','detail'):[*bad,*jd]},['--gentle','--max-pages','20'],catch=True)
  self.assertIsInstance(self.stopped,RuntimeError,'three unsupported addresses in a row end the run')

 def test_pages_of_another_kind_do_not_start_the_count_again(self):
  # A gentle run mixes a provider's detail and list pages: a detail parser that fails while the list pages read is still a bug.
  jd=pages('jalan',8);jl=[f'https://www.jalan.net/010000/LRG_010200/page{i}.html' for i in range(1,9)]
  self.run_collector({('jalan','detail'):jd,('jalan','list'):jl},['--gentle','--max-pages','40'],parse_fails={u:AttributeError('x') for u in jd},catch=True)
  self.assertIsInstance(self.stopped,RuntimeError,'list pages read between them do not start the count again')
  self.assertEqual([r['url'] for r in self.sent if r['url'] in jd],jd[:3],'the third detail page ends the run')

 def test_a_page_read_normally_starts_the_count_again(self):
  jd,td=pages('jalan',6),pages('trip',2)
  _,saved,_,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],refuse={u:400 for u in [jd[0],jd[1],jd[3],jd[4]]},catch=True)
  self.assertIsNone(self.stopped,'two, a good page, two is never three in a row')
  self.assertEqual(sorted(saved),sorted(jd+td))

 def test_the_count_is_per_provider(self):
  jd,td=pages('jalan',4),pages('trip',4)
  _,saved,_,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],refuse={u:400 for u in [jd[0],jd[1],td[0],td[1]]},catch=True)
  self.assertIsNone(self.stopped,'two pages from each provider are not three in a row from one')
  self.assertEqual(sorted(saved),sorted(jd+td))

 def test_access_errors_still_end_the_run(self):
  jd=pages('jalan',4)
  self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],refuse={jd[1]:403},catch=True)
  self.assertIsInstance(self.stopped,urllib.error.HTTPError,'a 403 on a data PUT ends the run as before')
  self.assertEqual(self.stopped.code,403)
  self.assertEqual(self.requests[-1],('PUT',jd[1],'done',None),'no failure report follows a 403')

 def test_a_refused_failure_report_ends_the_run(self):
  for cause,more,name in [('the Site refused the data',dict(refuse={pages('jalan',4)[1]:400}),'site_contract_400'),('the parser raised',dict(parse_fails={pages('jalan',4)[1]:AttributeError('x')}),'AttributeError')]:
   with self.subTest(cause=cause):
    jd=pages('jalan',4)
    self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],refuse_report={jd[1]},catch=True,**more)
    self.assertIsInstance(self.stopped,urllib.error.HTTPError,'a failure report the Site refuses ends the run as before')
    self.assertEqual([r for r in self.requests if r[0]=='PUT' and r[1]==jd[1] and r[2]!='done'],[('PUT',jd[1],'retry',name)],'the failure is reported once, not again')

class SiteAnswerChecks(CollectorRun):
 """C11: an answer of the Site that is not JSON (12-07: a 200 whose body json.loads could not read ended the run) is
 asked again with the same claim; three tries without JSON leave that one claim or page to its lease and the run goes
 on; three such answers in a row of one method end it."""
 def without_json(self,lines):
  return [line for line in lines if line.get('reason')=='site_response_not_json']

 def test_a_report_answered_without_json_once_is_sent_again_with_the_same_claim(self):
  # empty (a 200 whose body was cut), plain text, HTML, cut JSON, and bytes json.loads cannot decode (UnicodeDecodeError).
  for body,head in [('',''),('error code: 1102','error code: 1102'),('<html>x</html>','<html>x</html>'),('{"accepted"','{"accepted"'),(b'{"a":"\xe3\x81','{"a":"??')]:
   with self.subTest(body=body):
    jd,td=pages('jalan',4),pages('trip',2)
    _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],not_json={('PUT',jd[1]):[body]},catch=True)
    self.assertIsNone(self.stopped,'the answer is asked again, the run is not over')
    self.assertEqual(sorted(saved),sorted(jd+td),'the second try reports the page')
    mine=[put for put in self.puts if put['url']==jd[1]]
    self.assertEqual(len(mine),2);self.assertEqual(mine[0],mine[1],'the same status, data and claim are sent again')
    self.assertEqual(mine[1]['claimToken'],self.tokens[jd[1]])
    self.assertEqual([(line['stage'],line['attempt'],line['httpStatus'],line['path'],line['method'],line['bodyBytes'],line['bodyHead']) for line in self.without_json(lines)],
                     [('site_response',1,200,'/api/crawl','PUT',len(body if isinstance(body,bytes) else body.encode()),head)],'the log shows what the Site answered')
    self.assertFalse([line for line in lines if line.get('stage')=='site_report'],'a page that was reported is not left unreported')

 def test_a_report_answered_without_json_three_times_leaves_that_page_unreported(self):
  jd,td=pages('jalan',4),pages('trip',2)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],not_json={('PUT',jd[1]):['error code: 1102']*3},catch=True)
  self.assertIsNone(self.stopped,'a page whose report gets no JSON is that page\'s failure, not the run\'s')
  self.assertEqual(sorted(saved),sorted([jd[0],*td]),'the other provider goes on; the held one gets no new page, and this page is not saved')
  self.assertEqual([r for r in self.requests if r[3]=='held'].__len__()>0,True,'the held provider\'s claims came back empty')
  mine=[put for put in self.puts if put['url']==jd[1]]
  self.assertEqual(len(mine),3);self.assertTrue(all(put==mine[0] and put['claimToken']==self.tokens[jd[1]] for put in mine),'three tries, one claim')
  self.assertEqual([line['attempt'] for line in self.without_json(lines) if line['stage']=='site_response'],[1,2,3])
  self.assertEqual([(line['stage'],line['method'],line['inARow'],line['url']) for line in self.without_json(lines) if line['stage']=='site_report'],[('site_report','PUT',1,jd[1])])
  self.assertFalse([line for line in lines if line.get('url')==jd[1] and 'status' in line],'no page line: the daily check counts only pages the Site was told')
  self.assertEqual(self.opened.count(self.opened[2]),1,'the page is not read from its source again')

 def test_a_failure_report_after_a_refused_report_answered_without_json_is_that_pages_failure_too(self):
  # The Site refuses the data of jd[1] with 400, the collector reports the page failed under the same claim (V01-1), and
  # that second report gets no JSON three times: the run does not end, the page stays unreported.
  jd,td=pages('jalan',4),pages('trip',2)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],refuse={jd[1]:400},not_json={('PUTFAIL',jd[1]):['x']*3},catch=True)
  self.assertIsNone(self.stopped,'a failure report with no JSON answer is that page\'s failure, not the run\'s')
  self.assertEqual([(put['status'],put.get('error')) for put in self.puts if put['url']==jd[1]],[('done',None)]+[('retry','site_contract_400')]*3)
  self.assertTrue(all(put['claimToken']==self.tokens[jd[1]] for put in self.puts if put['url']==jd[1]),'one claim throughout')
  self.assertEqual(sorted(saved),sorted([jd[0],*td]),'the other provider goes on; the held one gets no new page, and this page is not saved')
  self.assertEqual([(line['stage'],line['url']) for line in self.without_json(lines) if line['stage']=='site_report'],[('site_report',jd[1])])

 def test_a_claim_answered_without_json_three_times_is_asked_again_in_the_next_round(self):
  jd,td=pages('jalan',3),pages('trip',3)
  _,saved,lines,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],not_json={('POST',('jalan','detail')):['x']*3},catch=True)
  self.assertIsNone(self.stopped,'a claim with no JSON answer is that group\'s failure, not the run\'s')
  self.assertEqual(sorted(saved),sorted(jd+td),'the group is asked again and its pages are read')
  self.assertEqual(self.requests.count(('POST',None,None,'not_json')),3)
  self.assertEqual([(line['stage'],line['method'],line['inARow']) for line in self.without_json(lines) if line['stage']=='claim'],[('claim','POST',1)])

 def test_three_answers_of_one_method_in_a_row_without_json_end_the_run(self):
  jd,td=pages('jalan',3),pages('trip',3)
  none={('POST',group):['x']*3 for group in [('jalan','detail'),('jalan','baths'),('trip','detail')]}
  _,saved,_,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],not_json=none,catch=True)
  self.assertIsInstance(self.stopped,RuntimeError,'the third claim without JSON ends the run')
  self.assertIn('3 Site answers to POST requests in a row without JSON',str(self.stopped))
  self.assertEqual(saved,[])
  jd=pages('jalan',6)
  # The counting alone: the fake Site does not hold the provider, so three pages in a row can be reported without JSON.
  _,saved,_,_=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],not_json={('PUT',url):['x']*3 for url in jd[:3]},catch=True,holds_provider=False)
  self.assertIsInstance(self.stopped,RuntimeError,'three reports in a row, with a claim answered in JSON before each, still end the run')
  self.assertIn('3 Site answers to PUT requests in a row without JSON',str(self.stopped))
  self.assertEqual(saved,[],'nothing was told to the Site, so nothing is saved, and the run stops at the third page')
  self.assertEqual([put['url'] for put in self.puts],[url for url in jd[:3] for _ in range(3)],'every page was tried three times; no fourth page is read')

 def test_a_json_answer_of_the_same_method_starts_the_count_again(self):
  jd=pages('jalan',6)
  _,saved,_,_=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],not_json={('PUT',url):['x']*3 for url in [jd[0],jd[1],jd[3],jd[4]]},catch=True,holds_provider=False)
  self.assertIsNone(self.stopped,'two, a reported page, two is never three in a row')
  self.assertEqual(sorted(saved),sorted([jd[2],jd[5]]))

 def test_a_round_that_takes_no_page_after_an_answer_without_json_ends_the_run_with_an_error(self):
  message='got no JSON answer and nothing resolved it, and this round took no page'
  # One claim answered without JSON and no other group has a page: the run used to end quietly with exit code 0.
  jd=pages('jalan',3)
  _,saved,_,_=self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],not_json={('POST',('jalan','detail')):['x']*3},catch=True)
  self.assertIsInstance(self.stopped,RuntimeError);self.assertIn(message,str(self.stopped))
  self.assertEqual(saved,[])
  # Both providers hold an unsaved report's lease: nothing more can be claimed, and no page was reported since.
  jd,td=pages('jalan',3),pages('trip',3)
  _,saved,_,_=self.run_collector({('jalan','detail'):jd,('trip','detail'):td},['--gentle','--max-pages','20'],not_json={('PUT',jd[0]):['x']*3,('PUT',td[0]):['x']*3},catch=True)
  self.assertIsInstance(self.stopped,RuntimeError);self.assertIn(message,str(self.stopped))
  self.assertEqual(saved,[],'nothing was reported to the Site')
  # A page reported after the failed claim ends the trouble: test_a_claim_answered_without_json_three_times_is_asked_again_in_the_next_round.
  # So does the failed group's own JSON answer that its queue is empty (exhausted), though no page is left to report: the last
  # group of the round fails its claim after the only page was reported, and the next round finds every queue empty. Another
  # group's empty answer does not resolve it: the first case above has one.
  td=pages('trip',1)
  _,saved,_,_=self.run_collector({('trip','detail'):td},['--gentle','--max-pages','20'],not_json={('POST',('jalan','localnames')):['x']*3},catch=True)
  self.assertIsNone(self.stopped,'the failed group is asked again, answers that it has no page, and the run ends as it ran out of pages');self.assertEqual(saved,td)

 def test_access_errors_and_waits_are_not_answers_without_json(self):
  # A 403 on a report still ends the run at once (no second try), as before (PageFailureChecks).
  jd=pages('jalan',4)
  self.run_collector({('jalan','detail'):jd},['--gentle','--max-pages','20'],refuse={jd[1]:403},catch=True)
  self.assertIsInstance(self.stopped,urllib.error.HTTPError);self.assertEqual(self.stopped.code,403)
  self.assertEqual(len([put for put in self.puts if put['url']==jd[1]]),1,'a 403 is not asked again')

if __name__=='__main__':unittest.main()
