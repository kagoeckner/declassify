#!/usr/bin/env python3
"""Real local HTTP conversational UI checks with clearly labeled generation doubles.

A temporary synthetic DB/account/server is created and removed. No AWS, real
model, normal application database or credential/browser-state export is used.
"""
from __future__ import annotations
import argparse,asyncio,hashlib,json,secrets,socket,subprocess,sys,tempfile,threading
from pathlib import Path
from datetime import UTC,datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import uvicorn
from playwright.async_api import async_playwright,expect
from app import db,inference,main
from app.policy import evaluate_document
from app.settings import Settings

DOCUMENT='CHAT-UI-DOUBLE'
PREVIEW='CHAT-UI-PREVIEW'
BODY=('WHOLLY SYNTHETIC UI TEST DOUBLE FIXTURE. Résumé 🧭 Unicode provenance.\n\n'
      'The fictional office assigned Jordan Lee to prepare a one-page agenda.\n\n'
      '<img src=x onerror=sourceExecuted()> is quoted fictional source text.\n\n'
      +'\n\n'.join(f'Unrelated synthetic paragraph {n} records ordinary inventory checks.' for n in range(20)))
LONG_QUESTION=('Please give a conversational explanation of the ideas in the supplied material. '
 'I would like several short paragraphs and a few numbered points, with any terms explained in plain language. '
 'Include the important names, dates, relationships and facts that appear in the material, and distinguish them from details that cannot be determined from the text. '
 'Please use the provided references, keep the answer grounded, and avoid adding outside examples.')


def fixture(path,sock):
 origin=f'http://127.0.0.1:{sock.getsockname()[1]}'
 config=Settings(environment='cloud',demo_mode=False,database_path=path/'ui.db',secure_cookies=False,public_origin=origin,
                 vllm_base_url='http://vllm:8000/v1',vllm_api_key='ui-test-double-key',vllm_api_key_file=None,enable_experimental_guidance=False)
 db.settings=main.settings=config;db.init_database()
 password=secrets.token_urlsafe(24)
 admin=db.create_admin('chat-ui-admin',password);analyst=db.create_regular_user(admin['id'],'chat-ui-analyst',password)
 for document_id in (DOCUMENT,PREVIEW):
  db.insert_document({'id':document_id,'title':'UI TEST DOUBLE — document conversation','body':BODY,
                     'document_date':f'{datetime.now(UTC).year-25}-01-01','source_type':'synthetic','synthetic':True,
                     'classification':'CONFIDENTIAL','permanent_historical_value':True,'review_type':'AUTOMATIC'})
  db.save_recommendation(document_id,evaluate_document(db.get_document(document_id)).to_dict())
 token=db.create_session(admin['id'])[0];db.assign_document(DOCUMENT,analyst['id'],admin['id'],token);db.delete_session(token)
 calls=[];slow_started=threading.Event();slow_release=threading.Event()
 def generated(excerpt,question,recent_turns,*,config,references=None):
  messages=inference.validate_chat_input(excerpt,question,recent_turns,references)
  calls.append({'question':question,'reference_kinds':[ref['kind'] for ref in references or []],'history_turns':len(recent_turns)})
  if 'failure test' in question:raise inference.InferenceUnavailable('UI double unavailable')
  if 'slow test' in question:slow_started.set();assert slow_release.wait(timeout=20)
  ids=[ref['id'] for ref in references or []]
  citation='['+(ids[0] if ids else 'D1')+']'
  if 'invalid citation test' in question:citation='[G999]'
  output=('UI TEST DOUBLE ONLY. This is a realistic long layout response for interface testing; it is not a result from Qwen and does not establish model quality. '
          'An analyst would begin by **reading the source** and confirming its context before preparing a supported recommendation. '+citation+'\n\n'
          'The workspace brings the document, guidance and workflow into view together. The analyst still needs to distinguish factual statements from platform instructions, '
          'confirm which authority applies, and record unresolved questions. A longer conversational reply should remain easy to read while the source and recommendation remain editable.\n\n'
          '- Read the source and verify the dates, markings and originator.\n'
          '- Consult the relevant guidance and keep an explanation for each proposed blackout.\n'
          '- Write a supported recommendation for the next authority in the workflow.\n\n'
          '1. **Verify context** before using an answer.\n2. Keep the source visible while drafting.\n3. Record unresolved questions.\n\n'
          'For this synthetic fixture, Jordan Lee prepared a one-page agenda. Treat a suggested answer as a reading aid and compare it with the quoted passages. '
          'The visual test also includes literal HTML-looking text: <img src=x onerror=replyExecuted()>; it must stay text.')
  return inference.GeneratedAnswer(prompt=db.canonical_json(messages),model=inference.SELECTED_MODEL,model_revision=config.vllm_model_revision,
                                   output=output,generation_settings={'test_double':True},elapsed_seconds=.001,request_id=f'ui-explicit-double-{len(calls)}')
 inference.generate_chat_answer=generated
 def no_network(*args,**kwargs):raise AssertionError('No real model or external network is allowed in this UI regression')
 inference.requests.sessions.Session.request=no_network
 return origin,password,calls,slow_started,slow_release


