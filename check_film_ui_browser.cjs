const fs = require('fs');
const assert = require('assert');
const path = require('path');
const {chromium} = require('./.film-ui/testing/node_modules/playwright');
const input=JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 let previous;
 async function api(route,body={}) {return page.evaluate(async({route,body})=>{
   const s=await(await fetch('/api/state')).json();const r=await fetch('/api/'+route,{method:'POST',headers:{'Content-Type':'application/json','X-Film-Token':document.querySelector('meta[name=film-token]').content},body:JSON.stringify({revision:s.revision,...body})});
   const v=await r.json();if(!r.ok)throw Error(v.error);return v;
 },{route,body});}
 async function idle(){await page.waitForFunction(async()=>{const t=await(await fetch('/api/task')).json();return t&&!['running','stopping'].includes(t.status);},{},{timeout:30000});await page.waitForTimeout(1800);const s=await page.evaluate(async()=>await(await fetch('/api/state')).json());assert.equal(s.task.status,'succeeded',s.task.log);return s;}
 try {
   await page.goto(input.url);await page.waitForSelector('#config-fields input');
   previous=await page.evaluate(async()=>(await(await fetch('/api/state')).json()).config_path);
   await api('open',{path:input.config});await page.reload();await page.waitForSelector('#config-fields input');
   await page.locator('[data-tab=ocr]').click();
   if(input.confirmed_lane){
     await page.locator('#lanes').selectOption('lane_001');
     await page.waitForFunction(()=>[...document.querySelectorAll('#lane-images img')].some(i=>i.complete&&i.naturalWidth>0));
     await page.locator('#confirm-chinese').check();await page.locator('#confirm-lane').click();
     await page.waitForFunction(()=>document.querySelector('#lane-confirmed').textContent==='Đã xác nhận hàng Trung');
     assert.equal(await page.locator('#confirm-chinese').isChecked(),false);
     await page.locator('[data-action=reanalyze-ocr]').click();const state=await idle();
     assert.equal(state.job_exists,false);assert.equal(state.style.length,3);
     await page.setViewportSize({width:390,height:844});await page.screenshot({path:'.film-ui/ui-lane-mobile.png',fullPage:true});
     assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
     await page.setViewportSize({width:1440,height:1000});await page.screenshot({path:'.film-ui/ui-lane-desktop.png',fullPage:true});
   }
   await page.locator('input[name=ocr_001][value=subtitle]').check();
   await page.locator('input[name=ocr_002][value=subtitle]').check();
   await page.locator(`input[name=ocr_003][value=${input.confirmed_lane?'other-subtitle':'screen-text'}]`).check();
   await page.locator('#save-decisions').click();let s=await idle();assert.equal(s.lines.length,2);
   assert.equal(s.mode,'job');assert.deepEqual(s.lines.map(x=>x.id),['line_001','line_002']);
   await page.locator('[data-tab=dialogue]').click();await page.locator('[data-action=export]').click();s=await idle();
   const req=JSON.parse(fs.readFileSync(path.join(input.job,'request.json'),'utf8'));
   const translation={type:'filmdub-translations-v1',request_id:req.request_id,video:req.video,translations:req.lines.map(x=>({id:x.id,sourceText:x.sourceText,spoken_vi:'Xin chào.',subtitle_vi:'Xin chào.',direction:'',confidence:'high',needs_review:false}))};
   await page.locator('#translation-file').setInputFiles({name:'translations.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(translation))});
   await page.locator('#import-translation').click();s=await idle();assert.equal(s.lines[0].spoken_vi,'Xin chào.');
   await page.locator('[aria-label="Sửa line_002"]').click();
   await page.locator('#edit-form [name=caption_kind]').selectOption('other-subtitle');
   assert.equal(await page.locator('#edit-form [name=dub]').isChecked(),false);
   await page.locator('#edit-form [name=reason]').fill('Reviewed other subtitle row');
   await page.locator('#edit-form button[type=submit]').click();await page.locator('#edit-confirm').check();await page.locator('#apply-edit').click();
   await page.waitForFunction(async()=>{const s=await(await fetch('/api/state')).json();return s.lines.find(r=>r.id==='line_002')?.kind==='other-subtitle';});
   await page.waitForTimeout(400);
   await page.locator('[aria-label="Sửa line_002"]').click();await page.locator('#edit-form [name=caption_kind]').selectOption('speech');
   await page.locator('#edit-form [name=dub]').check();await page.locator('#edit-form [name=reason]').fill('Restore synthetic speech fixture');
   await page.locator('#edit-form button[type=submit]').click();await page.locator('#edit-confirm').check();await page.locator('#apply-edit').click();
   await page.waitForFunction(async()=>{const s=await(await fetch('/api/state')).json();return s.lines.find(r=>r.id==='line_002')?.dub===true;});await page.waitForTimeout(400);
   await page.locator('input[aria-label="Chọn line_001"]').check();await page.locator('input[aria-label="Chọn line_002"]').check();await page.locator('#merge').click();
   await page.locator('#edit-form [name=original]').fill('你好世界');await page.locator('#edit-form [name=reason]').fill('Synthetic source reviewed');await page.locator('#edit-form button[type=submit]').click();
   await page.locator('#edit-confirm').check();await page.locator('#apply-edit').click();await page.waitForTimeout(600);
   s=await page.evaluate(async()=>await(await fetch('/api/state')).json());assert.equal(s.lines.length,1);assert.equal(s.lines[0].id,'line_001');assert.equal(s.lines[0].end,2);
   assert(fs.readdirSync(input.job).some(x=>x.startsWith('ocr-repair-backup-')));
   await page.locator('.line-id').first().click();await page.waitForFunction(()=>document.querySelector('#source-video').readyState>=2);
   const media=await page.locator('#source-video').evaluate(async v=>{v.muted=true;await v.play();await new Promise(r=>setTimeout(r,250));v.pause();return {width:v.videoWidth,time:v.currentTime,error:!!v.error};});assert(media.width===320&&!media.error&&media.time>0);
   await page.screenshot({path:'.film-ui/ui-fixture-edit-desktop.png'});
   await page.setViewportSize({width:390,height:844});await page.screenshot({path:'.film-ui/ui-fixture-mobile.png',fullPage:true});
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   const oldTask=await page.evaluate(async()=>(await(await fetch('/api/task')).json())?.id);
   await page.locator('[data-tab=render]').click();await page.locator('[data-action=render]').click();
   await page.waitForFunction(async old=>{const t=await(await fetch('/api/task')).json();return t?.id!==old&&t?.name==='render'&&t.status==='failed';},oldTask,{timeout:20000});
   await page.waitForFunction(()=>document.querySelector('#log').textContent.includes('ERROR'),{},{timeout:10000});
   assert.deepEqual(errors,[]);console.log('Browser acceptance: OCR decisions/import, translation export/import, merge, video playback, responsive layout and render error passed.');
 } finally {if(previous){await api('open',{path:previous}).catch(()=>{});}await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
