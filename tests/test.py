# Chatter headless test. Run: CHATTER_TEST_DIR=<scratch dir> python3 tests/test.py <repo dir>
# All network is mocked (Supabase stub, fake shorts, blank YouTube embeds, nsfwjs stub).
import json, re, sys, os, threading, functools, http.server, socketserver
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = sys.argv[1]
PORT = 8771
Handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=REPO)
http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(('127.0.0.1', PORT), Handler); threading.Thread(target=srv.serve_forever, daemon=True).start()

import subprocess
WORK = os.environ.get('CHATTER_TEST_DIR', HERE)
for n, src in (('clip.webm', 'testsrc=size=360x640:rate=15'), ('up.webm', 'color=c=blue:size=360x640:rate=15')):
    if not os.path.exists(os.path.join(WORK, n)): subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', src, '-t', '4', '-c:v', 'libvpx', '-b:v', '150k', os.path.join(WORK, n)], check=True)
STUB = open(os.path.join(HERE, 'sbstub.js')).read()
CLIP = open(os.path.join(WORK, 'clip.webm'), 'rb').read()
NSFW = "window.nsfwjs={load:async()=>({classify:async()=>[{className:'Neutral',probability:.99},{className:'Porn',probability:.001}]})};"
GIF = bytes.fromhex('47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b')
feedback, shorts_calls = [], []

def items(q, page):
    return [{'vid': ('V%s%s' % (abs(hash(q)) % 1000, page * 100 + i)).ljust(11, 'x')[:11], 'title': '%s video %d' % (q, page * 100 + i), 'channel': 'Chan %d' % i, 'source': 'Chan %d' % (i % 4)} for i in range(12)]

def route(r):
    u = r.request.url; p = urlparse(u)
    if p.hostname == '127.0.0.1': return r.continue_()
    if 'supabase-js' in u: return r.fulfill(body=STUB, content_type='application/javascript')
    if 'nsfwjs' in u: return r.fulfill(body=NSFW, content_type='application/javascript')
    if '/functions/v1/shorts' in u:
        qs = parse_qs(p.query); q = (qs.get('q') or qs.get('topic') or ['x'])[0]; pg = int((qs.get('page') or ['0'])[0])
        shorts_calls.append(u)
        return r.fulfill(body=json.dumps({'q': q, 'items': items(q, pg)}), content_type='application/json', headers={'access-control-allow-origin': '*'})
    if 'youtube-nocookie.com' in u: return r.fulfill(body='<html><body style="background:#000"></body></html>', content_type='text/html')
    if 'ytimg.com' in u: return r.fulfill(body=GIF, content_type='image/gif')
    if '/storage/v1/object/public/' in u: return r.fulfill(body=CLIP, content_type='video/webm', headers={'access-control-allow-origin': '*'})
    if '/storage/v1/object/' in u: return r.fulfill(body='{"Key":"x"}', content_type='application/json', headers={'access-control-allow-origin': '*', 'access-control-allow-headers': '*'})
    if '/rest/v1/feedback' in u:
        if r.request.method == 'POST': feedback.append(r.request.post_data)
        return r.fulfill(status=201, body='', headers={'access-control-allow-origin': '*', 'access-control-allow-headers': '*'})
    return r.abort()

