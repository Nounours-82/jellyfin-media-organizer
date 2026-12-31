// Test local de la sélection, sans navigateur ni accès réseau.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/Reports.html', 'utf8');
const nodes = {};
class Element {
    constructor() { this.dataset={}; this.value = ''; this.children = []; this.style = {}; }
    add(option) { this.appendChild(option); this.value ||= option.value; }
    appendChild(n) { n.parent=this; this.children.push(n); }
    remove() { this.parent.children=this.parent.children.filter(c=>c!==this); }
    insertBefore(n,before) {
        n.remove();
        this.children.splice(before?this.children.indexOf(before):this.children.length,0,n);
    }
    focus() {}
    select() {}
    showModal() { this.open=true; }
    close() { this.open=false; }
    replaceChildren() { this.children = []; }
    querySelector(s) {
        assert(html.includes('id="' + s.slice(1) + '"'));
        return nodes[s] ||= new Element();
    }
    querySelectorAll() { return []; }
    setAttribute(name,value) { this[name]=value; }
    removeAttribute(name) { delete this[name]; }
    addEventListener(name,fn) { this[name]=fn; }
}
const request = [];
const rows = Array.from({length: 6}, (_, i) => ({
    library:'Films', id: 'id' + i, target: 'film' + i, source: 'source' + i,
    reason: i ? '' : 'Historique', files: [['film.mkv']]
}));
let tick;
const context = {
    setTimeout: fn => { tick=fn; return 1; }, clearTimeout: () => { tick=null; },
    window: {confirm: () => false, setTimeout:()=>2, clearTimeout:()=>{}},
    document: {querySelector: s => nodes[s] ||= new Element(), createElement: () => new Element()},
    ApiClient: {getUrl: s => s, ajax: async opts => {
        request.push(opts);
        return {rows, limit: 25, message: 'ok'};
    }}
};
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0], context);
(async function test() {
    const page = nodes['#organizerReportsPage'];
    const folders=[
      {ItemId:'f',Name:'Cinéma',Locations:['/mnt/media/Films'],CollectionType:'movies'},
      {ItemId:'d',Name:'Dessins',Locations:['/mnt/media/Dessin Animé']},
      {ItemId:'s',Name:'Séries',Locations:['/mnt/media/Serie/'],CollectionType:'tvshows'},
      {ItemId:'c',Name:'Coffrets',CollectionType:'boxsets'},
      {ItemId:'a',Name:'Animés',LibraryOptions:{Enabled:false},Locations:['/mnt/media/Animé']}
    ];
    context.ApiClient.getJSON=async url=>url==='Library/VirtualFolders'?folders:{};
    function select(key) {
      nodes['#orgLibrary'].value=key;
      nodes['#orgLibrary'].onchange();
    }
    page.pageshow();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(request.length,0);
    await nodes['#orgPlan'].onclick();
    assert.equal(request.length,0);
    assert.deepEqual(nodes['#orgLibrary'].children.slice(1).map(x=>x.textContent),['Cinéma','Dessins','Séries','Films et animations · 2 médiathèques']);
    assert(nodes['#orgMode'].disabled);
    select('d');
    assert.deepEqual(nodes['#orgMode'].children.map(x=>x.value),['','plan','advanced','versions']);
    select('f');
    assert.equal(request.length,0);
    nodes['#orgMode'].value='plan';
    await nodes['#orgMode'].onchange();
    assert.equal(nodes['#orgReady'].textContent,5);
    assert.equal(nodes['#orgExcluded'].textContent,1);
    assert.equal(nodes['#orgList'].children.length, 5);
    const ajax = context.ApiClient.ajax;
    context.ApiClient.ajax = async () => ({rows,limit:25,blockers:['Analyser la médiathèque · 51,17 %']});
    await nodes['#orgReplan'].onclick();
    nodes['#orgPick'].onclick();
    assert.match(nodes['#orgAvailability'].textContent,/51,17 %/);
    assert(nodes['#orgApply'].disabled);
    const oldGet=context.ApiClient.getJSON;
    context.ApiClient.getJSON=async()=>({lots:[],blockers:[],pending:0});
    await nodes['#orgDeskRefresh'].onclick();
    context.ApiClient.getJSON=oldGet;
    assert(!nodes['#orgApply'].disabled);
    assert.match(nodes['#orgAvailability'].textContent,/disponible/);
    context.window.confirm = () => true;
    context.ApiClient.ajax = async () => ({error:'Occupé',blockers:['Lecture en cours']});
    await nodes['#orgApply'].onclick();
    assert.equal(nodes['#orgSelected'].textContent,3);
    assert(nodes['#orgApply'].disabled);
    assert.match(nodes['#orgAvailability'].textContent,/Lecture en cours/);
    context.ApiClient.getJSON=async()=>({lots:[],blockers:[],pending:0});
    await nodes['#orgDeskRefresh'].onclick();
    context.ApiClient.getJSON=oldGet;
    context.ApiClient.ajax = ajax;
    context.window.confirm = () => false;
    nodes['#orgPick'].onclick();
    nodes['#orgApply'].onclick();
    assert.equal(request.length, 1);
    nodes['#orgFilter'].value = 'film5';
    nodes['#orgFilter'].oninput();
    assert.equal(nodes['#orgList'].children.length, 1);
    context.window.confirm = text => text.includes('film2');
    await nodes['#orgApply'].onclick();
    assert.deepEqual(JSON.parse(request[1].data), ['id1','id2','id3']);
    assert.equal(request[1].url, 'Organizer/Reports/operation/apply');
    await nodes['#orgReplan'].onclick();
    nodes['#orgFilter'].value = 'film5';
    nodes['#orgFilter'].oninput();
    nodes['#orgAll'].onclick();
    assert.match(nodes['#orgApply'].textContent,/1\/25/);
    nodes['#orgClear'].onclick();
    assert(nodes['#orgApply'].disabled);
    nodes['#orgFilter'].value='';
    nodes['#orgFilter'].oninput();
    for (let i=6; i<=83; i++) rows.push({...rows[1],id:'id'+i,target:'film'+i});
    await nodes['#orgReplan'].onclick();
    nodes['#orgBlocked'].checked = true;
    nodes['#orgBlocked'].onchange();
    nodes['#orgAll'].onclick();
    assert.match(nodes['#orgApply'].textContent,/25 premiers sur 83/);
    assert.equal(nodes['#orgSelected'].textContent,83);
    await nodes['#orgApply'].onclick();
    assert.deepEqual(JSON.parse(request.at(-1).data),rows.slice(1,26).map(r=>r.id));
    await nodes['#orgReplan'].onclick();
    assert.match(nodes['#orgApply'].textContent,/25 premiers sur 58/);
    let finish;
    context.window.confirm = () => true;
    context.ApiClient.ajax = () => new Promise(resolve=>{finish=resolve;});
    context.ApiClient.getJSON = async () => ({phase:'move',done:9,total:18,films:1,count:3,title:'Film test'});
    nodes['#orgPick'].onclick();
    const pending = nodes['#orgApply'].onclick();
    assert.equal(nodes['#orgBar'].value,undefined);
    await tick();
    assert.equal(nodes['#orgPercent'].textContent,'50 %');
    assert.match(nodes['#orgDetail'].textContent,/1 \/ 3 films · 9 \/ 18 éléments · Film test/);
    finish({message:'ok'});
    await pending;
    assert.equal(nodes['#orgPercent'].textContent,'100 %');
    context.ApiClient.ajax = async () => ({total:3,done:2,issue:'En attente'});
    await nodes['#orgDeskIndex'].onclick();
    assert.match(nodes['#orgDeskIndexInfo'].textContent,/2 \/ 3 fiches/);
    context.ApiClient.ajax = async () => ({total:3,done:3});
    await nodes['#orgDeskIndex'].onclick();
    assert.match(nodes['#orgDeskIndexInfo'].textContent,/Réindexation terminée/);
    tick=null;
    assert.equal(tick,null);
    context.ApiClient.ajax = async () => ({error:'Conflit'});
    await nodes['#orgReplan'].onclick();
    assert(nodes['#orgProgress'].hidden);
    assert.equal(nodes['#orgMessage'].textContent,'Conflit');
    page.pagehide();
    const getProgress=context.ApiClient.getJSON;
    context.ApiClient.getJSON=async url=>url==='Library/VirtualFolders'?folders:url.endsWith('/version')?{Version:'3.4.5.6'}:getProgress(url);
    page.pageshow();
    await Promise.resolve();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(nodes['#orgPercent'].textContent,'50 %');
    assert.equal(nodes['#orgProgress'].hidden,false);
    assert.equal(nodes['#orgVersion'].textContent,'v3.4.5.6');
    assert.equal(nodes['#orgVersion'].hidden,false);
    page.pagehide();
    assert.equal(tick,null);
    context.ApiClient.ajax = async opts => {
        request.push(opts);
        if (opts.url.endsWith('/shows')) return {shows:[{id:'abc',name:'Test'}]};
        if (opts.url.endsWith('/episodes')) return {rows:[{...rows[1],library:'Serie',label:'S01E01',episode:true}],limit:25};
        return {message:'ok'};
    };
    select('s');
    nodes['#orgMode'].value='shows';
    await nodes['#orgMode'].onchange();
    nodes['#orgShow'].value='abc';
    await nodes['#orgShow'].onchange();
    nodes['#orgAll'].onclick();
    await nodes['#orgApply'].onclick();
    assert.deepEqual(JSON.parse(request.at(-1).data),['episodes','abc','id1']);
    assert(request.at(-1).url.endsWith('/migrate'));
    context.ApiClient.ajax = async opts => {
        request.push(opts);
        if (opts.url.endsWith('/versions')) return {rows,limit:25};
        if (opts.url.endsWith('/quality')) return {pairs:[{id:'choice',label:'Film',warnings:['Audio'],versions:rows.slice(1,3)}]};
        return {message:'ok'};
    };
    select('f');
    nodes['#orgMode'].value='versions';
    await nodes['#orgMode'].onchange();
    assert(!nodes['#orgBest'].hidden);
    await nodes['#orgBest'].onclick();
    const confirmChoice=nodes['#orgList'].children[1].children.at(-1);
    context.window.confirm=()=>false;
    await confirmChoice.onclick();
    assert(request.at(-1).url.endsWith('/quality'));
    context.window.confirm=question=>question.includes('Audio') && question.includes('À isoler');
    await confirmChoice.onclick();
    assert(request.at(-1).url.endsWith('/prefer'));
    assert.deepEqual(JSON.parse(request.at(-1).data),['choice']);
    context.ApiClient.ajax=async opts=>{
        request.push(opts);
        if(opts.url.endsWith('/history')) return {jobs:[{id:'one',date:0,kind:'quality',state:'isolated',titles:['Film']}]};
        if(opts.url.endsWith('/reviewVersion')) return {keep:'4k.mkv',remove:'hd.mkv',retained:'4K',removed:'HD',size:1024,token:'checked'};
        return {message:'ok'};
    };
    await nodes['#orgJobs'].onclick();
    const journalRow=nodes['#orgList'].children[1];
    await journalRow.children.find(el=>el.textContent==='Supprimer définitivement').onclick();
    const panel=journalRow.children.at(-1);
    context.window.confirm=()=>false;
    await panel.children.at(-1).onclick();
    assert(request.at(-1).url.endsWith('/reviewVersion'));
    context.window.confirm=q=>q.includes('4k.mkv') && q.includes('hd.mkv');
    await panel.children.at(-1).onclick();
    assert(request.at(-1).url.endsWith('/discardVersion'));
    assert.deepEqual(JSON.parse(request.at(-1).data),['one','checked']);
    const calls=[];
    const films=rows.slice(1,4).map(r=>({...r,key:r.id,providers:{Tmdb:'1'}}));
    context.ApiClient.ajax=async opts=>{
        calls.push(opts.url.split('/').pop());
        if (opts.url.endsWith('/advanced')) return {rows:films,limit:25};
        if (opts.url.endsWith('/lookup')) return {hits:[{name:'Film',year:1999,providers:{Tmdb:'42'}}]};
        assert.deepEqual(JSON.parse(opts.data),['id1','42','advanced']);
        return {message:'OK',rows:[{...films[0],id:'updated',providers:{Tmdb:'42'}},...films.slice(1)]};
    };
    context.window.confirm=()=>assert.fail('Pas de seconde confirmation TMDb');
    nodes['#orgMode'].value='advanced';
    await nodes['#orgMode'].onchange();
    nodes['#orgFilter'].value='film';
    nodes['#orgFilter'].oninput();
    nodes['#orgPick'].onclick();
    const grid=nodes['#orgList'];
    grid.scrollTop=235;
    const unchanged=grid.children[1];
    grid.children[0].children.find(c=>c.textContent.includes('Modifier')).onclick();
    assert(nodes['#orgFinder'].open);
    nodes['#orgQuery'].value='42';
    await nodes['#orgQuery'].onkeydown({key:'Enter',preventDefault(){}});
    const retain=nodes['#orgHits'].children[0].children.at(-1);
    await Promise.all([retain.onclick(),retain.onclick()]);
    assert.deepEqual(calls,['advanced','lookup','assign']);
    assert(!nodes['#orgFinder'].open);
    assert.equal(nodes['#orgFilter'].value,'film');
    assert.equal(nodes['#orgSelected'].textContent,3);
    assert.equal(grid.scrollTop,235);
    assert.equal(grid.children[1],unchanged);
    assert.equal(grid.children[0].orgId,'updated');
    assert(grid.children[0].children.some(c=>c.textContent.includes('TMDb 42')));
    const ops=[];
    context.Option=function(label,value){this.value=value;};
    const filename='cleanup-20261224T120000Z.json';
    const review=[{reason:'Cache système',path:'/Films/Thumbs.db',maintenanceId:'a'.repeat(64),automatic:true},
      {reason:'Fichier temporaire',path:'/Films/test.part'},
      {reason:'Illustration',path:'/Films/test.jpg',maintenanceId:'b'.repeat(64)}];
    context.ApiClient.getJSON=async url=>url==='Library/VirtualFolders'?folders:url==='Organizer/Reports'?[filename]:{review,errors:[]};
    context.ApiClient.ajax=async opts=>{ops.push(opts);return {jobs:[],archives:0};};
    nodes['#orgHistory'].value=filename;
    nodes['#orgShowReports'].onclick();
    await new Promise(resolve=>setImmediate(resolve));
    nodes['#orgCheckMedia'].onclick();
    assert.equal(nodes['#orgIsolateMedia'].textContent,'Mettre en quarantaine · 2');
    nodes['#orgClearMedia'].onclick();
    assert(nodes['#orgIsolateMedia'].disabled);
    nodes['#orgSearch'].value='Thumbs';
    nodes['#orgCheckMedia'].onclick();
    context.window.confirm=()=>true;
    await nodes['#orgIsolateMedia'].onclick();
    assert.deepEqual(JSON.parse(ops.find(o=>o.url.endsWith('/isolateMedia')).data),['a'.repeat(64)]);
    context.ApiClient.ajax=async()=>({phase:'preview',moved:0,verified:0,total:2,removed:0,
        excluded:{},issues:[],groups:[{name:'Series',count:2}],token:'a'.repeat(64)});
    select('s');
    nodes['#orgMode'].value='seriesPreview';
    await nodes['#orgMode'].onchange();
    assert(nodes['#orgMessage'].textContent.includes('Simulation'));
    assert(nodes['#orgMessage'].textContent.includes('sur 2'));
    context.ApiClient.ajax=async()=>({phase:'preview',changes:[],excluded:[{path:'a',reason:'Déjà rangé'},{path:'b',reason:'Versions multiples à comparer'}],removed:[],verified:0});
    select('f');
    nodes['#orgMode'].value='filmsPreview';
    await nodes['#orgMode'].onchange();
    assert(nodes['#orgMessage'].textContent.includes('Aucun film à déplacer'));
    assert(nodes['#orgMessage'].textContent.includes('1 à examiner'));
    context.ApiClient.ajax=async()=>({phase:'indexing',library:'Séries',total:100,moved:100,verified:50,ready:20,
        incomplete:29,conflicts:1,paths:0,load:1.2,cores:4,pending:1,updated:100,sampled:100,rate:2,eta:870});
    page.pageshow();
    await nodes['#orgTrack'].onclick();
    assert.equal(nodes['#orgTracking'].hidden,false);
    assert(nodes['#orgTrackInfo'].textContent.includes('Indexation'));
    assert.equal(nodes['#orgTrackBody'].children[0].children[3].value,70);
    await nodes['#orgPlan'].onclick();
    assert.equal(nodes['#orgTracking'].hidden,true);
    context.ApiClient.ajax=async()=>({pending:true,groups:[{source:'/Old',target:'/Title (2004)',token:'a'.repeat(64),count:1,changes:3,examples:[]}]});
    select('s');
    nodes['#orgMode'].value='treePreview';
    await nodes['#orgMode'].onchange();
    assert(nodes['#orgMessage'].textContent.includes('1 série(s) prête(s)'));
    context.ApiClient.ajax=async()=>({groups:[
      {source:'/Main',reason:'Plusieurs séries avec la même référence',ref:'123',ticket:'abc',keep:'/Main',residual:'/Old',
       folders:[{path:'/Main',videos:['episode.mkv'],trailers:[],images:1}]},
      {source:'/Done',reason:'Déjà rangé'},
      {source:'/Season',showId:'show-1',reason:'Épisode hors saison : file.mkv'}]});
    await nodes['#orgMode'].onchange();
    const [bar,buttons,residualButtons,dup,done,season]=nodes['#orgList'].children;
    const filter=bar.children.find(x=>x.children.some(option=>option.textContent.startsWith('Toutes')));
    filter.value='Doublons'; filter.onchange();
    assert(done.hidden && !dup.hidden);
    dup.children.at(-1).onclick();
    assert(dup.hidden);
    filter.value='Ignorées';filter.onchange();
    assert(!dup.hidden);
    const batchButton=bar.children.find(x=>x.textContent.startsWith('Préparer le lot hors saison'));
    assert(batchButton);
    let batchRequest;
    context.ApiClient.ajax=async opts=>{
      batchRequest=opts;
      return {phase:'preview',total:0,moved:0,verified:0,groups:[],excluded:{},issues:[],removed:0};
    };
    await batchButton.onclick();
    assert(batchRequest.url.endsWith('/seriesPreview'));
    assert.deepEqual(JSON.parse(batchRequest.data),['show-1']);
    select('f');
    nodes['#orgMode'].value='boxAudit';
    context.ApiClient.ajax=async()=>({groups:[{ref:'87359',identical:true,boxes:[{name:'Saga',titles:['Film']}]}]});
    await nodes['#orgMode'].onchange();
    assert(nodes['#orgList'].children.some(row=>row.children.some(child=>child.textContent.includes('87359'))));
    const copyRow={token:'d'.repeat(64),decision:'open',potential:1000,trailer:true,
        files:['a','b'].map(x=>({path:'/Films/'+x+'/trailers/test.mp4',size:1000,technical:'1080p',choice:x.repeat(64)}))};
    context.ApiClient.ajax=async opts=>{
        if(opts.url.endsWith('/copyCompare')) return copyRow;
        if(opts.url.endsWith('/copyChoice')) copyRow.decision=JSON.parse(opts.data)[1];
        return {groups:[copyRow],report:'cleanup-20261226T120000Z.json'};
    };
    await nodes['#orgCopies'].onclick();
    const copyList=nodes['#orgList'];
    assert.equal(copyList.children[0].children.length,4);
    const copyButtons=copyList.children.at(-1).children.at(-2);
    await copyButtons.children[0].onclick();
    assert(copyList.children.at(-1).children.at(-1).children.some(e=>e.textContent==='1080p'));
    await copyButtons.children[1].onclick();
    assert.equal(copyRow.decision,'kept');
    const copyMenu=copyList.children[1].children[0];
    copyMenu.value='kept';
    copyMenu.onchange();
    await copyList.children.at(-1).children.at(-2).children[0].onclick();
    assert.equal(copyRow.decision,'open');
    select('d');
    context.ApiClient.ajax=async()=>({rows:[...rows,{...rows[1],id:'cartoon',library:'Dessin Animé'}],limit:25});
    nodes['#orgMode'].value='plan';
    await nodes['#orgMode'].onchange();
    assert.equal(nodes['#orgReady'].textContent,1);
    nodes['#orgAll'].onclick();
    context.window.confirm=()=>true;
    context.ApiClient.ajax=async opts=>{request.push(opts);return {message:'ok'};};
    await nodes['#orgApply'].onclick();
    assert.deepEqual(JSON.parse(request.at(-1).data),['cartoon']);
    folders[4].LibraryOptions.Enabled=true;
    await nodes['#orgPlan'].onclick();
    select('a');
    assert(nodes['#orgMode'].children.some(x=>x.value==='anime'));
    {
    nodes['#orgSearch'].value='';
    const group={reason:'Doublons SHA-256',path:'a.mp4\nb.mp4',reviewId:'c'.repeat(64),comparison:'duplicate'};
    review.push(group);
    context.ApiClient.ajax=async opts=>{
        const op=opts.url.split('/').pop();
        if(op==='maintenanceLog') return {ignored:[],jobs:[],archives:0};
        if(op==='previewPurge') return {count:1,size:512,groups:[{items:[{source:'thumbs.db',size:512}]}],blocked:[],token:'9'.repeat(64)};
        if(op==='reportChoices') return {groups:{
          [group.reviewId]:{kind:'trailer',files:['a.mp4','b.mp4'].map((path,i)=>({
            path,technical:'identique',size:5000,choice:String(i).repeat(64)
          }))},
          ['d'.repeat(64)]:{kind:'versions',files:[
            {path:'1080.mkv',keep:true,technical:'1080p',size:5000},
            {path:'720.mkv',choice:'e'.repeat(64),technical:'720p',size:3000,warnings:[]},
            {path:'480.avi',choice:'f'.repeat(64),technical:'480p',size:2000,warnings:['Audio différent']}
          ]}
        }};
        if(op==='ignoreMedia') return {ignored:[group.reviewId]};
        if(op==='unignoreMedia') return {ignored:[]};
        ops.push(opts);
        return {name:filename};
    };
    nodes['#orgShowReports'].onclick();
    await new Promise(resolve=>setImmediate(resolve));
    const cards=nodes['#orgRows'];
    const click=(card,text)=>card.children.find(c=>c.textContent===text).onclick();
    await click(cards.children.at(-1),'Ignorer');
    assert.equal(cards.children.length,3);
    nodes['#orgIgnored'].onclick();
    assert.equal(cards.children.length,1);
    await click(cards.children[0],'Ne plus ignorer');
    assert.equal(cards.children.length,4);
    const card=cards.children.at(-1);
    await click(card,'Comparer');
    const flag=cards.children.at(-1).children.at(-1).children.at(-1).children[0];
    flag.checked=true;
    flag.onchange();
    assert(!nodes['#orgRunReportBatch'].disabled);
    context.window.confirm=()=>false;
    await nodes['#orgRunReportBatch'].onclick();
    assert(!ops.find(o=>o.url.endsWith('/reportBatch')));
    context.window.confirm=()=>true;
    await nodes['#orgRunReportBatch'].onclick();
    assert.deepEqual(JSON.parse(ops.at(-1).data),[group.reviewId,'1'.repeat(64)]);
    review.push({reason:'Versions',path:'Movie',comparison:'versions',reviewId:'d'.repeat(64)});
    await nodes['#orgRefresh'].onclick();
    nodes['#orgCategory'].value='versions';
    nodes['#orgCategory'].onchange();
    assert.equal(cards.children.length,1);
    await nodes['#orgReportBest'].onclick();
    assert(!nodes['#orgRunReportBatch'].disabled);
    let confirmations=0;
    context.window.confirm=q=>{confirmations++;return q.includes('Conserver · 1080.mkv') && q.includes('Conserver · 480.avi');};
    await nodes['#orgRunReportBatch'].onclick();
    assert.equal(confirmations,1);
    assert.deepEqual(JSON.parse(ops.at(-1).data),['d'.repeat(64),'e'.repeat(64)]);
    await nodes['#orgRefresh'].onclick();
    assert(ops.at(-1).url.endsWith('/inspectMedia'));
    await nodes['#orgEmptyPreview'].onclick();
    const purge=nodes['#orgPurgePreview'];
    assert.equal(purge.hidden,false);
    context.window.confirm=()=>false;
    await click(purge,'Supprimer définitivement les 1 éléments');
    assert(!ops.find(o=>o.url.endsWith('/emptyQuarantine')));
    context.window.confirm=()=>true;
    await click(purge,'Supprimer définitivement les 1 éléments');
    assert.deepEqual(JSON.parse(ops.find(o=>o.url.endsWith('/emptyQuarantine')).data),['9'.repeat(64)]);
    }
    {
      const fast={phase:'running',name:'Films',scope:'1'.repeat(32),percent:35,eta:120,updated:Date.now()/1000,
        libraries:[{id:'1'.repeat(32),name:'Films'}]};
      context.ApiClient.ajax=async opts=>{
        if(opts.url.endsWith('/fastScan')) {ops.push(opts);return {};}
        return {phase:'empty',fast};
      };
      await nodes['#orgTrack'].onclick();
      assert.equal(nodes['#orgFastBar'].value,35);
      assert(nodes['#orgFastStart'].disabled);
      assert.match(nodes['#orgFastStatus'].textContent,/2 min/);
      fast.phase='finished';
      await nodes['#orgTrackRefresh'].onclick();
      assert(!nodes['#orgFastStart'].disabled);
      nodes['#orgFastScope'].value=fast.scope;
      await nodes['#orgFastStart'].onclick();
      assert.deepEqual(JSON.parse(ops.at(-1).data),[fast.scope]);
    }
    {
      const token='3'.repeat(64);
      const pending={id:'j',titles:['Episode'],state:'pending',migration:true,date:1};
      const requests=[];
      context.ApiClient.ajax=async opts=>{
        requests.push(opts);
        if(opts.url.endsWith('/history')) return {jobs:[pending],pending:1,total:1,token};
        return {jobs:[{...pending,state:'verified'}],verification:{validated:1,total:1,items:1,ended:1,issues:[]}};
      };
      await nodes['#orgJobs'].onclick();
      const button=nodes['#orgList'].children[1].children.at(-1);
      assert.equal(button.textContent,'Vérifier tous les lots en attente');
      context.window.confirm=()=>false;
      await button.onclick();
      assert(!requests.some(r=>r.url.endsWith('/verifyAll')));
      context.window.confirm=()=>true;
      await button.onclick();
      assert(requests.some(r=>r.url.endsWith('/verifyAll')));
      assert.deepEqual(JSON.parse(requests.find(r=>r.url.endsWith('/verifyAll')).data),[token]);
      assert.match(nodes['#orgList'].children[1].children[0].textContent,/1 . 1 lots validés/);
    }
    {
      const token='a'.repeat(64);
      let queued=null;
      context.ApiClient.getJSON=async()=>({});
      context.ApiClient.ajax=async opts=>{
        if(opts.url.endsWith('/journalStatus')) return {running:true,percent:68.4,queued};
        if(opts.url.endsWith('/autoArm')) queued=token;
        if(opts.url.endsWith('/autoCancel')) queued=null;
        return {jobs:[],pending:7,total:309,token};
      };
      await nodes['#orgJobs'].onclick();
      await new Promise(resolve=>setImmediate(resolve));
      const panel=()=>nodes['#orgList'].children[0];
      assert.equal(panel().children[1].value,68.4);
      assert(nodes['#orgList'].children[1].children.at(-1).disabled);
      await panel().children.at(-1).children[0].onclick();
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(queued,token);
      await panel().children.at(-1).children[0].onclick();
      assert.equal(queued,null);
    }
    {
      let reads=0;
      const stats={lots:[{label:'Exemple',libraries:['Serie'],count:3}],token:'b'.repeat(64),pending:1,total:3,blockers:[]};
      context.ApiClient.getJSON=async url=>url.endsWith('VirtualFolders')?folders:stats;
      context.ApiClient.ajax=async opts=>{
        if(opts.url.endsWith('/plan')) reads++;
        return {rows:[{...rows[1],id:'main'},{...rows[2],id:'other',library:'Dessin Animé'}],limit:25};
      };
      await nodes['#orgPlan'].onclick();
      select('f');
      nodes['#orgMode'].value='plan';
      await nodes['#orgMode'].onchange();
      await nodes['#orgDeskRefresh'].onclick();
      assert.match(nodes['#orgDeskCount'].textContent,/3 fiches/);
      nodes['#orgFilter'].value='film1';
      nodes['#orgFilter'].oninput();
      nodes['#orgAll'].onclick();
      const before=reads;
      select('d');
      assert.equal(nodes['#orgSelected'].textContent,0);
      assert.equal(nodes['#orgList'].children[0].orgId,'other');
      select('movies:*');
      assert.equal(nodes['#orgReady'].textContent,2);
      select('f');
      assert.equal(reads,before);
      assert.equal(nodes['#orgFilter'].value,'film1');
      assert.equal(nodes['#orgSelected'].textContent,1);
      assert.equal(nodes['#orgList'].children[0].orgId,'main');
      await nodes['#orgReplan'].onclick();
      assert.equal(reads,before+1);
    }
    console.log('Rapports : sélection filtrée et protections OK');
    console.log('Ouverture, identification TMDb, sélection, exclusions, filtre et confirmation OK');
})();

