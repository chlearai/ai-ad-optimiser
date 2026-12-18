'use strict';
const assert=require('node:assert/strict');
const {configure,retryOutcomes,retryIntervalMinutes}=require('./retry-settings.cjs');
assert.equal(typeof retryOutcomes,'function','Explicit lead-only nonconnection retry policy is required');
assert.deepEqual(retryOutcomes('lead'),['No Answer','Busy','Declined']);
for(const excluded of ['Inactivity','Voicemail','AI / Technical Error','Unknown Error','ASR Error'])assert.ok(!retryOutcomes('lead').includes(excluded));
assert.ok(retryOutcomes('payment').includes('AI / Technical Error'),'Payment retry policy must remain unchanged');
(async()=>{
 let enabled=true,clicks=0;
 const span={getAttribute:async()=>enabled?'translate-x-[22px]':'translate-x-[2px]'};
 const toggle={locator:()=>span,click:async()=>{enabled=!enabled;clicks++;}};
 const page={locator:selector=>{assert.equal(selector,'#retry-toggle');return toggle;},
  getByText:()=>{throw new Error('A carried second attempt must not configure any additional retry');}};
 await configure(page,1);assert.equal(enabled,false);assert.equal(clicks,1);
 await configure(page,1);assert.equal(clicks,1);
 await assert.rejects(()=>configure(page,3),/attempt budget/);
 for(const [kind,start,expected] of [['payment',5,10],['payment',30,10],['lead',5,20],['lead',30,20]]){
  let minutes=start;
  const intervalValues=[5,10,15,20,25,30,60];
  const intervalLabel={innerText:async()=>`${minutes}m`};
  const intervalGroup={locator:()=>intervalLabel};
  const move=delta=>({
   locator:()=>intervalGroup,
   isEnabled:async()=>intervalValues.includes(intervalValues[intervalValues.indexOf(minutes)+delta]),
   click:async()=>{minutes=intervalValues[intervalValues.indexOf(minutes)+delta];},
  });
  const oneAttempt={locator:()=>({innerText:async()=>'1'})};
  const controls={
   locator:()=>({locator:()=>({getAttribute:async()=>'translate-x-[22px]'})}),
   getByText:()=>({locator:()=>({locator:()=>oneAttempt})}),
   getByRole:(_, {name})=>{
    if(name==='Decrease retry interval')return move(-1);
    if(name==='Increase retry interval')return move(1);
    return {getAttribute:async()=>retryOutcomes(kind).includes(name)?'border-primary':''};
   },
  };
  await configure(controls,2,kind);
  assert.equal(minutes,expected);
  assert.equal(retryIntervalMinutes(kind),expected);
 }
 console.log('PASS: one retry after 10 minutes for payment and 20 for leads. Carried attempts keep retries off.');
})().catch(error=>{console.error(error);process.exitCode=1;});
