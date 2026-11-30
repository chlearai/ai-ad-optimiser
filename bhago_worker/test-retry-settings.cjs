'use strict';
const assert=require('node:assert/strict');
const {configure,retryOutcomes}=require('./retry-settings.cjs');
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
 console.log('PASS: carried Attempt 2 disables retries and cannot receive an extra attempt.');
})().catch(error=>{console.error(error);process.exitCode=1;});
