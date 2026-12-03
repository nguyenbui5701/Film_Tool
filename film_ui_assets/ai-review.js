'use strict';
function aiExport(){return (state.ai_exports||[]).find(x=>x.name===$('#ai-exports').value);}
function aiDownloads(){
 const entry=aiExport(), root=$('#ai-batches');root.replaceChildren();
 link('#ai-prompt',entry?.prompt);link('#ai-zip',entry?.zip);
 const uploads=$('#ai-uploads');uploads.replaceChildren();
 if(entry?.selection){const s=entry.selection;uploads.append(el('span',{},`${s.selected_ids}/${s.total_ids} OCR gửi AI · ${s.inherited_ids||0} giữ theo pipeline`));}
 for(const u of entry?.uploads||[]){const received=entry.batches.filter(b=>u.batch_ids.includes(b.id)&&b.received).length;
  uploads.append(el('a',{href:u.url,download:u.file},`${u.file} (${(u.bytes/1048576).toFixed(1)} MiB) · ${received}/${u.batch_ids.length} batch đã nhập`));}
 $('#ai-open').hidden=!entry?.published_config;
 $('#ai-publish').disabled=!entry||entry.batches.some(b=>!b.received)||!!entry.published_config;
 $('#ai-import').disabled=!entry||!!entry.published_config;
 for(const b of entry?.batches||[]){
  const row=el('div',{class:'toolbar'});row.append(el('strong',{},b.id+(b.received?' · Đã nhập':'')));
  row.append(el('a',{href:b.request,download:b.id+'.request.json'},'Request JSON'));
  b.images.forEach((url,i)=>row.append(el('a',{href:url,download:`${b.id}.evidence-${i+1}.png`},`Ảnh ${i+1}`)));
  root.append(row);
 }
}
function aiGroups(){
 const root=$('#ai-groups'), q=$('#ai-group-search').value.toLowerCase();root.replaceChildren();
 const groups=(state.ai_review?.groups||[]).filter(g=>JSON.stringify(g).toLowerCase().includes(q));
 for(const g of groups){
  const block=el('details',{class:'report'}), p=g.proposal;
  const pending=g.after_ids.some(id=>state.ai_review.pending.includes(id));
  block.append(el('summary',{},`${p.ids.join(' / ')} → ${g.after_ids.join(' / ')} · AI: ${p.classification} · ${pending?'Cần duyệt':g.auto_applied?'Đã áp dụng AI':'Đã kiểm tra'}${g.restored?' · Đã khôi phục':''}`));
  block.append(el('p',{},'Gốc: '+g.before_rows.map(r=>`${r.original} [${r.start.toFixed(3)}–${r.end.toFixed(3)}s]`).join(' | ')),
   el('p',{},'Đề xuất: '+p.text),el('p',{class:'muted'},p.reason));
  for(const id of g.after_ids){const b=el('button',{},id);b.onclick=()=>{const r=state.lines.find(x=>x.id===id);if(r){tab('dialogue');showLine(r);}};block.append(b);}
  const restore=el('button',{},'Khôi phục OCR gốc');restore.append(icon('undo-2'));
  restore.disabled=!!g.restored||!g.before_rows.length||busy();
  restore.onclick=handle(async()=>{if(!confirm('Khôi phục nhóm OCR gốc? Các câu này sẽ cần dịch/sinh giọng và duyệt lại.'))return;
   await api('ai-review-restore',{group_id:g.id,confirmed:true});await refresh();});block.append(restore);root.append(block);
 }
 icons();
}
window.renderAIReview=function(){
 const menu=$('#ai-exports'), old=menu.value;menu.replaceChildren();
 for(const x of state.ai_exports||[])menu.append(el('option',{value:x.name},x.name));
 if((state.ai_exports||[]).some(x=>x.name===old))menu.value=old;
 $('#ai-new-job').value=(state.config?.ocr_job||'film_ocr')+'_ai';aiDownloads();
 const review=state.ai_review;$('#ai-final').hidden=!review;
 $('#ai-final-status').textContent=review?(review.approved?'Đã duyệt bản hiện tại.':`${review.pending.length} câu cần duyệt · ${review.message}`):'';
 const root=$('#ai-pending');root.replaceChildren();
 for(const id of review?.pending||[]){const line=state.lines.find(r=>r.id===id);if(!line)continue;
  const row=el('div',{class:'issue-row'}), open=el('button',{},id), resolve=el('button',{},'Đã kiểm tra câu');
  open.onclick=()=>{tab('dialogue');showLine(line);};
  resolve.onclick=handle(async()=>{if(!confirm(`Đã đối chiếu hình/âm thanh, chữ, phân loại và WAV hiện tại của ${id}?`))return;
   await api('ai-review-resolve',{ids:[id],confirmed:true});await refresh();});
  row.append(open,el('p',{},line.original+' · '+(line.ai_review?.reason||'')),resolve);root.append(row);
 }
 $('#ai-approve').disabled=!review||review.pending.length>0||busy();aiGroups();
};
$('#ai-exports').onchange=aiDownloads;
$('#ai-group-search').oninput=aiGroups;
$('#ai-import').onclick=handle(async()=>{
 if(dirty)throw Error('Lưu cấu hình hoặc tải lại trước khi nhập review.');
 const entry=aiExport(),files=[...$('#ai-response').files];if(!entry||!files.length)throw Error('Chọn bộ review và JSON trả về.');
 for(const file of files){if(file.size>16*1024*1024)throw Error('File vượt 16 MiB.');
  await api('ai-review-import',{request_dir:entry.name,response:JSON.parse(await file.text())});await refresh();}
 notice('Đã kiểm tra và nhập review AI.');
});
$('#ai-publish').onclick=handle(()=>action('ai-review-publish',{request_dir:aiExport()?.name,new_job:$('#ai-new-job').value.trim()}));
$('#ai-open').onclick=handle(async()=>{const path=aiExport()?.published_config;if(!path)return;
 if(dirty&&!confirm('Bỏ thay đổi chưa lưu và mở job AI?'))return;await api('open',{path});await refresh();tab('dialogue');});
$('#ai-approve').onclick=handle(async()=>{if(!confirm('Đã đối chiếu quyết định giữ/loại/gộp của AI, lời Việt, timing và nghe WAV cùng nền? Xác nhận bản hiện tại để render.'))return;
 await api('ai-review-approve',{confirmed:true});await refresh();notice('Đã duyệt bản hiện tại; có thể render.');});