async def login(page,origin,username,password):
 await page.goto(origin+'/login');await page.get_by_label('Username').fill(username);await page.get_by_label('Password',exact=True).fill(password)
 await page.get_by_role('button',name='Sign in',exact=True).click()

async def open_chat(page):
 await page.locator('#review-ask-link').click()
 await expect(page.locator('#document-chat-status')).to_contain_text('Conversation loaded')

async def send(page,text):
 await page.locator('#document-chat-question').fill(text);await page.locator('#document-chat-question').press('Enter')
 await expect(page.locator('#document-chat-status')).to_contain_text('Reply ready')

async def readability(page):
 assert await page.locator('.document-chat-note,.document-chat-reviewed-check,[data-chat-save]').count()==0
 data=await page.locator('.document-chat-assistant .document-chat-message-text').last.evaluate("""text=>{const r=text.getBoundingClientRect();return {textWidth:r.width,articleWidth:text.closest('article').getBoundingClientRect().width,paragraphs:text.querySelectorAll('p').length};}""")
 assert data['textWidth']>180 and data['textWidth']<=data['articleWidth'] and data['paragraphs']>=2,data
 assert await page.locator('.document-chat-message-text ul li').count()>=3
 assert await page.locator('.document-chat-message-text ol li').count()>=3
 assert await page.locator('.document-chat-message-text strong').count()>=1
 assert await page.locator('.document-chat-messages img,.document-chat-messages script').count()==0
 assert await page.evaluate('()=>typeof replyExecuted+":"+typeof sourceExecuted')=='undefined:undefined'
 return data

