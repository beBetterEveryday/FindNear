"use strict";
const data=JSON.parse(document.querySelector('#data').textContent);
const trip=data.kind==='trip', $=s=>document.querySelector(s);
const panel=$('#panel'), zoom=$('#zoom'), key='findnear.v1.'+data.kind+'.'+data.case;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const compact=v=>String(v??'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
const banned=v=>(data.providers||[]).some(s=>compact(v).includes(compact(s)))||(data.domains||[]).some(s=>String(v).toLowerCase().includes(s));
function validLink(raw){
  try{const u=new URL(raw);return u.protocol==='https:'&&!u.username&&!u.password&&!banned(u.hostname)}catch{return false}
}
const external=(link,caption,cls='btn outline')=>validLink(link)?'<a rel="noopener noreferrer" target="_blank" class="'+cls+'" href="'+esc(link)+'">'+esc(caption)+' ↗</a>':'';
const yuan=v=>v==null?'待询价':'¥'+Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2});
const join=(values,sep=' · ')=>values.filter(x=>x!==''&&x!=null).join(sep);
const shanghaiNow=()=>new Date(Date.now()+28800000).toISOString().slice(0,19);
const time=()=>shanghaiNow().slice(0,16);
const money=x=>x.price==null?null:x.price+(x.extra||0);
const folded=s=>['已出','他人已订','暂缓','不考虑','不去'].includes(s);
const planned=x=>trip?x.day>0&&!folded(x.status):['计划看房','已约'].includes(x.status);
const displayState=x=>!trip&&planned(x)&&x.at&&x.at<(x.at.length===10?time().slice(0,10):time())?'待回访':x.status;
const states=trip?['想去','已预约','已去','不去']:['待核','已联系','未回复','已确认','计划看房','已约','已看','需复核','已出','他人已订','暂缓','不考虑'];
const tabs=trip?['行程','想去','已去','搁置']:['房源','安排','对比','归档'];
const defaults=()=>({edits:{},added:[],months:12,start:'',chosen:data.selected?'deal':''});
let state=defaults(), previous, tab=0, sort='default', filter='', query='', toastTimer, photos=[], index=0;
let storage=true, problem='';
function validate(v){
  const fail=()=>{throw Error('文件不完整或含有无效字段，未替换本地记录。')};
  if(!v||!Array.isArray(v.added)||!v.edits||typeof v.edits!=='object'||Array.isArray(v.edits)||![3,6,12,24].includes(v.months))fail();
  if(typeof v.start!=='string'||(v.start&&(!/^(20\d{2})-\d\d-\d\d$/.test(v.start)||!Number.isFinite(Date.parse(v.start)))))fail();
  const ids=new Set(data.items.map(x=>String(x.id)));
  if(data.selected)ids.add('deal');
  for(const x of v.added){
    if(!x||!/^m\d+$/.test(x.id)||ids.has(x.id)||typeof x.name!=='string'||!x.name.trim()||banned(x.name+' '+(x.source||''))||(x.url&&!validLink(x.url)))fail();
    ids.add(x.id);
  }
  if(typeof v.chosen!=='string'||(v.chosen&&(!ids.has(v.chosen)||trip)))fail();
  for(const [id,x] of [...Object.entries(v.edits),...v.added.map(x=>[x.id,x])]){
    if(!ids.has(id)||!x||typeof x!=='object')fail();
    for(const [k,a] of Object.entries(x)){
      if(!['id','name','url','source','price','extra','fee','actual','bed','bath','kitchen','level','pros','cons','note','at','status','compare','day','hour','meeting','origin','duration'].includes(k))fail();
      if(a!=null&&!['string','boolean','number'].includes(typeof a))fail();
      if(k==='id'&&a!==id)fail();
      if(['price','extra','fee','actual','duration','day'].includes(k)&&a!=null&&(!Number.isFinite(a)||a<0||a>10000000))fail();
      if(k==='day'&&(!Number.isInteger(a)||a>3))fail();
      if(k==='compare'&&typeof a!=='boolean')fail();
      if(k==='status'&&!states.includes(a))fail();
      if(k==='hour'&&!/^([01]\d|2[0-3]):[0-5]\d$/.test(a))fail();
      if(k==='at'&&(typeof a!=='string'||(a&&!/^\d{4}-\d\d-\d\d(T\d\d:\d\d)?$/.test(a))))fail();
      if(k==='url'&&a&&!validLink(a))fail();
      if(['name','source'].includes(k)&&banned(a))fail();
    }
  }
  for(const item of [...data.items,...v.added]){
    const x={...item,...v.edits[item.id]};
    if(!x.name||typeof x.name!=='string'||(trip&&(!x.day||!x.duration||typeof x.hour!=='string')))fail();
    if(!trip&&planned(x)&&!x.at)fail();
  }
  return v;
}
try{
  const saved=localStorage.getItem(key);
  if(saved){
    const parsed=JSON.parse(saved);
    const active=new Set([...data.items,...parsed.added].map(x=>String(x.id)));
    if(data.selected)active.add('deal');
    // A newly blocked listing or a merged duplicate must not hide other saved visits.
    for(const id of Object.keys(parsed.edits))if(!active.has(id))delete parsed.edits[id];
    if(parsed.chosen&&!active.has(parsed.chosen))parsed.chosen=defaults().chosen;
    state=validate(parsed);
  }
}
catch{storage=false;problem='浏览器存储不可用或旧记录损坏。请在离开前导出备份。'}
function message(text,undo=false){
  const n=$('#notice');clearTimeout(toastTimer);n.hidden=false;
  n.innerHTML=esc(text)+(undo?'<button data-act="undo">撤销</button>':'');
  toastTimer=setTimeout(()=>{n.hidden=true},6500);
}
function persist(){
  try{if(storage)localStorage.setItem(key,JSON.stringify(state))}
  catch{storage=false;problem='本次修改只在当前页面生效，请导出备份。'}
  $('#persist').textContent=storage?'已保存在此浏览器':'请导出备份';
}
function commit(fn,text){
  const backup=JSON.stringify(state);
  try{fn();validate(state)}catch(err){state=JSON.parse(backup);throw err}
  previous=backup;
  if(panel.open)panel.close();
  persist();draw();message(storage?text:'仅本页生效，请导出备份',true);
}
function patch(id,change){state.edits[id]={...state.edits[id],...change}}
function all(){
  const base=state.added.concat(data.items);
  if(data.selected)base.push({...data.selected,id:'deal',source:'中介带看',status:'已选定',compare:true});
  return base.map((original,n)=>{
    const id=String(original.id),edit=state.edits[id]||{};
    const x={...original,...edit,id,order:n};
    if(original.origin&&edit.origin&&original.origin>edit.origin){
      x.at=original.at;x.status=original.status;
    }
    if(original.status==='已出'||original.status==='他人已订')x.status=original.status;
    else if(state.chosen===id){x.status='已选定';x.compare=true}
    else if(x.status==='已选定')x.status='已看';
    if(folded(x.status))x.compare=false;
    return x;
  });
}
const find=id=>all().find(x=>x.id===id);
const btn=(act,id,caption,cls='')=>'<button class="'+cls+'" data-act="'+act+'" data-id="'+esc(id)+'">'+esc(caption)+'</button>';
const options=(values,current)=>values.map(([v,label])=>'<option value="'+esc(v)+'"'+(v===current?' selected':'')+'>'+esc(label)+'</option>').join('');
const toggle=x=>btn('compare',x.id,x.compare?'✓ 对比':'＋ 对比',x.compare?'active':'');
function clockText(v){return v?v.replace('T',' '):'时间待定'}
function travel(x){return x.actual!=null?'实测 '+x.actual+' 分钟':(x.travel||'通勤待核').replace('电动车约 ','骑行约 ')}
function feeLabel(x){return x.fee!=null?yuan(x.fee):(x.feeInfo||'未核实')}
function facts(x){return join([x.kind, x.floor?(/^\d+$/.test(x.floor)?x.floor+' 楼':x.floor):'楼层待核',x.area?'标 '+x.area+'㎡':''])}
function cost(x){
  return money(x)==null?'待询价':yuan(money(x))+(x.extra?' 含固定费':'')
}
function src(x){return x.links?.[0]?.label||x.source||'补录'}
function links(x){return x.links|| (x.url?[{url:x.url,label:x.source||'原帖'}]:[])}
function openPost(x){const link=links(x)[0];return link?external(link.url,'看原帖','btn outline'):''}
function setTab(n){tab=Number(n);filter=query='';sort='default';draw();window.scrollTo(0,0)}
function headline(items){
  const selected=items.find(x=>x.status==='已选定');
  const note=trip?'三日行程 · 可调整顺序和时间':selected?'已选定 · 以下保留本次找房记录':
    data.hint||'按匹配度排序 · 先核实房间，再约看';
  $('#hero').innerHTML='<h1>'+esc(data.title)+'</h1><p>'+note+' · '+esc(data.date)+'</p>';
  $('#result').innerHTML=trip?'<label class="inline">第一天 <input type="date" id="start" min="2000-01-01" max="2099-12-31" value="'+esc(state.start)+'"></label>':
    selected?'<button class="chosen" data-act="detail" data-id="'+esc(selected.id)+'"><span><b>✓ '+esc(selected.name)+'</b><span>'+esc(join([cost(selected)+' / 月',selected.fee!=null?'中介费 '+yuan(selected.fee):'中介费待核']))+'</span></span>›</button>':'';
  const counts=trip?[items.filter(planned).length,items.filter(x=>!folded(x.status)&&x.status!=='已去').length,items.filter(x=>x.status==='已去').length]:
    [items.filter(inList).length,items.filter(planned).length,items.filter(x=>x.compare).length];
  counts.push(items.filter(x=>folded(x.status)).length);
  $('#tabs').innerHTML=tabs.map((t,i)=>'<button data-act="tab" data-id="'+i+'" '+(tab===i?'aria-current="page"':'')+'>'+t+' <small>'+counts[i]+'</small></button>').join('');
}
function inList(x){return x.id!==state.chosen&&!folded(x.status)}
function toolbar(){
  const filters=trip?[]:tab===3?[['','全部归档'],['已出','已出'],['他人已订','他人已订'],['暂缓','暂缓'],['不考虑','不考虑']]:
    [['','所有状态'],['photo','有实图'],['pending','待联系'],['replied','已联系'],['date','约看中'],['已看','已看'],['需复核','需复核']];
  $('#tools').innerHTML=trip?'<span class="muted">示例行程，时间可调整。'+(state.start?'日期已按出发日展开。':'选日期后可查看周一闭馆提醒。')+'</span>':
    tab===1?'<span>按上海时间排列</span><small>过时的安排保留到待回访</small>':
    tab===2?'<label class="inline">月均试算 <select id="months">'+options([3,6,12,24].map(n=>[n,'住 '+n+' 个月']),state.months)+'</select></label><span class="muted">月租 ＋ 固定费 ＋ 中介费 ÷ 月数，不含押金及水电。</span>':
    '<input id="q" type="search" aria-label="搜索房源" placeholder="搜小区、渠道、编号" value="'+esc(query)+'"><select aria-label="筛选" id="filter">'+options(filters,filter)+'</select><select aria-label="排序" id="sort">'+options([['default','推荐顺序'],['price','月费最低'],['minutes','通勤最短'],['photo','有图优先']],sort)+'</select><span class="muted" id="count"></span>';
}
function draw(){
  const items=all();headline(items);toolbar();drawContent(items);
  $('#foot').innerHTML='<p>'+esc(data.summary)+'</p>'+(trip?'':'<p>面积采用原帖标注，可能包含公共区域。通勤按估算或实测标识，路线基于 <a href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">OpenStreetMap 贡献者</a>。仅保留已核录的部分图片，未收录时请打开原帖。</p>')+
    '<p>修改保存在当前浏览器。换设备请用「备份与恢复」。本页不自动发消息或预约。</p>';
}
function visible(items){
  const rows=items.filter(x=>tab===3?folded(x.status):inList(x)).filter(x=>{
    if(query&&!compact([x.id,x.name,x.source,src(x),x.note,x.title,...(x.tags||[])].join(' ')).includes(compact(query)))return false;
    if(filter==='photo')return x.photos?.length;
    if(filter==='pending')return ['待核','需复核'].includes(x.status);
    if(filter==='replied')return ['未回复','已联系','已确认'].includes(x.status);
    if(filter==='date')return planned(x);
    return !filter||filter===x.status;
  });
  function score(x){
    if(sort==='price')return money(x)??Infinity;
    if(sort==='minutes')return x.actual??x.minutes??Infinity;
    if(sort==='photo')return x.photos?.length?0:1;
    return x.order;
  }
  return rows.sort((a,b)=>score(a)-score(b));
}
function cover(x,n){
  if(!x.photos?.length)return '<span class="rank">'+String(n+1).padStart(2,'0')+'</span>';
  const img='<img loading="lazy" src="'+x.photos[0]+'" alt="'+esc(x.name)+'房源图"><span class="qty">'+x.photos.length+' 张</span>';
  return '<button class="cover" aria-label="查看'+esc(x.name)+'图文" data-act="detail" data-id="'+x.id+'">'+img+'<span class="num">'+String(n+1).padStart(2,'0')+'</span></button>';
}
function tag(text,cls=''){return '<span class="pill '+cls+'">'+esc(text)+'</span>'}
function nextAction(x){
  if(folded(x.status))return ['他人已订','已出'].includes(x.status)&&data.items.some(i=>String(i.id)===x.id&&i.status===x.status)?'':btn('restore',x.id,'恢复到清单','outline');
  if(x.status==='已看')return btn('view',x.id,'修改实看','solid');
  if(planned(x))return btn('view',x.id,'记实看','solid');
  return btn('book',x.id,'约看','solid');
}
function actions(x){
  if(folded(x.status))return nextAction(x)+btn('detail',x.id,'查看记录');
  const list=[['','更多'],['detail','详情与询问'],['edit','记沟通 / 改价']];
  if(planned(x))list.push(['book','改约时间'],['cancel','取消安排']);
  else if(x.status!=='已看')list.push(['contact','标为已联系'],['view','记实看']);
  else list.push(['book','再约一次']);
  list.push(['pass','不考虑']);
  return nextAction(x)+openPost(x)+'<span class="optional">'+(planned(x)?btn('book',x.id,'改约'):x.status==='待核'||x.status==='需复核'?btn('contact',x.id,'已联系'):btn('edit',x.id,'备注'))+'</span>'+btn('gone',x.id,'已出','danger')+
    toggle(x)+'<select class="right" data-menu="'+x.id+'" aria-label="更多操作">'+options(list,'')+'</select>';
}
function card(x,n){
  const status=displayState(x);
  const labels=[tag(status,['未回复','待回访','已出','需复核'].includes(status)?'warn':'')];
  if(planned(x))labels.push(tag(clockText(x.at),'info'));
  labels.push(...(x.tags||[]).slice(0,3).map(t=>tag(t,/待核|冲突|同图|紧|旧木|无厨房/.test(t)?'warn':'info')));
  const next=status==='待回访'?'计划日期已过，可补记实看结果或取消安排。':planned(x)?x.meeting||'等待看房，碰头地点可在改约中补充。':'';
  const clue=x.note||x.problem?.[0]||next||x.feedback||x.summary||x.warnings?.[0]||x.role;
  return '<article class="card'+(x.photos?.length?'':' compact')+'" data-key="'+x.id+'">'+cover(x,n)+'<div class="body"><div class="between">'+btn('detail',x.id,x.name,'title')+
   '<div class="price">'+yuan(money(x))+(money(x)!=null?'<small>'+(x.extra?'含固定费':'')+' / 月</small>':'')+'</div></div>'+
   '<div class="line"><b>'+esc(travel(x))+'</b><span>'+esc(join([src(x),x.id.startsWith('m')?'':'编号 '+x.id]))+'</span></div><div class="desc">'+esc(facts(x))+'</div><div class="pills">'+labels.join('')+'</div>'+
   (clue?'<p class="desc">'+esc(clue)+'</p>':'')+'</div><div class="actions">'+actions(x)+'</div></article>';
}
function empty(title,subtitle,action=''){return '<div class="empty"><h3>'+title+'</h3><p>'+subtitle+'</p>'+action+'</div>'}
function drawContent(items=all()){
  let html='';
  if(trip)html=itinerary(items);
  else if(tab===1)html=agenda(items);
  else if(tab===2)html=compare(items);
  else{
    const rows=visible(items);
    const pictured=rows.filter(x=>x.photos?.length).length;
    $('#count').textContent=rows.length+' 套'+(pictured?' · '+pictured+' 套有图':'');
    html=rows.map(card).join('')||(filter||query?empty('没有匹配的房源','试试其他关键词或状态。',btn('tab',tab,'清空筛选','outline')):
      tab===3?empty('暂无归档','已出和不考虑的房源会保留在这里。',''):
      empty('从第一套房开始','记下租金、通勤和原帖链接，再安排看房。',btn('new','','＋ 补房源','solid')));
  }
  $('#content').innerHTML=(problem?'<p class="warn">'+esc(problem)+'</p>':'')+html;
}
function agenda(items){
  const list=items.filter(planned).sort((a,b)=>Number(displayState(a)==='待回访')-Number(displayState(b)==='待回访')||a.at.localeCompare(b.at));
  const visited=items.filter(x=>x.status==='已看');
  let html='',day='';
  for(const x of list){
    const d=x.at.slice(0,10);
    const group=d+(displayState(x)==='待回访'?' · 待回访':'');
    if(group!==day){day=group;html+='<h3 class="dategroup">'+esc(day)+' <small>'+(d===time().slice(0,10)?'今天':'')+'</small></h3>'}
    const overlap=list.filter(y=>x.at.length>10&&x.at===y.at).length>1;
    html+='<div class="planrow"><div class="clock">'+esc(x.at.slice(11)||'待定')+'</div><div>'+btn('detail',x.id,x.name,'title')+' '+tag(displayState(x))+
      (overlap?tag('时间重叠','warn'):'')+'<p>'+esc(join([cost(x),x.meeting||'碰头位置待补',x.note]))+'</p></div><div class="actions">'+
      btn('view',x.id,'记实看','solid')+btn('book',x.id,'改约')+btn('cancel',x.id,'取消安排')+'</div></div>';
  }
  if(!html)html=empty('暂时没有看房安排','在房源里点「约看」，记录双方确认的时间和碰头位置。',btn('tab',0,'选房源','outline'));
  if(visited.length)html+='<h3 class="dategroup">已经看过</h3>'+visited.map(card).join('');
  return html;
}
function compare(items){
  const rows=items.filter(x=>x.compare).sort((a,b)=>Number(b.id===state.chosen)-Number(a.id===state.chosen));
  if(!rows.length)return empty('还没选对比对象','房源点「＋ 对比」，保存实看记录也会自动加入。',btn('tab',0,'选房源','solid'));
  const fields=[
    ['进度',x=>x.status],['月租',x=>x.price==null?null:yuan(x.price)],['月固定费',x=>x.extra==null?'未核实':yuan(x.extra)],['中介费',feeLabel],
    ['月均试算',x=>money(x)==null?'待询价':yuan(money(x)+(x.fee||0)/state.months)+(x.fee==null||x.extra==null?' *':'')],
    ['通勤',travel],['楼层',x=>x.level||x.floor],['床与卧室',x=>x.bed],['卫生间',x=>x.bath],['厨房阳台',x=>x.kitchen],
    ['实际优点',x=>x.pros],['介意的点',x=>x.cons],['我的记录',x=>x.note],['原帖租期',x=>x.lease],
    ['看图判断',x=>join([x.visual?.room,x.visual?.bath,x.visual?.kitchen],'\n')]];
  const head=rows.map(x=>'<th>'+(x.photos?.length?'<img class="thumb" src="'+x.photos[0]+'" alt="">':'')+
    btn('detail',x.id,x.name,'title')+'<br>'+btn('edit',x.id,'编辑')+(x.id===state.chosen?tag('已选'):btn('compare',x.id,'移除'))+'</th>').join('');
  const body=fields.map(([name,fn])=>'<tr><td>'+name+'</td>'+rows.map(x=>'<td>'+(name==='月均试算'?'<strong>'+esc(fn(x))+'</strong>':esc(fn(x)??'—')||'—')+'</td>').join('')+'</tr>').join('');
  return '<p class="muted">* 仅合计已知费用。空白表示待核。'+(rows.length>2?'左右滑动查看更多。':'')+'</p>'+
    '<div class="matrix" tabindex="0"><table style="--width:'+(86+rows.length*199)+'px;--cols:'+rows.length+'"><thead><tr><th>对比项</th>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'+
    '<div class="inline">'+btn('tab',0,'＋ 从清单添加','outline')+btn('new','','补录房源','outline')+'</div>';
}
function openPanel(title,body,actions='',form=false){
  const content='<div class="top"><h2 id="dialogTitle">'+esc(title)+'</h2><button class="close" type="button" data-act="close" aria-label="关闭">×</button></div>'+
    '<div class="inside">'+body+'<p class="warn" id="error" role="alert"></p></div>'+(actions?'<div class="bottom">'+actions+'</div>':'');
  panel.innerHTML=form?'<form>'+content+'</form>':content;
  panel.setAttribute('aria-labelledby','dialogTitle');
  if(!panel.open)panel.showModal();
  panel.scrollTop=0;
}
function dl(pairs){
  return '<dl>'+pairs.filter(a=>a[1]!=null&&a[1]!=='').map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>';
}
function detail(x){
  const order=tab===0||tab===3?visible(all()):[];
  const n=order.findIndex(r=>r.id===x.id);
  const paging=n<0?'':'<div class="between pager">'+(n?btn('detail',order[n-1].id,'‹ 上一套'):'<span></span>')+'<small>第 '+(n+1)+' / '+order.length+' 套</small>'+(n<order.length-1?btn('detail',order[n+1].id,'下一套 ›'):'<span></span>')+'</div>';
  photos=x.photos||[];
  const gallery=photos.length?'<div class="images">'+photos.map((img,i)=>'<button data-act="zoom" data-id="'+i+'"><img alt="查看第 '+(i+1)+' 张" src="'+img+'"><span class="qty">'+(i+1)+' / '+photos.length+'</span></button>').join('')+'</div>':'';
  const v=x.visual||{};
  const history=dl([['实际楼层',x.level],['床与卧室',x.bed],['卫浴',x.bath],['厨房阳台',x.kitchen],['优点',x.pros],['顾虑',x.cons],['我的记录',x.note],
    ['碰头地点',x.meeting],['约看记录',x.at&&clockText(x.at)],['历史反馈',x.feedback]]);
  const urls=links(x).map(l=>external(l.url,l.label+'原帖')).join('');
  const original=data.items.find(o=>o.id===x.id)||data.selected&&x.id==='deal'&&data.selected;
  const body=gallery+'<div class="between"><b class="price">'+cost(x)+'<small> / 月</small></b>'+tag(displayState(x))+'</div>'+
    '<p>'+esc(join([travel(x),facts(x),x.role||x.source]))+'</p><div class="links">'+urls+'</div>'+history+
    dl([['月租',yuan(x.price)],['初始月租',original&&original.price!==x.price?yuan(original.price):''],['固定月费',x.extra==null?'待核实':yuan(x.extra)],['中介费',feeLabel(x)],['租期',x.lease],
        ['注意',join([...(x.problem||[]),...(x.warnings||[])],'，')],['房源信息',x.info]])+
    (v.source?'<h3>看图判断</h3>'+dl([['卧室',v.room],['卫浴',v.bath],['厨房',v.kitchen],['取舍',v.decision],['依据',v.source]]):'')+
    (x.published?'<details><summary>发布、回复与通勤依据</summary>'+dl([['原题',x.title],['发布时间',x.published],['作者回复',x.reply],['上次读取',x.checked],['通勤依据',x.route]])+'</details>':'')+
    (x.question&&!folded(x.status)&&x.id!==state.chosen?'<details open><summary>询问稿 · 可自行修改后发送</summary><textarea rows="5" aria-label="询问稿" id="draft">'+esc(x.question)+'</textarea><small>只供手动复制，草稿修改不保存。</small></details>':'');
  const decisions=folded(x.status)?nextAction(x):x.id===state.chosen?btn('view',x.id,'补实看','solid')+btn('unchoose',x.id,'取消选定'):
    nextAction(x)+toggle(x)+btn('choose',x.id,'选定这套');
  openPanel(x.name,paging+body,decisions+btn('edit',x.id,'编辑记录','outline'));
}
function reveal(i){
  index=(i+photos.length)%photos.length;
  zoom.innerHTML='<div class="between"><span>'+(index+1)+' / '+photos.length+'</span>'+btn('close','','关闭')+'</div><img src="'+photos[index]+'" alt="房源图片">'+(photos.length>1?'<div class="between">'+btn('prev','','‹ 上一张')+btn('next','','下一张 ›')+'</div>':'');
  if(!zoom.open)zoom.showModal();
}
function input(name,title,value='',type='text',attrs=''){
  return '<label>'+title+'<input name="'+name+'" type="'+type+'" value="'+esc(value)+'" '+(type==='number'?'min="0" max="10000000" step="0.01" inputmode="decimal" ':'maxlength="200" ')+attrs+'></label>';
}
function area(name,title,value){return '<label class="wide">'+title+'<textarea name="'+name+'" maxlength="2000" rows="3">'+esc(value)+'</textarea></label>'}
function form(title,body,submit,save){
  openPanel(title,'<div class="fields">'+body+'</div>','<button type="button" data-act="close">取消</button><button class="solid" type="submit">'+submit+'</button>',true);
  panel.querySelector('form').onsubmit=e=>{
    e.preventDefault();
    const obj=Object.fromEntries(new FormData(e.target));
    for(const name in obj)obj[name]=obj[name].trim();
    for(const el of e.target.querySelectorAll('input[type=number]'))obj[el.name]=el.value===''?null:Number(el.value);
    try{save(obj)}catch(err){$('#error').textContent=err.message}
  };
}
function saveEdit(x,change,text){
  commit(()=>patch(x.id,change.status?{...change,origin:shanghaiNow()+'+08:00'}:change),text);
}
function book(x){
  const [date,hour]=(x.at&&x.at>=time().slice(0,10)?x.at:'').split('T');
  form('约看 · '+x.name,input('date','看房日期（上海）',date||time().slice(0,10),'date','required')+
    input('hour','双方确认的时间',hour,'time','required')+'<div class="wide">'+input('meeting','碰头地点或小区入口',x.meeting)+'</div>'+
    area('note','我的记录',x.note)+'<small class="wide">只记录已谈好的时间，不发送消息。改约会替换原安排。</small>','保存安排',o=>{
      const at=o.date+'T'+o.hour;
      if(at<=time())throw Error('请选择将来的上海时间。已经看过可以直接记实看。');
      saveEdit(x,{at,status:'已约',meeting:o.meeting,note:o.note},'已加入看房安排');
    });
}
function rentalForm(x,view=false){
  const add=!x;
  x=x||{id:'m'+Date.now(),status:'待核'};
  const manual=x.id.startsWith('m')||x.id==='deal';
  const fields=(manual?input('name','房源名称',x.name,'text','required')+input('source','来源或中介品牌',x.source)+
    '<div class="wide">'+input('url','原帖链接（可留空）',x.url,'url','placeholder="https://"')+'</div>':'')+
    input('price','月租（元）',x.price,'number')+input('extra','每月固定费（元）',x.extra,'number')+
    input('fee','一次性中介费（元）',x.fee,'number')+input('actual','实测通勤（分钟）',x.actual,'number')+
    '<small class="wide">未知留空，确认免费填 0。'+(add?'':'改价仅更新清单，原始挂牌保留。')+'</small>'+
    input('level','实际楼层',x.level)+input('bed','床宽与卧室空间',x.bed)+input('bath','独卫与淋浴空间',x.bath)+input('kitchen','厨房、燃气和阳台',x.kitchen)+
    input('pros','喜欢的地方',x.pros)+input('cons','介意的地方',x.cons)+area('note','沟通、租期和其他记录',x.note);
  form(add?'补录房源':(view?'实看 · ':'编辑 · ')+x.name,fields,view?'保存并加入对比':'保存',o=>{
    if(manual&&(!o.name||banned(o.name+' '+o.source)))throw Error('请填写有效房源名，已屏蔽的机构不能录入。');
    if(o.url&&!validLink(o.url))throw Error('仅支持未屏蔽的 HTTPS 公开原帖。');
    if(o.url){
      const u=new URL(o.url);
      if(/^(www\.)?xiaohongshu\.com$/.test(u.hostname)&&/^\/(explore|search_result|discovery\/item)\/[a-f0-9]{24}\/?$/i.test(u.pathname)){
        u.search=u.hash='';
      }else if(/^(www\.|h5\.m\.)?goofish\.com$/.test(u.hostname)&&u.pathname==='/item'&&/^\d+$/.test(u.searchParams.get('id'))){
        u.search='?id='+u.searchParams.get('id');u.hash='';
      }else if([...u.searchParams.keys()].some(k=>/token|signature|authorization|session|secret/i.test(k))){
        throw Error('链接可能含登录或签名信息，请换用公开原帖链接。');
      }
      o.url=u.href;
    }
    if(o.url&&all().some(y=>y.id!==x.id&&links(y).some(l=>l.url===o.url)))throw Error('该原帖已在清单中。');
    if(view){o.compare=true;if(x.id!==state.chosen)o.status='已看'}
    if(add)commit(()=>{state.added.unshift({...x,...o});tab=0;filter=query='';sort='default'},'已补录到清单');
    else saveEdit(x,o,view?'已保存实看并加入对比':'记录已保存');
  });
}
function dayDate(n){
  if(!state.start)return '';
  const d=new Date(state.start+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+n-1);
  return d.toISOString().slice(0,10);
}
function itinerary(items){
  const list=items.filter(x=>tab===0?planned(x):tab===1?inList(x)&&x.status!=='已去':tab===2?x.status==='已去':folded(x.status));
  list.sort((a,b)=>a.day-b.day||a.hour.localeCompare(b.hour));
  let html=tab===0?'<div class="triphint">'+esc(data.guide)+'</div>':'',last=-1,until=0;
  for(const x of list){
    const date=dayDate(x.day),weekday=date?new Date(date+'T00:00:00Z').getUTCDay():null;
    if(x.day!==last){html+='<h3 class="dategroup">第 '+x.day+' 天 '+(date?'<small>'+date+' 周'+'日一二三四五六'[weekday]+'</small>':'')+(tab===0?btn('move',x.day,'调换整天','outline'):'')+'</h3>';last=x.day;until=0}
    const [h,m]=x.hour.split(':').map(Number),start=h*60+m;
    const alert=[weekday===1&&x.monday?x.monday:'',start<until?'与前一站时间重叠':'',start+x.duration>1440?'跨日，请调整时间':''].filter(Boolean);
    until=Math.max(until,start+x.duration);
    if(x.advance&&date){
      const open=new Date(date+'T00:00:00Z');open.setUTCDate(open.getUTCDate()-x.advance);
      alert.push('最早 '+open.toISOString().slice(0,10)+' 20:00 查票');
    }
    html+='<article class="planrow"><div class="clock">'+esc(x.hour)+'<br><small>'+x.duration+' 分钟</small></div><div><h3>'+esc(x.name)+' '+tag(x.status)+'</h3>'+
      '<p>'+esc(x.summary)+'</p><p class="desc">'+esc(x.info)+'</p>'+ (x.note?'<p>笔记　'+esc(x.note)+'</p>':'')+
      alert.map(v=>'<p class="warn">'+esc(v)+'</p>').join('')+(x.url?external(x.url,x.source||'来源',''):'')+'</div><div class="actions">'+
      btn('edit',x.id,'调整','outline')+(folded(x.status)?btn('restore',x.id,'恢复'):btn('pass',x.id,'不去'))+'</div></article>';
  }
  return html+(list.length?'':empty('这里暂无地点','在行程里调整安排或补一个想去的地方。',btn('new','','补地点','outline')));
}
function tripForm(x){
  const add=!x;x=x||{id:'m'+Date.now(),day:1,hour:'10:00',duration:60,status:'想去'};
  form('行程 · '+(x.name||'新增地点'),(x.id.startsWith('m')?'<div class="wide">'+input('name','地点',x.name,'text','required')+'</div>':'')+
    '<label>安排日期<select name="day">'+options([1,2,3].map(d=>[d,'第 '+d+' 天']),x.day)+'</select></label>'+
    input('hour','开始时间',x.hour,'time','required')+input('duration','游玩分钟数',x.duration,'number','required')+
    '<label>进度<select name="status">'+options(states.map(s=>[s,s]),x.status)+'</select></label>'+area('note','预约信息、路线和实际感受',x.note),'保存',o=>{
      o.day=Number(o.day);
      if(!o.duration||o.duration>1440||!Number.isInteger(o.duration)||o.name==='')throw Error('请填写地点和 1–1440 的整数分钟。');
      if(add)commit(()=>{state.added.push({...x,...o});tab=0},'已补地点');
      else saveEdit(x,o,'安排已更新');
    });
}
function backup(){
  openPanel('备份与恢复','<p>改动只保存在当前设备的这个浏览器。换设备时，在另一边打开相同清单，再导入备份。备份含个人记录，不含原帖图片。</p>'+
    '<div>'+btn('export','','导出记录 · JSON','solid')+'</div><label>选择同一份清单的备份文件<input type="file" accept="application/json,.json" id="file"></label>'+
    '<small>恢复会替换本页记录，建议先导出当前版本。不会上传文件。</small>',btn('import','','恢复记录','outline'));
}
function download(){
  const a=document.createElement('a');
  const url=URL.createObjectURL(new Blob([JSON.stringify({key,state},null,2)],{type:'application/json'}));
  a.href=url;a.download='FindNear-'+data.case+'-'+time().slice(0,10)+'.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(url),5000);
}
async function restore(){
  try{
    const f=$('#file').files[0];
    if(!f||f.size>5000000)throw Error('请选择小于 5 MB 的备份。');
    const v=JSON.parse(await f.text());
    if(v.key!==key)throw Error('备份属于另一份清单。');
    const next=validate(v.state);
    if(confirm('用所选备份替换当前记录？'))commit(()=>{state=next;tab=0;query=filter=''},'已恢复备份');
  }catch(e){if($('#error'))$('#error').textContent=e.message}
}
function act(action,id){
  const x=find(id);
  switch(action){
    case 'tab':return setTab(id);
    case 'new':return trip?tripForm():rentalForm();
    case 'move':
      return form('调换第 '+id+' 天的路线','<label class="wide">与哪一天调换<select name="to">'+options([1,2,3].filter(d=>d!==Number(id)).map(d=>[d,'第 '+d+' 天']))+'</select></label><small class="wide">只更改本地计划，不会更改已订门票。已预约的地点请自行核对。</small>','调换',o=>{
        const from=Number(id),to=Number(o.to);
        commit(()=>{for(const y of all())if(y.day===from||y.day===to)patch(y.id,{day:y.day===from?to:from})},'已调换两天行程');
      });
    case 'edit':return trip?tripForm(x):rentalForm(x);
    case 'view':return rentalForm(x,true);
    case 'detail':return detail(x);
    case 'book':return book(x);
    case 'close':return (zoom.open?zoom:panel).close();
    case 'zoom':return reveal(Number(id));
    case 'next':return reveal(index+1);
    case 'prev':return reveal(index-1);
    case 'backup':return backup();
    case 'export':return download();
    case 'import':return restore();
    case 'undo':
      if(previous){state=JSON.parse(previous);previous=null;persist();draw();message('已撤销')}
      return;
    case 'compare':return saveEdit(x,{compare:!x.compare},x.compare?'已从对比移除':'已加入对比');
    case 'contact':return saveEdit(x,{status:'已联系'},'已标记联系，未自动发消息');
    case 'restore':return saveEdit(x,{status:trip?'想去':'待核',at:''},'已恢复');
    case 'cancel':return saveEdit(x,{status:'已联系',at:'',meeting:''},'已取消本地安排，未通知对方');
    case 'pass':case 'gone':return saveEdit(x,{status:trip?'不去':action==='gone'?'已出':'不考虑',compare:false},trip?'已搁置':'已归档，原记录保留');
    case 'unchoose':return commit(()=>{state.chosen=''},'已取消选定，实看记录保留');
    case 'choose':
      if(confirm('将「'+x.name+'」记为这次最终选择？原记录会保留。'))commit(()=>{state.chosen=id;patch(id,{compare:true})},'已选定这套');
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-act]');
  if(b)act(b.dataset.act,b.dataset.id);
});
document.addEventListener('change',e=>{
  const el=e.target;
  if(el.dataset.menu&&el.value){const v=el.value;el.value='';act(v,el.dataset.menu)}
  if(el.id==='sort'){sort=el.value;drawContent()}
  if(el.id==='filter'){filter=el.value;drawContent()}
  if(el.id==='months')commit(()=>{state.months=Number(el.value)},'已更新试算期限');
  if(el.id==='start'&&el.validity.valid)commit(()=>{state.start=el.value},'日期已调整');
});
document.addEventListener('input',e=>{if(e.target.id==='q'){query=e.target.value;drawContent()}});
document.addEventListener('keydown',e=>{
  if(zoom.open&&['ArrowLeft','ArrowRight'].includes(e.key))reveal(index+(e.key==='ArrowLeft'?-1:1));
});
let touch;
zoom.addEventListener('touchstart',e=>{touch=e.touches[0].clientX},{passive:true});
zoom.addEventListener('touchend',e=>{const dx=e.changedTouches[0].clientX-touch;if(Math.abs(dx)>55)reveal(index+(dx<0?1:-1))},{passive:true});
document.title=data.title+' · FindNear';
$('#add').textContent=trip?'＋ 补地点':'＋ 补房源';
$('#persist').textContent=storage?'仅本机保存':'请导出备份';
draw();