fails, errs = [], []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name); (None if cond else fails.append(name))

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--autoplay-policy=no-user-gesture-required', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'])
    ctx = b.new_context(viewport={'width': 400, 'height': 800}, service_workers='block')
    ctx.route('**/*', route)
    pg = ctx.new_page()
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.on('console', lambda m: m.type == 'error' and print('console:', m.text[:200]))
    W = pg.wait_for_timeout
    def closeModals():
        pg.evaluate("document.querySelectorAll('.modal').forEach(m=>m.hidden=true)")
    base = 'http://127.0.0.1:%d/' % PORT
    pg.goto(base); W(2500); closeModals()

    # For You mixes uploads and world videos
    ids = pg.eval_on_selector_all('#feed .slide', 'e=>e.map(x=>x.dataset.id)')
    check('For You has slides (%d)' % len(ids), len(ids) >= 6)
    check('For You mixes uploads and world videos', any(re.match(r'^\d+$', i) for i in ids) and any(i.startswith('y') for i in ids))
    check('edits shown (text overlay)', pg.locator('.otx', has_text='HELLO EDIT').count() >= 1)

    # Stocks topic fills and first plays
    pg.click('#topics [data-topic=stocks]'); W(2000)
    n = pg.locator('#feed .slide').count()
    check('Stocks fills with videos (%d)' % n, n >= 10)
    check('first stocks video plays (one player)', pg.locator('#feed iframe[src*="youtube-nocookie"]').count() == 1 or pg.evaluate("[...document.querySelectorAll('#feed video')].some(v=>!v.paused)"))
    # endless scroll
    for _ in range(14):
        pg.evaluate("document.querySelector('#feed').scrollBy(0, document.querySelector('#feed').clientHeight)"); W(350)
    W(1200)
    n2 = pg.locator('#feed .slide').count()
    check('endless scroll loads more (%d -> %d)' % (n, n2), n2 > n)
    check('only one YouTube player', pg.locator('iframe[src*="youtube-nocookie"]').count() <= 1)

    # world video menu + report hides
    cur = pg.evaluate("(()=>{const f=document.querySelector('#feed');const s=[...f.querySelectorAll('.slide.yt')].find(x=>Math.abs(x.getBoundingClientRect().top-f.getBoundingClientRect().top)<60);return s&&s.dataset.id})()")
    check('current slide is world video', bool(cur))
    pg.click('#feed .slide[data-id="%s"] [data-act=more]' % cur); W(400)
    rep = pg.locator('#moreOpts [data-mact^="yrep:"]').first
    check('world video menu has report', rep.count() == 1)
    rep.click(); W(1000)
    check('report sends feedback row', any('Reported YouTube video' in (f or '') for f in feedback))
    hidden = pg.evaluate("JSON.parse(localStorage.getItem('ch_ybad')||'[]')")
    check('reported video hidden on device', cur[1:] in hidden)

    # mood picker
    pg.click('#topics [data-act=mood]'); W(400)
    check('mood picker opens', pg.locator('#moreOpts [data-mood=laugh]').count() == 1)
    check('holiday dates', pg.evaluate("[holidayFor(new Date(2026,11,16,12))[1], holidayFor(new Date(2027,2,1,12))[1], holidayFor(new Date(2027,2,10,12))[1], holidayFor(new Date(2026,6,7,12)), holidayFor(new Date(2026,11,5,12))[1], holidayFor(new Date(2026,10,13,12))[1], holidayFor(new Date(2026,11,10,12))[1]]") == ['Happy Victory Day!', 'Ramadan Mubarak!', 'Eid Mubarak!', None, 'International Volunteer Day', 'World Kindness Day', 'Human Rights Day'])
    check('holiday card matches today', (pg.locator('#moreOpts .holi').count() == 1) == bool(pg.evaluate('!!holidayFor(new Date())')))
    # kind thought for today
    t1 = pg.inner_text('#moreOpts .thought p')
    pg.click('#moreOpts [data-thought]'); W(150)
    t2 = pg.inner_text('#moreOpts .thought p')
    check('kind thought shows and changes', len(t1) > 10 and t2 != t1 and not pg.locator('#moreModal').is_hidden())
    # daily kind challenge: I did it / streak / undo (on device only)
    pg.click('#moreOpts [data-chaldone]'); W(200)
    check('challenge marked done', 'Done today' in pg.inner_text('#moreOpts [data-chaldone]') and pg.evaluate("JSON.parse(localStorage.getItem('chalDone')||'[]').length") == 1 and not pg.locator('#moreModal').is_hidden())
    pg.evaluate("(()=>{const d=new Date();d.setDate(d.getDate()-1);localStorage.setItem('chalDone',JSON.stringify([dayKey(d),dayKey()]));})()")
    check('challenge streak', pg.evaluate('chalStreak()') == 2 and '2 days in a row' in pg.evaluate('challengeHTML()'))
    pg.click('#moreOpts [data-chaldone]'); W(200)
    check('challenge undo', 'I did it' in pg.inner_text('#moreOpts [data-chaldone]') and pg.evaluate('chalStreak()') == 1 and 'yesterday too' in pg.inner_text('#moreOpts .chal:has([data-chaldone])'))
    pg.click('#moreOpts [data-mood=laugh]'); W(1500)
    check('mood fills feed', pg.locator('#feed .slide').count() >= 5)
    # world videos language: 13 choices incl. Türkçe and Kiswahili; choosing one asks the shorts function for that language
    pg.click('#topics [data-act=mood]'); W(400)
    check('language choices', pg.locator('#moreOpts [data-wlang]').count() == 16 and pg.locator('#moreOpts [data-wlang=ta]').inner_text() == 'தமிழ்' and pg.locator('#moreOpts [data-wlang=de]').inner_text() == 'Deutsch' and pg.locator('#moreOpts [data-wlang=tr]').inner_text() == 'Türkçe' and pg.locator('#moreOpts [data-wlang=ne]').inner_text() == 'नेपाली')
    n0 = len(shorts_calls); pg.click('#moreOpts [data-wlang=sw]'); W(1500)
    check('language Kiswahili sent to shorts', any('lang=sw' in u for u in shorts_calls[n0:]) and pg.locator('#feed .slide').count() >= 3)
    pg.click('#topics [data-act=mood]'); W(400)
    n0 = len(shorts_calls); pg.click('#moreOpts [data-wlang=tr]'); W(1500)
    check('language Türkçe sent to shorts', any('lang=tr' in u for u in shorts_calls[n0:]) and pg.locator('#feed .slide').count() >= 3)
    pg.click('#topics [data-act=mood]'); W(400)
    n0 = len(shorts_calls); pg.click('#moreOpts [data-wlang=fil]'); W(1500)
    check('language Filipino sent to shorts', any('lang=fil' in u for u in shorts_calls[n0:]) and pg.locator('#feed .slide').count() >= 3)
    pg.click('#topics [data-act=mood]'); W(400); pg.click('#moreOpts [data-wlang=""]'); W(1200)

    # search (logged out)
    pg.click('#bnav [data-nav=search]'); W(300)
    pg.fill('#sq', 'cat'); pg.press('#sq', 'Enter'); W(1500)
    body = pg.inner_text('#sbody')
    check('search shows Chatter result', 'Funny cat' in body or pg.locator('#sbody [data-gv="1"]').count() > 0)
    check('search shows world results', pg.locator('#sbody [data-gv^="y"]').count() > 0)
    pg.locator('#sbody [data-gv^="y"]').first.click(); W(1500)
    check('opening search result plays', pg.locator('#feed iframe[src*="youtube-nocookie"]').count() == 1)
    pg.click('#bnav [data-nav=search]'); W(300)
    pg.fill('#sq', 'porn'); pg.press('#sq', 'Enter'); W(500)
    check('bad search blocked', 'blocked' in pg.inner_text('#sbody'))

    # under-13 sign-up blocked
    pg.click('#bnav [data-nav=me]'); W(600)
    pg.locator('#meBody [data-open=signup]').first.click(); W(300)
    pg.fill('#a-dob', '2016-05-05'); pg.fill('#a-user', 'kiddo'); pg.fill('#a-email', 'k@x.com'); pg.fill('#a-pass', 'secret123'); pg.check('#a-agree')
    pg.click('#authGo'); W(500)
    check('under-13 sign-up blocked', '13 or older' in pg.inner_text('#authMsg'))
    pg.evaluate("localStorage.removeItem('ch_u13')"); closeModals()

    # log in
    pg.locator('#meBody [data-open=login]').first.click(); W(300)
    pg.fill('#a-email', 't@x.com'); pg.fill('#a-pass', 'secret123'); pg.click('#authGo'); W(1500)
    check('Me page after login', 'tester' in pg.inner_text('#meBody').lower())

    # comments on someone else's video: load/post/kindness nudge, no Pin for non-owner
    pg.goto('about:blank'); pg.goto(base + '#v1'); W(2500); closeModals()
    first = pg.eval_on_selector('#feed .slide', 'e=>e.dataset.id')
    check('#v<id> deep link opens video 1', first == '1')
    pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(800)
    check('comments load', pg.locator('#cmList .cm').count() == 2)
    check('no Pin button on others\' video', pg.locator('#cmList [data-cact=pin]').count() == 0)
    pg.fill('#cmIn', 'you are stupid'); pg.click('#cmGo'); W(400)
    check('kindness nudge', 'might hurt' in pg.inner_text('#cmMsg'))
    pg.fill('#cmIn', 'Lovely video!'); pg.click('#cmGo'); W(600)
    check('comment posts', pg.locator('#cmList .cm', has_text='Lovely video!').count() == 1)
    check('kind quick comments shown', pg.locator('#cmQuick [data-cmq]').count() == 8 and pg.is_visible('#cmQuick'))
    pg.fill('#cmIn', ''); pg.click('#cmQuick [data-cmq]:nth-child(2)'); W(200)
    check('quick comment fills box', pg.input_value('#cmIn') == '😂 So funny!')
    pg.click('#cmGo'); W(600)
    check('quick comment posts', pg.locator('#cmList .cm', has_text='So funny!').count() == 1)
    pg.fill('#cmIn', 'Half typed thought'); closeModals()
    pg.evaluate("openComments(__DB.videos.find(v=>v.id===3))"); W(600)
    check('draft not carried to another video', pg.input_value('#cmIn') == '')
    closeModals(); pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(600)
    check('draft kept for its own video', pg.input_value('#cmIn') == 'Half typed thought' and 'unfinished' in pg.inner_text('#cmMsg'))
    pg.fill('#cmIn', 'Draft done!'); pg.click('#cmGo'); W(600); closeModals()
    pg.evaluate("openComments(__DB.videos.find(v=>v.id===3))"); W(400); closeModals()
    pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(600)
    check('draft cleared after posting', pg.input_value('#cmIn') == '')
    first = pg.eval_on_selector('#cmList .cm', 'e=>e.dataset.cid'); last = pg.eval_on_selector_all('#cmList .cm', 'es=>es[es.length-1].dataset.cid')
    pg.click('#cmSort'); W(300)
    check('comment sort newest first', pg.eval_on_selector('#cmList .cm', 'e=>e.dataset.cid') == last and 'Newest' in pg.inner_text('#cmSort') and pg.evaluate("localStorage.getItem('cmNewest')") == 'true')
    pg.click('#cmSort'); W(300)
    check('comment sort back to oldest', pg.eval_on_selector('#cmList .cm', 'e=>e.dataset.cid') == first and 'Oldest' in pg.inner_text('#cmSort'))
    closeModals()

    # pin a comment on own video
    pg.goto('about:blank'); pg.goto(base + '#v3'); W(2500); closeModals()
    pg.click('#feed .slide[data-id="3"] [data-act=comments]'); W(800)
    check('owner sees Pin buttons', pg.locator('#cmList [data-cact=pin]').count() == 2)
    pg.click('#cmList .cm[data-cid="14"] [data-cact=pin]'); W(600)
    check('pinned comment moves to top', pg.eval_on_selector('#cmList .cm', 'e=>e.dataset.cid') == '14' and pg.locator('#cmList .pintag').count() == 1)
    check('pin saved in edits', pg.evaluate("__DB.videos.find(v=>v.id===3).edits") == {'pin': 14})
    closeModals(); pg.click('#feed .slide[data-id="3"] [data-act=comments]'); W(800)
    check('pin persists on reopen', pg.eval_on_selector('#cmList .cm', 'e=>e.dataset.cid') == '14')
    pg.click('#cmList .cm[data-cid="14"] [data-cact=pin]'); W(600)
    check('unpin works', pg.locator('#cmList .pintag').count() == 0 and pg.evaluate("__DB.videos.find(v=>v.id===3).edits") is None)
    # who can comment: owner sees the setting; Nobody closes comments for others; Everyone reopens
    check('owner sees who-can-comment', pg.is_visible('#cmWho') and pg.locator('#cmWho [data-cmwho]').count() == 3)
    pg.click('#cmWho [data-cmwho=off]'); W(500)
    check('who-can-comment saved', pg.evaluate("__DB.videos.find(v=>v.id===3).edits") == {'cm': 'off'} and pg.locator('#cmWho [aria-pressed=true]').inner_text() == 'Nobody')
    check('owner can still comment when off', pg.is_visible('#cmForm'))
    closeModals(); pg.evaluate("__DB.videos.find(v=>v.id===1).edits=Object.assign({},__DB.videos.find(v=>v.id===1).edits,{cm:'off'})")
    pg.evaluate("(()=>{const v=[...pool,...feedList].find(x=>x.id===1); if(v) v.edits=Object.assign({},v.edits,{cm:'off'})})()")
    pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(800)
    check('comments closed for others when Nobody', not pg.is_visible('#cmForm') and not pg.is_visible('#cmQuick') and 'turned off' in pg.inner_text('#cmClosed') and not pg.is_visible('#cmWho') and pg.locator('#cmList .cm').count() >= 2)
    pg.evaluate("(()=>{const v=[...pool,...feedList].find(x=>x.id===1); if(v) v.edits=Object.assign({},v.edits,{cm:'follow'})})()")
    closeModals(); pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(800)
    check('follow-only blocks non-followed', not pg.is_visible('#cmForm') and 'follows' in pg.inner_text('#cmClosed'))
    pg.evaluate("__DB.follows.push({follower_id:'u-amira',followee_id:'u-me'})")
    closeModals(); pg.click('#feed .slide[data-id="1"] [data-act=comments]'); W(800)
    check('follow-only allows followed', pg.is_visible('#cmForm'))
    pg.evaluate("(()=>{__DB.follows.length=0; const v=[...pool,...feedList].find(x=>x.id===1); if(v){const e=Object.assign({},v.edits); delete e.cm; v.edits=e;} const d=__DB.videos.find(x=>x.id===1).edits; delete d.cm})()")
    closeModals(); pg.click('#feed .slide[data-id="3"] [data-act=comments]'); W(800)
    pg.click('#cmWho [data-cmwho=all]'); W(500)
    check('Everyone resets setting', pg.evaluate("__DB.videos.find(v=>v.id===3).edits") is None)
    pg.click('#cmList .cm[data-cid="13"] [data-cact=pin]'); W(600); closeModals()
    # edit after posting keeps pin
    pg.click('#feed .slide[data-id="3"] [data-act=more]'); W(300)
    pg.click('#moreOpts [data-mact=edit]'); W(1500)
    check('description field in edit mode', pg.locator('#upBody #alt').count() == 1)
    pg.fill('#alt', 'A cat playing'); W(100)
    pg.click('#upGo'); W(1200)
    check('edit after posting keeps pin', (pg.evaluate("__DB.videos.find(v=>v.id===3).edits") or {}).get('pin') == 13)
    check('edit after posting saves description', (pg.evaluate("__DB.videos.find(v=>v.id===3).edits") or {}).get('alt') == 'A cat playing')

    # upload + editor, post saves edits
    pg.click('#bnav [data-nav=upload]'); W(500)
    pg.set_input_files('#upFile', os.path.join(WORK, 'up.webm')); W(5000)
    check('upload passes safety check', 'Ready to post' in pg.inner_text('#upBody'))
    pg.fill('#edTxtIn', 'My caption text'); pg.click('[data-act=edaddtxt]'); W(300)
    # timed captions: start/end at the preview's current moment
    pg.evaluate("(()=>{const v=document.querySelector('#edVid'); v.pause(); v.currentTime=1.0})()"); W(400)
    pg.click('[data-tstart="0"]'); W(300)
    pg.evaluate("(()=>{const v=document.querySelector('#edVid'); v.currentTime=2.5})()"); W(400)
    pg.click('[data-tend="0"]'); W(300)
    check('caption timing set in editor', '1.0s – 2.5s' in pg.inner_text('#edPanel'))
    check('a11y: color buttons named and pressed state', pg.locator('#edPanel [data-txtc="#ffd60a"][aria-label="Text color yellow"]').count() == 1 and pg.locator('#edPanel [data-txtc][aria-pressed=true]').count() == 1)
    check('text style buttons listed', pg.locator('#edPanel [data-txtf]').count() == 5 and pg.locator('#edPanel [data-txtf][aria-pressed=true]').count() == 1)
    pg.click('#edPanel [data-txtf=hand]'); W(300)
    check('text style applied to words', pg.evaluate("ed.texts[0].f") == 'hand' and pg.locator('#edPrev .otx.f-hand').count() == 1)
    check('bad text style ignored', pg.evaluate("JSON.stringify(cleanEdits({texts:[{t:'a',f:'evil;x'},{t:'b',f:'mono'}]}).texts.map(t=>t.f||''))") == '["","mono"]')
    pg.evaluate("(()=>{const v=document.querySelector('#edVid'); v.currentTime=3.2})()"); W(500)
    check('caption faded outside its time in preview', pg.evaluate("document.querySelector('#edPrev .otx').classList.contains('off')"))
    # voice-over: record with the (fake) microphone; saved with the post and played in the feed
    # new Chatter Sounds tracks: pick Ocean Waves, then Music Box (kept for the post)
    pg.click('[data-edtab=sticker]'); W(300)
    check('new stickers listed', pg.locator('.stk [data-stk="🕌"]').count() == 1 and pg.locator('.stk [data-stk="🦋"]').count() == 1 and pg.locator('.stk button').count() == 49)
    pg.click('.stk [data-stk="🦋"]'); W(300)
    check('new sticker added', pg.evaluate("ed.texts.some(t=>t.t==='🦋')"))
    pg.click('[data-edtab=music]'); W(300)
    check('new sounds listed', pg.locator('[data-snd=ocean]').count() == 1 and pg.locator('[data-snd=musicbox]').count() == 1)
    pg.click('[data-snd=ocean]'); W(900); pg.click('[data-snd=musicbox]'); W(900)
    check('lullaby and flute listed', pg.locator('[data-snd=lullaby]').count() == 1 and pg.locator('[data-snd=flute]').count() == 1)
    pg.click('[data-snd=lullaby]'); W(900); pg.click('[data-snd=flute]'); W(900); pg.click('[data-snd=musicbox]'); W(900)
    check('sunrise and garden listed', pg.locator('[data-snd=sunrise]').count() == 1 and pg.locator('[data-snd=garden]').count() == 1)
    pg.click('[data-snd=sunrise]'); W(900); pg.click('[data-snd=garden]'); W(900); pg.click('[data-snd=musicbox]'); W(900)
    check('music box chosen', pg.evaluate("ed.music") == 'musicbox')
    pg.click('[data-edtab=filter]'); W(300)
    check('new filters listed', pg.locator('[data-flt=golden]').count() == 1 and pg.locator('[data-flt=crisp]').count() == 1 and pg.locator('[data-flt]').count() == 12)
    pg.click('[data-flt=golden]'); W(300)
    check('golden hour filter on preview', 'sepia' in pg.evaluate("document.querySelector('#edVid').style.filter") and pg.evaluate("ed.filter") == 'golden')
    pg.click('[data-edtab=voice]'); W(300)
    pg.click('[data-act=vorec]'); W(1800)
    check('voice recording shows Stop', pg.locator('[data-act=vostop]').count() == 1)
    pg.click('[data-act=vostop]'); W(800)
    check('voice recorded in editor', pg.locator('[data-act=vohear]').count() == 1 and pg.evaluate('!!(ed.vo && ed.vo.blob && ed.vo.blob.size > 0)'))
    pg.click('[data-act=vohear]'); W(800)
    check('hear voice plays', pg.evaluate("!voEl.paused && (voEl.dataset.src||'').startsWith('blob:')"))
    pg.evaluate("document.querySelector('#edVid').play()")
    pg.fill('#cap', 'you are stupid'); pg.click('#upTopics [data-uptopic=funny]'); pg.check('#upAgree'); pg.click('#upGo'); W(600)
    check('caption kindness nudge', 'might hurt' in pg.inner_text('#upMsg') and pg.evaluate("!__DB.videos.some(v=>v.caption==='you are stupid')"))
    pg.fill('#alt', 'call me 0123 456 7890'); pg.fill('#cap', 'Hello #world'); pg.click('#upGo'); W(600)
    check('description blocks phone numbers', 'phone' in pg.inner_text('#upMsg') and pg.evaluate("!__DB.videos.some(v=>v.caption==='Hello #world')"))
    pg.fill('#alt', 'Blue screen with  music'); pg.click('#upGo'); W(2500)
    nv = pg.evaluate("__DB.videos.find(v=>v.caption==='Hello #world')")
    check('post saves video with edits', bool(nv) and any(t['t'] == 'My caption text' for t in (nv.get('edits') or {}).get('texts', [])))
    check('post saves description', bool(nv) and (nv.get('edits') or {}).get('alt') == 'Blue screen with music')
    check('description in slide label', pg.locator('#feed .slide[aria-label*="Shows: Blue screen with music"]').count() >= 1)
    check('post saves new sticker', bool(nv) and any(t['t'] == '🦋' for t in (nv.get('edits') or {}).get('texts', [])))
    check('post saves new filter', bool(nv) and (nv.get('edits') or {}).get('filter') == 'golden')
    check('post saves new sound', bool(nv) and (nv.get('edits') or {}).get('music') == 'musicbox')
    check('post saves voice-over', bool(nv) and bool(re.match(r'^u-me/[\w-]+-voice\.webm$', (((nv.get('edits') or {}).get('vo') or {}).get('p') or ''))))
    W(1200)
    check('feed plays voice-over', 'voice.webm' in pg.evaluate("voEl.dataset.src||''") and pg.locator('#feed .snd', has_text='Voice-over').count() >= 1)
    check('voice path from another user ignored', pg.evaluate("voSrcOf(cleanEdits({vo:{p:'u-amira/x-voice.webm',t:0}}),'u-me')") == '')
    check('post saves text style', bool(nv) and any(t.get('f') == 'hand' for t in (nv.get('edits') or {}).get('texts', [])))
    check('feed shows text style', pg.locator('#feed .otx.f-hand').count() >= 1)
    check('post saves caption timing', bool(nv) and any(t.get('a') == 1 and t.get('z') == 2.5 for t in (nv.get('edits') or {}).get('texts', [])))
    tf = pg.evaluate("(()=>{const r=document.createElement('div'); r.innerHTML=ovlHTML({texts:[{t:'Hi',x:50,y:50,s:2,c:'#ffffff',b:'none',a:1,z:2}]}); timeTexts(r,0.5); const x=r.querySelector('.otx').classList.contains('off'); timeTexts(r,1.5); const y=r.querySelector('.otx').classList.contains('off'); timeTexts(r,2.2); return [x,y,r.querySelector('.otx').classList.contains('off')]})()")
    check('feed shows caption only in its time', tf == [True, False, True])

    # Me page
    pg.click('#bnav [data-nav=me]'); W(800)
    check('Me page renders', pg.locator('#meBody').inner_text().strip() != '')
    check('bedtime toggle on Me page', pg.locator('#nightTog').count() == 1 and pg.is_checked('#nightTog'))
    # break reminder interval: 4 chips (25 min default), choice saved on device and used by the reminder
    check('break interval chips', pg.locator('#meBody [data-brmin]').count() == 4 and pg.get_attribute('#meBody [data-brmin="25"]', 'aria-pressed') == 'true')
    pg.click('#meBody [data-brmin="45"]'); W(200)
    check('break interval saved', pg.evaluate("brMin()") == 45 and pg.get_attribute('#meBody [data-brmin="45"]', 'aria-pressed') == 'true' and pg.get_attribute('#meBody [data-brmin="25"]', 'aria-pressed') == 'false')
    pg.click('#meBody [data-brmin="25"]'); W(200)
    # bedtime reminder: only late at night, after 3 minutes, once per night, and off when toggled off
    nb = pg.evaluate("""(()=>{const r=[]; const day=new Date(2026,11,2,15,0); const late=new Date(2026,11,2,23,10); const early=new Date(2026,11,3,1,0);
      localStorage.removeItem('ch_night_seen'); nightSec=999; nightCheck(day); r.push(document.querySelector('#nightModal').hidden);
      nightSec=60; nightCheck(late); r.push(document.querySelector('#nightModal').hidden);
      nightSec=200; nightCheck(late); r.push(document.querySelector('#nightModal').hidden); document.querySelector('#nightModal').hidden=true;
      nightSec=999; nightCheck(early); r.push(document.querySelector('#nightModal').hidden);
      localStorage.removeItem('ch_night_seen'); ls.set('ch_night', false); nightSec=999; nightCheck(late); r.push(document.querySelector('#nightModal').hidden); ls.set('ch_night', true); ls.set('ch_night_seen', nightKey()); nightSec=0; return r})()""")
    check('bedtime reminder rules', nb == [True, True, False, True, True])
    # watch time card: counts seconds per day, shows today's minutes and 7 bars
    wt = pg.evaluate("(()=>{localStorage.removeItem('ch_wt'); for(let i=0;i<36;i++) wtAdd(5); const d=document.createElement('div'); d.innerHTML=wtHTML(); return [d.querySelector('.wt b').textContent, d.querySelectorAll('.wtb i').length, d.querySelectorAll('.wtb i.on').length]})()")
    check('watch time card', wt == ['3 min', 7, 1] and pg.locator('#meBody .wt').count() == 1)
    # daily limit: off by default; chip sets it; card shows at the limit; 15 more minutes snoozes
    check('daily limit chips, off by default', pg.locator('#meBody [data-lim]').count() == 5 and pg.locator('#meBody [data-lim="0"].on').count() == 1)
    pg.click('#meBody [data-lim="30"]'); W(200)
    check('daily limit set', pg.evaluate("ls.get('ch_lim',0)") == 30 and pg.locator('#meBody [data-lim="30"].on').count() == 1)
    lm = pg.evaluate("""(()=>{const r=[]; const M=document.querySelector('#limitModal'); localStorage.removeItem('ch_lim_snz');
      const w={}; w[dayKey()]=29*60; ls.set('ch_wt',w); limCheck(); r.push(M.hidden);
      w[dayKey()]=30*60; ls.set('ch_wt',w); limCheck(); r.push(M.hidden); r.push(document.querySelector('#limTxt').textContent.includes('30 min'));
      document.querySelector('[data-act=limmore]').click(); r.push(M.hidden);
      w[dayKey()]=40*60; ls.set('ch_wt',w); limCheck(); r.push(M.hidden);
      w[dayKey()]=45*60; ls.set('ch_wt',w); limCheck(); r.push(M.hidden);
      document.querySelector('[data-act=limdone]').click(); r.push(M.hidden);
      ls.set('ch_lim',0); limCheck(); r.push(M.hidden); return r})()""")
    check('daily limit card rules', lm == [True, False, True, True, True, False, True, True])
    pg.click('#meBody [data-lim="0"]'); W(200)
    check('daily limit off', pg.evaluate("ls.get('ch_lim',1)") == 0)
    # sleep timer: off by default; chip sets it; card shows when time is up; 15 more minutes restarts; off works; not saved
    check('sleep timer chips, off by default', pg.locator('#meBody [data-slp]').count() == 4 and pg.locator('#meBody [data-slp="0"].on').count() == 1)
    pg.click('#meBody [data-slp="30"]'); W(200)
    check('sleep timer set', pg.evaluate("slpSet===30 && slpEnd>Date.now()+29*60e3 && !localStorage.getItem('ch_slp')") and pg.locator('#meBody [data-slp="30"].on').count() == 1 and 'pause at' in pg.inner_text('#slpNote'))
    sl = pg.evaluate("""(()=>{const r=[]; const M=document.querySelector('#sleepModal');
      slpCheck(Date.now()); r.push(M.hidden);
      slpCheck(slpEnd+1000); r.push(M.hidden); r.push(slpEnd===0);
      document.querySelector('[data-act=slpmore]').click(); r.push(M.hidden); r.push(slpEnd>Date.now()+14*60e3);
      slpCheck(slpEnd+1); r.push(M.hidden);
      document.querySelector('[data-act=slpdone]').click(); r.push(M.hidden); return r})()""")
    check('sleep timer card rules', sl == [True, False, True, True, True, False, True])
    pg.evaluate("renderMe()"); W(300)
    pg.click('#meBody [data-slp="15"]'); W(100); pg.click('#meBody [data-slp="0"]'); W(200)
    check('sleep timer off', pg.evaluate("slpEnd===0 && slpSet===0") and 'Falling asleep' in pg.inner_text('#slpNote'))

    # calm mode: hides like/view/follower numbers, toggle saved on device
    check('calm toggle on Me page', pg.locator('#calmTog').count() == 1 and not pg.is_checked('#calmTog'))
    check('numbers shown by default', pg.locator('#meBody .stats div').count() == 3)
    pg.click('#calmTog'); W(300)
    cm = pg.evaluate("(()=>{const v={id:1,user_id:'u-x',path:'u-x/a.webm',views:1234,likes_count:56,topic:'funny',created_at:new Date().toISOString(),edits:{}}; const d=document.createElement('div'); d.innerHTML=gridHTML([v],'t'); return [ls.get('ch_calm',false), d.querySelector('.gv').textContent.includes('1.2K')]})()")
    check('calm mode hides numbers', cm == [True, False])
    pg.click('#bnav [data-nav=me]'); W(600)
    check('calm mode hides profile stats', pg.locator('#meBody .stats div').count() == 1)
    pg.click('#calmTog'); W(200)

    # bigger text: switch on Me page adds html.bigtext, captions get larger, saved on device
    check('bigger text toggle on Me page', pg.locator('#bigTog').count() == 1 and not pg.is_checked('#bigTog'))
    pg.click('#bigTog'); W(300)
    bt = pg.evaluate("[document.documentElement.classList.contains('bigtext'), ls.get('ch_big',false), getComputedStyle(document.querySelector('#meBody')).zoom]")
    check('bigger text on', bt[0] is True and bt[1] is True and str(bt[2]) in ('1.18',))
    pg.click('#bigTog'); W(200)
    check('bigger text off', pg.evaluate("!document.documentElement.classList.contains('bigtext') && ls.get('ch_big',true)===false"))

    # warm screen: switch on Me page adds html.warm (warm overlay that does not block taps), saved on device
    check('warm screen toggle on Me page', pg.locator('#warmTog').count() == 1 and not pg.is_checked('#warmTog'))
    pg.click('#warmTog'); W(300)
    wm = pg.evaluate("[document.documentElement.classList.contains('warm'), ls.get('ch_warm',false), getComputedStyle(document.body,'::after').pointerEvents, getComputedStyle(document.body,'::after').position]")
    check('warm screen on', wm == [True, True, 'none', 'fixed'])
    pg.click('#warmTog'); W(200)
    check('warm screen off', pg.evaluate("!document.documentElement.classList.contains('warm') && ls.get('ch_warm',true)===false"))
    # high contrast: switch on Me page adds html.hc (white notes, focus outline), saved on device
    check('high contrast toggle on Me page', pg.locator('#hcTog').count() == 1 and not pg.is_checked('#hcTog'))
    pg.click('#hcTog'); W(300)
    hc = pg.evaluate("[document.documentElement.classList.contains('hc'), ls.get('ch_hc',false), getComputedStyle(document.documentElement).getPropertyValue('--mute').trim()]")
    check('high contrast on', hc == [True, True, '#fff'])
    pg.click('#hcTog'); W(200)
    check('high contrast off', pg.evaluate("!document.documentElement.classList.contains('hc') && ls.get('ch_hc',true)===false"))
    # less motion: switch on Me page adds html.still (animations/transitions off), saved on device
    check('less motion toggle on Me page', pg.locator('#stillTog').count() == 1 and not pg.is_checked('#stillTog'))
    pg.click('#stillTog'); W(300)
    sm = pg.evaluate("[document.documentElement.classList.contains('still'), ls.get('ch_still',false), getComputedStyle(document.querySelector('.switch')).transitionDuration, getComputedStyle(document.querySelector('.switch')).animationName]")
    check('less motion on', sm[0] is True and sm[1] is True and sm[2] in ('0s','0s, 0s') and sm[3] == 'none')
    pg.click('#stillTog'); W(200)
    check('less motion off', pg.evaluate("!document.documentElement.classList.contains('still') && ls.get('ch_still',true)===false"))
    # hide comments: switch on Me page adds html.nocm and hides the 💬 buttons on slides
    check('hide comments toggle on Me page', pg.locator('#nocmTog').count() == 1 and not pg.is_checked('#nocmTog'))
    pg.click('#nocmTog'); W(300)
    nc = pg.evaluate("[document.documentElement.classList.contains('nocm'), ls.get('ch_nocm',false), [...document.querySelectorAll('.slide [data-act=comments]')].every(b => getComputedStyle(b).display === 'none'), document.querySelectorAll('.slide [data-act=comments]').length > 0]")
    check('hide comments on', nc == [True, True, True, True])
    pg.click('#nocmTog'); W(200)
    check('hide comments off', pg.evaluate("!document.documentElement.classList.contains('nocm') && ls.get('ch_nocm',true)===false && [...document.querySelectorAll('.slide [data-act=comments]')].some(b => getComputedStyle(b).display !== 'none')"))

    # data saver: switch on Me page, lower YouTube quality, no preloading of next uploads
    check('data saver toggle on Me page', pg.locator('#saverTog').count() == 1 and not pg.is_checked('#saverTog'))
    pg.click('#saverTog'); W(300)
    check('data saver on', pg.evaluate("ls.get('ch_saver',false)===true && saverOn() && /preload=\"none\"/.test(slideHTML({id:1,path:'a/b.webm',user_id:'x',edits:{}},0))"))
    pg.click('#bnav [data-nav=home]'); W(1500)
    ifr = pg.evaluate("[...document.querySelectorAll('.ytbox iframe')].map(f=>f.src)")
    check('data saver: one player, small quality', len(ifr) <= 1 and all('vq=small' in s for s in ifr))
    pg.click('#bnav [data-nav=me]'); W(600)
    pg.click('#saverTog'); W(200)
    check('data saver off', pg.evaluate("ls.get('ch_saver',true)===false && !saverOn()"))

    # subtitles on world videos: switch on Me page adds YouTube's caption option to the embed
    check('subtitles toggle on Me page', pg.locator('#ccTog').count() == 1 and not pg.is_checked('#ccTog'))
    pg.click('#ccTog'); W(200)
    check('subtitles on', pg.evaluate("ls.get('ch_cc',false)===true && ccOn()"))
    pg.click('#bnav [data-nav=home]'); W(1500)
    ifr = pg.evaluate("[...document.querySelectorAll('.ytbox iframe')].map(f=>f.src)")
    check('subtitles: one player with captions', len(ifr) <= 1 and all('cc_load_policy=1' in s for s in ifr))
    pg.click('#bnav [data-nav=me]'); W(600)
    pg.click('#ccTog'); W(200)
    check('subtitles off', pg.evaluate("ls.get('ch_cc',true)===false && !ccOn()"))

    # my topics: hide a topic from the topic bar and For You, bring it back
    check('my topics on Me page', pg.locator('#meBody [data-htopic]').count() == 20)
    pg.click('#meBody [data-htopic=politics]'); W(200); pg.click('#meBody [data-htopic=news]'); W(200)
    ht = pg.evaluate("[JSON.stringify(ls.get('ch_hidetopics',[])), !!document.querySelector('#topics [data-topic=politics]'), !!document.querySelector('#topics [data-topic=news]'), !!document.querySelector('#topics [data-topic=funny]'), (()=>{const fm=feedMode,tp=topic; feedMode='topic'; topic='foryou'; const r=curTopics().includes('news'); feedMode=fm; topic=tp; return r})()]")
    check('hidden topics leave bar and For You', ht == ['["politics","news"]', False, False, True, False])
    check('hidden topic chip marked', pg.get_attribute('#meBody [data-htopic=news]', 'aria-pressed') == 'false')
    pg.click('#meBody [data-htopic=news]'); W(200); pg.click('#meBody [data-htopic=politics]'); W(200)
    check('topics come back', pg.evaluate("ls.get('ch_hidetopics',[]).length") == 0 and pg.locator('#topics [data-topic=news]').count() == 1)

    # read aloud: world video title via the ⋯ menu, upload words + caption (hashtags spoken as words, Bangla voice)
    pg.evaluate("Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{speak(u){window._said=u.text+'|'+u.lang},cancel(){window._cancels=(window._cancels||0)+1}}})")
    pg.click('#bnav [data-nav=home]'); W(800)
    pg.evaluate("cur && cur.querySelector('[data-act=more]').click()"); W(400)
    sy = pg.locator('#moreOpts [data-mact=say]')
    check('read aloud in video menu', sy.count() == 1)
    if sy.count(): sy.click(); W(300)
    check('read aloud speaks', bool(pg.evaluate("window._said")))
    st = pg.evaluate("sayText({id:9,caption:'ভালো দিন #food @rahim https://x.y',edits:{texts:[{t:'Hello'},{t:'😀'}]}}) + '|' + sayLang('ভালো')")
    check('read aloud text', st == 'Hello. ভালো দিন food rahim|bn-BD')
    check('read aloud includes description', pg.evaluate("sayText({id:9,caption:'Hi',edits:{alt:'A dog runs'}})") == 'A dog runs. Hi')
    closeModals()

    # viewer playback speed on Chatter uploads (not on world videos)
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('#feed .slide')].find(x=>!x.classList.contains('yt'));if(s)$('#feed').scrollTop=s.offsetTop})()"); W(900)
    check('upload slide active for speed', pg.evaluate("!!cur && !cur.classList.contains('yt')"))
    pg.evaluate("cur.querySelector('[data-act=more]').click()"); W(400)
    check('speed row in upload menu', pg.locator('#moreOpts .spdrow [data-mact^=spd]').count() == 5)
    sp = pg.locator('#moreOpts [data-mact="spd:0.75"]')
    if sp.count(): sp.click(); W(300)
    check('speed applied to video', pg.evaluate("(()=>{const v=cur.querySelector('video'),e=cleanEdits(vidOf(cur).edits);return vSpd===0.75 && Math.abs(v.playbackRate-(e.speed||1)*0.75)<0.01})()"))
    closeModals()
    pg.evaluate("cur.querySelector('[data-act=more]').click()"); W(300)
    check('speed choice marked', pg.get_attribute('#moreOpts [data-mact="spd:0.75"]', 'aria-pressed') == 'true')
    pg.click('#moreOpts [data-mact="spd:1"]'); W(300)
    check('speed back to normal', pg.evaluate("vSpd===1 && Math.abs(cur.querySelector('video').playbackRate-(cleanEdits(vidOf(cur).edits).speed||1))<0.01"))
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('#feed .slide.yt')][0];if(s){cur=s;s.querySelector('[data-act=more]').click()}})()"); W(300)
    check('no speed row on world video', pg.locator('#moreOpts .spdrow').count() == 0)
    closeModals()

    # hide a world channel from the ⋯ menu, then bring it back on the Me page
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('.slide')].find(x=>{const v=vidOf(x);return v&&v.yt&&v.source});if(s){cur=s;s.querySelector('[data-act=more]').click()}})()"); W(400)
    yc = pg.locator('#moreOpts [data-mact=ych]')
    check('hide channel in world video menu', yc.count() == 1)
    chn = pg.evaluate("vidOf(cur).source")
    if yc.count(): yc.click(); W(500)
    hc = pg.evaluate("(n)=>[JSON.stringify(ls.get('ch_ybch',[])), ytBlockCh.has(chKey(n)), (()=>{const fm=feedMode; feedMode='topic'; const r=buildList().filter(v=>v.yt&&v.source===n).length; feedMode=fm; return r})()]", chn) if pg.evaluate("typeof buildList==='function'") else pg.evaluate("(n)=>[JSON.stringify(ls.get('ch_ybch',[])), ytBlockCh.has(chKey(n)), 0]", chn)
    check('channel hidden', hc == [json.dumps([chn], separators=(',', ':')), True, 0])
    check('hidden channel skipped when loading', pg.evaluate("(n)=>{const a=[];ytAdd({vid:'ZZZZZZZZZZ1',title:'t',source:n.toUpperCase()},'funny',a);return a.length}", chn) == 0)
    closeModals(); pg.click('#bnav [data-nav=me]'); W(600)
    uc = pg.locator('#meBody [data-unch]')
    check('hidden channels listed on Me page', uc.count() == 1)
    if uc.count(): uc.click(); W(300)
    check('channel shown again', pg.evaluate("(n)=>ls.get('ch_ybch',[]).length===0 && !ytBlockCh.has(chKey(n))", chn) and pg.locator('#meBody [data-unch]').count() == 0)
    # muted words: add on the Me page, hides world videos, Chatter videos and comments with that word
    pg.fill('#muteIn', 'Video 3'); pg.press('#muteIn', 'Enter'); W(400)
    check('muted word saved', pg.evaluate("JSON.stringify(ls.get('ch_mutew',[]))") == '["video 3"]' and pg.locator('#meBody [data-unmute]').count() == 1)
    check('muted word hides world videos', pg.evaluate("(()=>{const fm=feedMode; feedMode='topic'; const l=buildList(); feedMode=fm; return l.length>0 && !l.some(v=>v.yt&&v.title.toLowerCase().includes('video 3'))})()"))
    check('muted word hides Chatter videos', pg.evaluate("vMuted({caption:'my VIDEO 3 here',tags:[],user_id:'someone-else'}) && !vMuted({caption:'ok',tags:['#fun'],user_id:'someone-else'})"))
    pg.evaluate("renderComments([{id:901,user_id:'o1',text:'this has video 3 in it',created_at:new Date().toISOString()},{id:902,user_id:'o2',text:'lovely',created_at:new Date().toISOString()}])")
    check('muted word hides comments', pg.locator('#cmList [data-cid]').count() == 1 and pg.locator('#cmList .mutednote').count() == 1)
    pg.fill('#muteIn', 'x'); pg.click('#meBody [data-muteadd]'); W(200)
    check('too-short muted word refused', pg.evaluate("ls.get('ch_mutew',[]).length") == 1)
    pg.click('#meBody [data-unmute]'); W(300)
    check('muted word removed', pg.evaluate("ls.get('ch_mutew',[]).length") == 0 and pg.locator('#meBody [data-unmute]').count() == 0)
    # gratitude jar: add, bad words refused, pick, remove
    pg.fill('#gratIn', 'My mum made tea'); pg.press('#gratIn', 'Enter'); W(400)
    check('gratitude saved', pg.evaluate("ls.get('ch_grat',[]).length") == 1 and pg.locator('#meBody .grat li').count() == 1 and 'Today' in pg.locator('#meBody .grat li').first.inner_text())
    pg.fill('#gratIn', 'porn'); pg.click('#meBody [data-gratadd]'); W(300)
    check('gratitude bad word refused', pg.evaluate("ls.get('ch_grat',[]).length") == 1)
    pg.fill('#gratIn', '<b>sun</b>'); pg.click('#meBody [data-gratadd]'); W(300)
    check('gratitude escaped', pg.locator('#meBody .grat b').count() == 0 and pg.locator('#meBody .grat li').count() == 2)
    pg.click('#meBody [data-gratpick]'); W(300)
    pg.click('#meBody [data-gratdel]'); W(300)
    check('gratitude removed', pg.evaluate("ls.get('ch_grat',[]).length") == 1 and pg.locator('#meBody .grat li').count() == 1)
    # what For You learned: interests shown on the Me page, forget one, start fresh
    pg.evaluate("aff={'t:food':9,'#cricket':4,'t:news':-3,'u:x':5}; ls.set('ch_aff',aff); renderMe()"); W(500)
    fg = pg.locator('#meBody [data-forget]')
    check('learned interests listed', fg.count() == 2 and 'Food' in fg.first.inner_text())
    pg.locator('#meBody [data-forget="#cricket"]').click(); W(300)
    check('forget one interest', pg.evaluate("!('#cricket' in ls.get('ch_aff',{})) && ls.get('ch_aff',{})['t:food']===9") and pg.locator('#meBody [data-forget]').count() == 1)
    pg.click('#meBody [data-act=learnreset]'); W(500)
    check('start For You fresh', pg.evaluate("JSON.stringify(ls.get('ch_aff',null))==='{}' && Object.keys(aff).length===0") and pg.locator('#meBody [data-forget]').count() == 0)
    pg.evaluate("aff={'<b>x</b>':3,'#<i>y</i>':3}; renderMe()"); W(400)
    check('learned interests escaped', pg.locator('#meBody [data-forget] i').count() == 0)
    pg.click('#bnav [data-nav=home]'); W(500)

    # recently watched: videos you opened are listed on the Me page (on device only), with a clear button
    hl = pg.evaluate("[watched.length, watched.some(x=>x.yt), watched.some(x=>!x.yt)]")
    check('recently watched recorded', hl[0] >= 2 and hl[1] and hl[2])
    pg.click('#bnav [data-nav=me]'); W(600)
    check('recently watched on Me page', pg.locator('#meBody [data-grid=hist] [data-gv]').count() >= 2)
    pg.locator('#meBody [data-grid=hist] [data-gv]').first.click(); W(800)
    check('recently watched opens a video', pg.evaluate("view") == 'home' and pg.evaluate("!!cur"))
    pg.click('#bnav [data-nav=me]'); W(600)
    pg.click('#meBody [data-act=histclear]'); W(400)
    check('recently watched cleared', pg.evaluate("ls.get('ch_watched',[]).length") == 0 and pg.locator('#meBody [data-grid=hist]').count() == 0)
    pg.click('#bnav [data-nav=home]'); W(500)

    # break card: 1-minute guided breathing
    pg.evaluate("brIdea(); document.getElementById('breakModal').hidden=false"); W(200)
    i1 = pg.evaluate("document.getElementById('brIdea').textContent")
    check('break idea shown', pg.evaluate("BR_IDEAS.includes(document.getElementById('brIdea').textContent)"))
    pg.click('#breakModal [data-act=bridea]'); W(200)
    check('another break idea', pg.evaluate("document.getElementById('brIdea').textContent") != i1 and pg.evaluate("BR_IDEAS.includes(document.getElementById('brIdea').textContent)"))
    pg.click('#brBtn'); W(300)
    check('breathing starts', pg.evaluate("!document.getElementById('brBox').hidden && document.getElementById('brTxt').textContent==='Breathe in…' && document.getElementById('brBtn').hidden"))
    W(4300)
    check('breathing moves to hold', pg.evaluate("document.getElementById('brTxt').textContent") == 'Hold…')
    pg.click('#breakModal [data-act=breakskip]'); W(300)
    check('breathing stops on close', pg.evaluate("document.getElementById('breakModal').hidden && document.getElementById('brBox').hidden && !document.getElementById('brBtn').hidden"))

    # auto-scroll: off by default (videos repeat); when on, the next video starts when one finishes
    check('auto-scroll off by default', pg.evaluate("autoOn()") is False)
    pg.click('#bnav [data-nav=me]'); W(600)
    check('auto-scroll switch on Me page', pg.locator('#meBody #autoTog').count() == 1)
    pg.click('#meBody #autoTog'); W(300)
    check('auto-scroll saved', pg.evaluate("ls.get('ch_auto',false)") is True)
    pg.click('#bnav [data-nav=home]'); W(500)
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('#feed .slide')].find(x=>!x.classList.contains('yt')&&x.nextElementSibling);if(s)$('#feed').scrollTop=s.offsetTop})()"); W(900)
    a0 = pg.evaluate("cur && !cur.classList.contains('yt') ? cur.dataset.id : null")
    check('auto-scroll: upload playing without loop', a0 is not None and pg.evaluate("cur.querySelector('video').loop") is False)
    pg.evaluate("(()=>{const v=cur.querySelector('video');v.dispatchEvent(new Event('ended'))})()"); W(1200)
    check('auto-scroll moves to next video', pg.evaluate("cur && cur.dataset.id") != a0)
    pg.evaluate("(()=>{const y=[...document.querySelectorAll('#feed .slide.yt')].find(x=>x.nextElementSibling);$('#feed').scrollTop=y.offsetTop})()"); W(900)
    y0 = pg.evaluate("cur.dataset.id")
    pg.evaluate("cur.dataset.dur='20';cur.dataset.lt='19.5'")
    pg.evaluate("window.dispatchEvent(new MessageEvent('message',{data:JSON.stringify({event:'infoDelivery',info:{currentTime:0.2}}),origin:'https://www.youtube-nocookie.com',source:cur.querySelector('.ytbox iframe').contentWindow}))"); W(1200)
    check('auto-scroll after world video loops', pg.evaluate("cur.dataset.id") != y0)
    pg.click('#bnav [data-nav=me]'); W(600)
    pg.click('#meBody #autoTog'); W(300)
    pg.click('#bnav [data-nav=home]'); W(500)
    check('auto-scroll off again: videos repeat', pg.evaluate("ls.get('ch_auto',true)") is False)
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('#feed .slide')].find(x=>!x.classList.contains('yt')&&x!==cur);$('#feed').scrollTop=s.offsetTop})()"); W(900)
    check('upload loops again when auto-scroll is off', pg.evaluate("!cur.classList.contains('yt') && cur.querySelector('video').loop") is True)

    # clean view: hide buttons and words from the ⋯ menu (world and Chatter videos), Show buttons / Esc / leaving brings them back
    pg.evaluate("(()=>{const y=document.querySelector('#feed .slide.yt');$('#feed').scrollTop=y.offsetTop})()"); W(800)
    pg.locator('.slide.yt [data-act=more]').first.evaluate("b=>cur.querySelector('[data-act=more]').click()"); W(300)
    pg.click('#moreOpts [data-mact=clean]'); W(300)
    check('clean view hides buttons', pg.evaluate("document.body.classList.contains('clean') && getComputedStyle(cur.querySelector('.rail')).display==='none' && getComputedStyle(document.getElementById('bnav')).display==='none' && document.getElementById('moreModal').hidden"))
    pg.click('#cleanX'); W(300)
    check('show buttons again', pg.evaluate("!document.body.classList.contains('clean') && !document.getElementById('cleanX') && getComputedStyle(cur.querySelector('.rail')).display!=='none'"))
    pg.evaluate("(()=>{const s=[...document.querySelectorAll('#feed .slide')].find(x=>!x.classList.contains('yt'));$('#feed').scrollTop=s.offsetTop})()"); W(800)
    pg.evaluate("cur.querySelector('[data-act=more]').click()"); W(300)
    check('clean view in Chatter video menu', pg.locator('#moreOpts [data-mact=clean]').count() == 1)
    pg.click('#moreOpts [data-mact=clean]'); W(300)
    pg.keyboard.press('Escape'); W(200)
    check('Esc leaves clean view', pg.evaluate("!document.body.classList.contains('clean')"))
    pg.evaluate("setClean(true)"); pg.evaluate("show('me')"); W(200)
    check('leaving home leaves clean view', pg.evaluate("!document.body.classList.contains('clean') && !document.getElementById('cleanX')"))
    pg.evaluate("show('home')"); W(300)

    # how to use Chatter: link at the bottom of the Me page opens the guide in the rules sheet
    pg.click('#bnav [data-nav=me]'); W(600)
    check('how-to link on Me page', pg.locator('#meBody [data-open=howto]').count() == 1)
    pg.click('#meBody [data-open=howto]'); W(400)
    check('how-to guide opens', pg.evaluate("!$('#rulesModal').hidden && $('#howTo').getBoundingClientRect().top < innerHeight && $('#rulesModal').innerText.includes('swipe up')"))
    pg.click('#rulesModal [data-close]'); W(200)
    pg.click('#bnav [data-nav=home]'); W(400)

    check('zero page errors', not errs)
    if errs: print('\n'.join(errs[:10]))
    b.close()
srv.shutdown()
print('FAILED: %s' % fails if fails else 'ALL PASS')
sys.exit(1 if fails else 0)
