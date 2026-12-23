from pathlib import Path
import json,subprocess
code=Path('Studio.html').read_text().split('<script>')[1].split('</script>')[0]
logic=code[code.index('function script'):code.index('function values')]
tests="""
let count=0;
for(let industry of ['Bakery','Accounting','SaaS','Badminton','Landscaping']){
for(let goal of ['Bookings','Sales','Education','Awareness']){
for(let v=0;v<3;v++){
let result=script(['Acme',industry,'Austin','Teams','Trial','Specific benefit','Visit us','#ffffff',goal],v)
if(result.length!==4||!result.join(' ').includes('Trial')||result[3]!=='Visit us'||result.join(' ').includes('undefined'))throw Error('Bad campaign')
count++
}}}
count
"""
subprocess.run(['osascript','-l','JavaScript','-e','new Function('+json.dumps(code)+');'+logic+tests],check=True)

# Run the full initialization with lightweight DOM doubles, without a browser.
import re
ids=re.findall(r'\bid=([a-zA-Z0-9]+)',Path('Studio.html').read_text().split('<script>')[0])
assert len(ids)==len(set(ids))
stub="""
function clearTimeout(){}
let localStorage={getItem(){return null},setItem(){}},location={origin:'file://'},
crypto={getRandomValues(a){a[0]=Math.random()*255;return a}},Option=function(){},
ctxStub={fillRect(){},beginPath(){},ellipse(){},stroke(){},fillText(){},measureText(s){return {width:s.length*20}}}
function node(){return {value:'',files:[],append(){},cloneNode(){return node()},removeAttribute(){},
pause(){},focus(){},replaceChildren(){},getContext(){return ctxStub},classList:{toggle(){}}}}
const nodes={}; IDS.forEach(k=>nodes[k]=node())
let document={getElementById(k){if(!nodes[k])throw Error(k);return nodes[k]},createElement:node,querySelectorAll(){return []}}
""".replace('IDS',json.dumps(ids))
test="""
if(!lines[0].value || !$('brand').value)throw Error('initialization')
const example={...snapshot(),direction:'Try our new workshops.',fact:'Guests can learn pottery in our studio on Saturday mornings with friends and family and bring a piece home after firing.'}
const short=localCopy({...example,duration:'15'}).join(' ')
const long=localCopy({...example,duration:'45'}).join(' ')
if(!short.includes('Try our new workshops.')||long.length<=short.length)throw Error('duration budget')
$('brief').value='test';$('speechText').value='private draft'
$('month').onclick()
if(db[0].drafts.length!==4||new Set(db[0].drafts.map(d=>d.day)).size!==4)throw Error('calendar')
client().speaker={id:'demo',name:'demo',status:'ACTIVE'}; $('add').onclick()
if($('brief').value||$('speechText').value||client().speaker || client().drafts.length || $('brand').value || lines[0].value || pic || sound || photos.length)throw Error('client mix')
$('brand').value='Acme';store();loadBrand(0);loadBrand(1)
if($('brand').value!=='Acme')throw Error('client save')
return 'Client workflow passed'
"""
subprocess.run(['osascript','-l','JavaScript','-e','(function(){'+stub+code+test+'})()'],check=True)