async def exercise(origin,password,calls,slow_started,slow_release,args):
 args.evidence_dir.mkdir(parents=True,exist_ok=True);checks=[];errors=[]
 async with async_playwright() as p:
  browser=await p.chromium.launch(executable_path=str(args.chromium),headless=True,args=['--no-sandbox'])
  for role,username in (('analyst','chat-ui-analyst'),('administrator','chat-ui-admin')):
   context=await browser.new_context(viewport={'width':1366,'height':900});page=await context.new_page();page.set_default_timeout(12000)
   page.on('pageerror',lambda _:errors.append('page_error'));page.on('dialog',lambda dialog:dialog.accept())
   await login(page,origin,username,password)
   launcher=page.locator('#review-ask-link')
   await expect(launcher).to_be_visible();assert await launcher.evaluate('e=>getComputedStyle(e).position')=='fixed'
   await open_chat(page);await expect(page.locator('#document-chat-panel')).to_have_attribute('data-scope','workspace')
   before=len(calls);await page.locator('#document-chat-question').fill(LONG_QUESTION);await page.locator('#document-chat-question').press('Shift+Enter')
   await expect(page.locator('#document-chat-question')).to_have_value(LONG_QUESTION+'\n');await page.locator('#document-chat-question').press('Enter')
   await expect(page.locator('#document-chat-status')).to_contain_text('Reply ready');assert len(calls)==before+1
   assert set(calls[-1]['reference_kinds'])<={'guidance','workflow'} and 'document' not in calls[-1]['reference_kinds']
   readable=await readability(page);checks.append({'role':role,'group':'workspace_recorded_conversation','passed':True,'measurements':readable,'question_characters':len(LONG_QUESTION)})
   await page.locator('.document-chat-evidence summary').last.click();await expect(page.locator('.document-chat-reference').first).to_be_visible()
   workspace_thread=await page.locator('#document-chat-threads').input_value();before_reload=len(calls)
   await page.reload();await open_chat(page)
   assert await page.locator('#document-chat-threads').input_value()==workspace_thread and await page.locator('.document-chat-assistant').count()==1 and len(calls)==before_reload
   assert await page.locator('nav[aria-label="Primary navigation"] a[href="/answers"]').count()==0
   await expect(page.locator('.document-chat-recording')).to_contain_text('workspace chat is recorded with your account')
   before=len(calls)
   await send(page,'May I release a 25-year-old document publicly?')
   assert len(calls)==before
   await expect(page.locator('.document-chat-speaker').last).to_have_text('Assistant')
   await page.locator('.document-chat-reply-details summary').last.click()
   await expect(page.locator('.document-chat-reply-details').last).to_contain_text('No model was called')
   await send(page,'How do I add a document to my queue and start it?')
   assert len(calls)==before
   await expect(page.locator('.document-chat-speaker').last).to_have_text('Assistant')
   await expect(page.locator('.document-chat-message-text').last).to_contain_text('Claim document')
   await expect(page.locator('.document-chat-message-text').last).to_contain_text('Start queue')
   checks.append({'role':role,'group':'honest_application_reference_origins','passed':True,'actual_model_requests':0})
   await page.locator('#close-document-chat').click()
   guide=await page.locator('nav[aria-label="Primary navigation"] a').filter(has_text='Analyst Guide').get_attribute('href')
   routes=['/guidance',guide,'/answers']+(['/admin/users','/audit'] if role=='administrator' else ['/documents/'+PREVIEW+'/preview'])
   for route in routes:
    await page.goto(origin+route);await expect(launcher).to_be_visible();await open_chat(page)
    await expect(page.locator('#document-chat-panel')).to_have_attribute('data-scope','workspace')
    assert await page.evaluate('()=>document.documentElement.scrollWidth<=innerWidth+1 && document.querySelector(".page").scrollWidth<=document.querySelector(".page").clientWidth+1')
    await page.locator('#close-document-chat').click()
   checks.append({'role':role,'group':'persistent_launcher_authenticated_routes','passed':True,'route_count':len(routes),'global_does_not_use_document_source':True})
   await page.goto(origin+'/documents/'+DOCUMENT)
   rationale=page.locator('#analyst-rationale');await rationale.fill('Review draft retained beside the conversational assistant.')
   await page.locator('input[name="assessment"][value="declassify_with_redactions"]').check()
   if await page.locator('#redaction-dialog').is_visible():await page.locator('#start-redacting').click()
   await page.locator('#passage-picker > summary').click();await page.locator('#passage-query').fill('Jordan Lee');await page.locator('#find-passage').click()
   await page.get_by_role('button',name='Black out occurrence 1',exact=True).click();await page.locator('#redaction-reason').fill('Synthetic UI annotation preserved during chat.');await page.get_by_role('button',name='Apply blackout',exact=True).click()
   annotation=await page.locator('#redactions-json').input_value()
   primary_before=await page.locator('#case-primary-work').bounding_box()
   await open_chat(page);await expect(page.locator('#document-chat-panel')).to_have_attribute('data-scope','document')
   primary_after=await page.locator('#case-primary-work').bounding_box();assert primary_before['x']==primary_after['x'] and primary_before['width']==primary_after['width']
   await send(page,LONG_QUESTION)
   assert 'document' in calls[-1]['reference_kinds']
   document_reference_count=len(calls[-1]['reference_kinds']);initial_thread=await page.locator('#document-chat-threads').input_value()
   await readability(page)
   await page.locator('.document-chat-evidence summary').last.click()
   ref=page.locator('.document-chat-reference').filter(has=page.get_by_role('button',name='Show in document',exact=True)).first
   quote=await ref.locator('blockquote').inner_text();assert quote in BODY
   await ref.get_by_role('button',name='Show in document',exact=True).click();await expect(page.locator('#document-text')).to_be_focused()
   assert await page.evaluate('()=>window.getSelection().toString()')==quote;await expect(page.locator('#redactions-json')).to_have_value(annotation)
   await page.locator('#reveal-recommendation').click();await expect(page.locator('#suggestions-status')).to_contain_text('Suggestions loaded')
   await page.locator('.document-chat-evidence summary').last.click()
   for width in (1440,1366,1100,950,390):
    await page.set_viewport_size({'width':width,'height':900})
    geometry=await page.evaluate("""()=>{const b=s=>{const r=document.querySelector(s).getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width};};return {viewport:innerWidth,scrollWidth:document.documentElement.scrollWidth,chat:b('#document-chat-panel'),primary:b('#case-primary-work'),reference:b('#suggestions-panel'),launcher:b('#review-ask-link'),position:getComputedStyle(document.querySelector('#document-chat-panel')).position,modal:!!document.querySelector(':modal')};}""")
    assert geometry['scrollWidth']<=width+1 and not geometry['modal'],geometry
    assert geometry['position']=='fixed' and geometry['chat']['left']>=0 and geometry['chat']['right']<=width and geometry['chat']['top']>=8 and geometry['chat']['bottom']+8<=geometry['launcher']['top'],geometry
    assert geometry['primary']['right']+8<=geometry['reference']['left'] or geometry['primary']['bottom']+8<=geometry['reference']['top'],geometry
    readable=await readability(page)
    checks.append({'role':role,'group':'popup_and_automatically_recorded_text','width':width,'passed':True,'geometry':geometry,'readability':readable})
    if width in (1366,390):
     await expect(page.locator('#document-chat-panel')).to_be_visible()
     await page.locator('#document-chat-messages').evaluate("e=>{const reply=e.querySelector('.document-chat-assistant');e.scrollTop=reply ? reply.offsetTop-e.offsetTop : 0;}")
     await page.screenshot(path=str(args.evidence_dir/f'{role}-{width}-recorded-conversation-double.png'),style='.header-tools, #assignment-owner { visibility: hidden !important; }')
   await page.set_viewport_size({'width':1366,'height':900});await page.locator('#close-suggestions').click()
   recorded=await page.request.get(origin+'/api/documents/'+DOCUMENT+'/chat?thread_id='+initial_thread)
   recorded_view=await recorded.json();assert len(recorded_view['turns'])==1 and recorded_view['turns'][0]['saved_at'] is None
   earlier_answer=recorded_view['turns'][0]['answer_url'];assert earlier_answer
   await expect(page.locator('.document-chat-recording')).to_contain_text('put decision reasoning in Analyst rationale')
   await page.goto(origin+earlier_answer);await expect(page.locator('#answer-chat-references-title')).to_be_visible()
   assert await page.locator('.answer-chat-reference').count()==document_reference_count
   await page.goto(origin+'/documents/'+DOCUMENT);await open_chat(page);before=len(calls)
   await send(page,'Can you explain the next step in more detail?');assert len(calls)==before+1 and calls[-1]['history_turns']>=1
   await send(page,'invalid citation test: explain the review workflow')
   assert await page.locator('#document-chat-threads').input_value()==initial_thread and await page.locator('.document-chat-assistant').count()==3 and calls[-1]['history_turns']>=2
   checks.append({'role':role,'group':'three_turn_continuous_thread_no_manual_selection','passed':True})
   await page.locator('.document-chat-evidence summary').last.click();await expect(page.locator('.document-chat-evidence').last).to_contain_text('reference that was not provided')
   assert await page.locator('.document-chat-evidence').last.get_by_role('link',name='G999',exact=True).count()==0
   await page.locator('#document-chat-question').fill('Unsent paragraph retained while I keep working.')
   await rationale.focus();await page.keyboard.press('Escape');await expect(page.locator('#document-chat-panel')).to_be_visible()
   await page.locator('#document-chat-title').focus();await page.keyboard.press('Escape');await expect(page.locator('#document-chat-panel')).to_be_hidden();await expect(rationale).to_be_focused()
   await launcher.click();await expect(page.locator('#document-chat-question')).to_have_value('Unsent paragraph retained while I keep working.')
   await page.locator('#document-chat-new').click();await expect(page.locator('#document-chat-status')).to_contain_text('New conversation ready')
   await expect(page.locator('#document-chat-question')).to_have_value('Unsent paragraph retained while I keep working.')
   await page.locator('.document-chat-conversations > summary').click();await page.locator('#document-chat-threads').select_option(index=1);await expect(page.locator('.document-chat-assistant')).to_have_count(3)
   await page.locator('#document-chat-question').fill('failure test: explain the workflow');await page.locator('#document-chat-question').press('Enter')
   await expect(page.locator('#document-chat-status')).to_contain_text('No reply was completed')
   before=len(calls);await page.get_by_role('button',name='Edit and ask again',exact=True).last.click();assert len(calls)==before
   lost_received=asyncio.Event();lost_release=asyncio.Event()
   async def lost(route):
    await route.fetch();lost_received.set();await lost_release.wait();await route.abort('connectionreset')
   pattern='**/api/documents/'+DOCUMENT+'/chat'
   await page.route(pattern,lambda route:lost(route) if route.request.method=='POST' else route.continue_())
   await page.locator('#document-chat-question').fill('Explain the workflow after a lost response.');await page.locator('#document-chat-question').press('Enter')
   await asyncio.wait_for(lost_received.wait(),timeout=10);await page.locator('#document-chat-question').fill('Next draft survives an uncertain previous reply.');lost_release.set()
   await expect(page.locator('#document-chat-error')).to_contain_text('could not be confirmed');await expect(page.locator('#document-chat-send')).to_be_disabled()
   before=len(calls);await page.unroute(pattern);await page.locator('#document-chat-retry').click();await expect(page.locator('#document-chat-status')).to_contain_text('Stored reply recovered');assert len(calls)==before;await expect(page.locator('#document-chat-question')).to_have_value('Next draft survives an uncertain previous reply.')
   slow_started.clear();slow_release.clear();await page.locator('#document-chat-question').fill('slow test: explain the workflow');await page.locator('#document-chat-question').press('Enter')
   for _ in range(100):
    if slow_started.is_set():break
    await asyncio.sleep(.03)
   assert slow_started.is_set();await expect(page.locator('.document-chat-optimistic .document-chat-message-text')).to_have_text('slow test: explain the workflow');await expect(page.locator('.document-chat-typing')).to_be_visible();await expect(page.locator('#document-chat-question')).to_have_value('');await page.locator('#document-chat-question').fill('My next thought while the reply is pending.');await expect(page.locator('#document-chat-send')).to_be_disabled();await rationale.fill('Review remains editable while a labeled local double is pending.');await page.locator('#close-document-chat').click();slow_release.set()
   await expect(page.locator('#document-chat-activity')).to_contain_text('Chat reply ready');await launcher.click();await expect(page.locator('#document-chat-question')).to_have_value('My next thought while the reply is pending.');assert await page.locator('.document-chat-typing,.document-chat-optimistic').count()==0
   assert await page.evaluate('()=>localStorage.length+sessionStorage.length')==0
   await page.locator('#document-chat-question').fill('Tab departure');await page.locator('#document-chat-send').focus();await page.keyboard.press('Tab')
   assert await page.evaluate('()=>!document.activeElement.closest("#document-chat-panel")')
   await page.goto(origin+'/documents/'+DOCUMENT+'/ask');await expect(page.locator('#ask-excerpt')).to_have_value('');await page.locator('#ask-question').fill('What did Jordan prepare?');await expect(page.locator('#ask-generate')).to_be_enabled()
   checks.append({'role':role,'group':'automatic_history_sources_recovery_and_focus','passed':True,'doc_guidance_workflow_refs':True,'earlier_answer_reference_provenance':True,'manual_note_controls_absent':True,'unknown_citation_honest':True,'drafts_and_candidate_annotation_preserved':True,'no_browser_storage':True})
   await page.locator('form[action="/logout"] button:visible').click();await expect(page.get_by_role('button',name='Sign in',exact=True)).to_be_visible();await context.close()
   # 200% browser-zoom equivalent: 1366x900 physical area, 683x450 CSS pixels at DPR2.
   zoom=await browser.new_context(viewport={'width':683,'height':450},device_scale_factor=2);z=await zoom.new_page();z.set_default_timeout(12000);z.on('dialog',lambda dialog:dialog.accept())
   await login(z,origin,username,password);await z.goto(origin+'/documents/'+DOCUMENT);before=len(calls);await open_chat(z);assert len(calls)==before
   await z.locator('#reveal-recommendation').click();await expect(z.locator('#suggestions-status')).to_contain_text('Suggestions loaded')
   if not await z.locator('.document-chat-assistant').count():
    await z.locator('.document-chat-conversations > summary').click();await z.locator('#document-chat-threads').select_option(index=1)
    await expect(z.locator('.document-chat-assistant').last).to_be_attached()
   readable=await readability(z);assert await z.evaluate('()=>document.documentElement.scrollWidth<=innerWidth+1 && document.querySelector(".page").scrollWidth<=document.querySelector(".page").clientWidth+1')
   await z.locator('#document-chat-question').fill('Zoom composer access test')
   await z.locator('#document-chat-send').focus()
   await z.locator('#document-chat-send').scroll_into_view_if_needed()
   reserved=await z.evaluate("() => {const main=document.querySelector('.page').getBoundingClientRect();const launcher=document.querySelector('#review-ask-link').getBoundingClientRect();const send=document.querySelector('#document-chat-send').getBoundingClientRect();const panel=document.querySelector('#document-chat-panel').getBoundingClientRect();return {main_bottom:main.bottom,launcher_top:launcher.top,send_bottom:send.bottom,panel_bottom:panel.bottom};}")
   assert reserved['panel_bottom']+8<=reserved['launcher_top'] and reserved['send_bottom']<=reserved['panel_bottom']+1,reserved
   await z.locator('#document-chat-question').fill('')
   await z.screenshot(path=str(args.evidence_dir/f'{role}-200percent-recorded-conversation-double.png'),style='.header-tools, #assignment-owner { visibility: hidden !important; }')
   checks.append({'role':role,'group':'200_percent_zoom_reflow','passed':True,'css_viewport':[683,450],'device_scale_factor':2,'physical_equivalent':[1366,900],'readability':readable,'popup_anchor':reserved})
   await z.locator('form[action="/logout"] button:visible').click();await expect(z.get_by_role('button',name='Sign in',exact=True)).to_be_visible();await zoom.close()
  await browser.close()
 assert not errors and db.get_latest_assessment(DOCUMENT) is None and db.get_latest_decision(DOCUMENT) is None
 report={'generation_backend':'EXPLICIT LOCAL GENERATION DOUBLE ONLY','actual_model_requests':0,'aws_requests':0,'recommendation_submissions':0,'checks':checks,'page_errors':errors,'double_generation_calls':len(calls),'temporary_database_removed_on_exit':True,'contexts_signed_out_and_closed':True}
 (args.evidence_dir/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n')
 for path in args.evidence_dir.iterdir():
  if path.is_file():assert password.encode() not in path.read_bytes()
 for path in args.evidence_dir.glob('*.png'):
  ocr=subprocess.run(['tesseract',str(path),'stdout'],capture_output=True,check=True);assert password.encode() not in ocr.stdout
 (args.evidence_dir/'fixture-credential-scan.json').write_text(json.dumps({'temporary_fixture_password_absent_in_bytes_and_ocr':True,'screenshots_ocr_checked':len(list(args.evidence_dir.glob('*.png'))),'private_database_or_browser_state_copied':False},indent=2)+'\n')
 print(f'Conversational UI passed {len(checks)} groups, both roles, recorded conversations/bullets/200% reflow/global launcher. Real local HTTP with explicit doubles; zero actual model/AWS calls.')

async def run(args):
 with tempfile.TemporaryDirectory(prefix='declassify-conversation-ui-double-') as tmp:
  sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);origin,password,calls,started,release=fixture(Path(tmp),sock)
  server=uvicorn.Server(uvicorn.Config(main.app,log_level='error',access_log=False,lifespan='off'));thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
  try:
   for _ in range(100):
    if server.started:break
    await asyncio.sleep(.05)
   assert server.started;await exercise(origin,password,calls,started,release,args)
  finally:release.set();server.should_exit=True;thread.join(timeout=10);sock.close();assert not thread.is_alive()
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--evidence-dir',type=Path,required=True);parser.add_argument('--chromium',type=Path,required=True)
 asyncio.run(run(parser.parse_args()))