// Correction directe : un seul appel, sur la même page.
(async () => {
    const source=html.slice(html.indexOf('function quickEditor('),html.indexOf('async function request('));
    const made=[], sent=[];
    const make=(parent,tag,text)=>{const n={tag,textContent:text,style:{},remove(){}}; made.push(n); return n;};
    const editor=new Function('add','action','request','forgetPlans', source+'return quickEditor;')(
        make, (parent,text,fn)=>{const n=make(parent,'button',text); n.onclick=fn; return n;},
        async (op,ids)=>{sent.push([op,ids]); return {message:'ok',undo:'u1'};}, ()=>{});
    editor({},{showId:'id',files:[{token:'t',folder:'.',name:'Old - 01',ext:'.avi',proposed:'Old - S01E01',issue:'x',size:1}]});
    await made.find(n=>n.textContent==='Renommer').onclick();
    await made.find(n=>n.textContent==='Annuler').onclick();
    assert.deepEqual(sent,[['quickRename',['id','t','Old - S01E01']],['quickUndo',['u1']]]);
    const parts=['b','a'].map((t,i)=>({token:t,folder:'.',name:t,ext:'.mkv',proposed:t,issue:'x',size:1,merge:'m',part:2-i}));
    editor({},{showId:'id',files:parts});
    await made.find(n=>n.textContent==='Fusionner les 2 parties').onclick();
    assert.deepEqual(sent.at(-1),['quickMerge',['id','a','b']]);
    console.log('Correction directe OK');
})().catch(error => { console.error(error); process.exit(1); });
