const fs=require('fs'), path=require('path'), assert=require('assert');
const {execFileSync}=require('child_process');
const {chromium}=require('./.film-ui/testing/node_modules/playwright');
const info=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:960}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 const state=()=>page.evaluate(async()=>await(await fetch('/api/state')).json());
 async function idle(){await page.waitForFunction(async()=>{const t=await(await fetch('/api/task')).json();return t&&!['running','stopping'].includes(t.status);},null,{timeout:60000});await page.waitForTimeout(1900);const s=await state();assert.equal(s.task.status,'succeeded',s.task.log);return s;}
 async function refresh(){await page.locator('#refresh').click();await page.waitForTimeout(400);}
 try{
  await page.goto(info.url);await page.waitForSelector('#config-fields input');
  await page.locator('[data-tab=ocr]').click();await page.waitForSelector('#ai-uploads a');
  const s=await state();assert.equal(s.style.length,3);assert.equal(s.ai_exports.length,1);
  assert.equal(await page.locator('#ai-scope').inputValue(),'warnings');
  const upload=s.ai_exports[0].uploads[0];assert(upload);
  const archive=await page.request.get(new URL(upload.url,info.url).href);assert.equal(archive.status(),200);
  assert.equal((await archive.body()).subarray(0,2).toString(),'PK');
  await page.screenshot({path:path.join(info.screenshots,'ai-review-uploads-desktop.png'),fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:path.join(info.screenshots,'ai-review-uploads-mobile.png'),fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.setViewportSize({width:1440,height:960});
  const imageURL=s.ai_exports[0].batches[0].images[0];
  assert(await page.evaluate(async url=>{const image=new Image();image.src=url;await image.decode();return image.naturalWidth>=900;},imageURL));
  const req=JSON.parse(fs.readFileSync(path.join(info.review,'batch_001/request.json'),'utf8'));
  const group=ids=>({ids,source_texts:Object.fromEntries(ids.map(id=>[id,req.items.find(r=>r.id===id).source_text])),
   classification:'subtitle',text:req.items.find(r=>r.id===ids[0]).source_text,first_frame:Math.min(...req.items.filter(r=>ids.includes(r.id)).map(r=>r.first_frame)),
   last_frame:Math.max(...req.items.filter(r=>ids.includes(r.id)).map(r=>r.last_frame)),continuous:true,confidence:'high',
   evidence_ids:req.evidence.filter(e=>e.ocr_ids.some(id=>ids.includes(id))).map(e=>e.id),reason:'Synthetic image fixture'});
  const response={type:'filmdub-ai-review-response-v1',request_id:req.request_id,batch_id:req.batch_id,
   groups:[group(['ocr_001','ocr_002']),{...group(['ocr_003']),classification:'uncertain',confidence:'low'}]};
  const bundle={type:'filmdub-ai-review-bundle-response-v1',bundle_id:upload.bundle_id,responses:[response]};
  await page.locator('#ai-response').setInputFiles({name:'response.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(bundle))});
  await page.locator('#ai-import').click();await page.waitForFunction(()=>!document.querySelector('#ai-publish').disabled);
  await page.locator('#ai-new-job').fill('ocr_ai');await page.locator('#ai-publish').click();await idle();
  await page.locator('#ai-open').click();await page.waitForFunction(()=>document.querySelector('#row-mode').textContent.includes('JOB'));
  let st=await state();assert.equal(st.lines.length,2);assert.deepEqual(st.ai_review.pending,['line_002']);
  await page.locator('[data-action=export]').click();await idle();
  const job=path.join(info.root,'jobs/ocr_ai');
  const tr=JSON.parse(fs.readFileSync(path.join(job,'translation-request.json'),'utf8'));
  const trans={type:'filmdub-translations-v1',request_id:tr.request_id,video:tr.video,translations:tr.lines.map(r=>({id:r.id,sourceText:r.sourceText,spoken_vi:'Xin chao.',subtitle_vi:'Xin chao.',direction:'',confidence:'high',needs_review:false}))};
  await page.locator('#translation-file').setInputFiles({name:'translations.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(trans))});
  await page.locator('#import-translation').click();await idle();
  // Supply synthetic waveform fixtures, never run a speech model in browser tests.
  execFileSync(info.python,['-B','-c',`import filmdub as f, shutil; from pathlib import Path; root,data=f.load_job('ocr_ai'); catalog={}
for row in f.spoken_rows(data):
 c=data['cast'][row['speaker']]; spec=f.synthesis_spec(row,c['engine'],c['voice'],1); key=row['id']+'-'+f.digest(spec)[:20]; p=root/'takes'/(key+'.wav'); p.parent.mkdir(exist_ok=True); shutil.copy2(f.JOBS/'source/sample.wav',p); catalog[key]={'line_id':row['id'],'path':str(p.relative_to(root)),'spec':spec,'sha256':f.file_hash(p),'duration':.4}; row['chosen_take']=key
shutil.copy2(f.JOBS/'source/original.wav',root/'background.wav'); data['background']={'path':'background.wav'}; f.atomic_json(root/'takes.json',catalog); f.atomic_json(root/'dialogue.json',data)`],{cwd:info.root});
  await refresh();await page.locator('.line-id').first().click();
  await page.waitForFunction(()=>document.querySelector('#source-video').readyState>=2);
  assert(await page.locator('#source-video').evaluate(v=>v.videoWidth===320&&!v.error));
  await page.locator('#line-audio').evaluate(a=>a.load());await page.waitForFunction(()=>document.querySelector('#line-audio').readyState>=2);
  await page.locator('#line-rows tr').nth(1).locator('button.icon').click();
  await page.locator('#edit-form [name=caption_kind]').selectOption('screen-text');
  await page.locator('#edit-form [name=spoken_vi]').fill('');await page.locator('#edit-form [name=subtitle_vi]').fill('Dia danh');
  await page.locator('#apply-edit').click();await page.waitForFunction(()=>!document.querySelector('#edit-dialog').open);await page.waitForTimeout(400);
  await page.locator('[data-tab=audio]').click();await page.locator('[data-action=review-background]').click();await idle();
  await page.locator('[data-tab=render]').click();
  await page.locator('#ai-pending button').nth(1).click();await page.waitForFunction(()=>document.querySelector('#ai-pending').children.length===0);
  await page.locator('#ai-approve').click();await page.waitForFunction(()=>document.querySelector('#ai-final-status').textContent.includes('Đã duyệt'));
  await page.locator('#ai-final > details > summary').click();
  await page.screenshot({path:path.join(info.screenshots,'ai-review-desktop.png'),fullPage:true});
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(info.screenshots,'ai-review-mobile.png'),fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.setViewportSize({width:1440,height:960});await page.locator('[data-action=render]').click();st=await idle();
  assert(st.preview_video);const pkg=JSON.parse(fs.readFileSync(path.join(job,'capcut-input.review_v1.json'),'utf8'));
  assert.equal(pkg.subtitles.length,2);assert(pkg.subtitles.some(r=>r.text==='Dia danh'));
  await page.locator('#render-video').evaluate(v=>v.load());await page.waitForFunction(()=>document.querySelector('#render-video').readyState>=2);
  await page.locator('#ai-groups details').first().locator('summary').click();
  await page.locator('#ai-groups details').first().locator('button').last().click();await page.waitForTimeout(800);
  st=await state();assert.equal(st.lines.length,3);assert.equal(st.ai_review.approved,false);assert.equal(st.ai_review.pending.length,2);
  assert.deepEqual(errors,[]);
  console.log('PASS: real evidence PNG, offline review import, new job, translation, edit, audio/video, final gate, render/package, restore, desktop/mobile.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
